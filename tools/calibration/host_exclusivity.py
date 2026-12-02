"""Verifiable host-exclusivity evidence for physical calibration runs."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import socket
import subprocess
from typing import Any, Mapping, Sequence


class HostExclusivityError(RuntimeError):
    """Raised when requested exclusivity cannot be proven."""


def cgroup_cpu_limit(paths: Sequence[Path] | None = None) -> float | None:
    """Return the finite cgroup CPU quota in CPU units when one is active."""
    candidates = (
        list(paths)
        if paths is not None
        else [
            Path("/sys/fs/cgroup/cpu.max"),
            Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"),
        ]
    )
    for path in candidates:
        try:
            raw = path.read_text(encoding="utf-8").strip()
            if path.name == "cpu.max":
                quota_text, period_text = raw.split()
                if quota_text == "max":
                    continue
                quota, period = float(quota_text), float(period_text)
            else:
                quota = float(raw)
                period = float(
                    path.with_name("cpu.cfs_period_us")
                    .read_text(encoding="utf-8")
                    .strip()
                )
            if quota > 0 and period > 0:
                value = quota / period
                if math.isfinite(value):
                    return value
        except (OSError, ValueError):
            continue
    return None


def allocated_cpu_count() -> int:
    """Return integer capacity constrained by affinity and cgroup quota."""
    affinity = getattr(os, "sched_getaffinity", None)
    affinity_count = len(affinity(0)) if affinity is not None else (os.cpu_count() or 1)
    quota = cgroup_cpu_limit()
    if quota is None:
        return affinity_count
    return max(1, min(affinity_count, math.ceil(quota - 1e-12)))


def cpu_affinity() -> str:
    """Return the process CPU set or an explicit unsupported marker."""
    affinity = getattr(os, "sched_getaffinity", None)
    if affinity is None:
        return "unavailable"
    return ";".join(str(value) for value in sorted(affinity(0)))


def parse_slurm_job_record(output: str) -> dict[str, str]:
    """Parse the single-line ``scontrol show job -o`` key/value record."""
    return {
        match.group(1): match.group(2)
        for match in re.finditer(
            r"(?:^|\s)([A-Za-z][A-Za-z0-9_]*?)=([^\s]*)", output.strip()
        )
    }


def _same_hostname(left: str, right: str) -> bool:
    first = left.strip().lower().rstrip(".")
    second = right.strip().lower().rstrip(".")
    return bool(
        first
        and second
        and (first == second or first.split(".", 1)[0] == second.split(".", 1)[0])
    )


def assess_slurm_exclusivity(
    record: Mapping[str, str],
    *,
    partition_record: Mapping[str, str],
    job_id: str,
    hostname: str,
    node_names: Sequence[str],
    allocated_cpus: int,
) -> list[str]:
    """Return every reason a Slurm allocation is not proven whole-node exclusive."""
    reasons: list[str] = []
    if record.get("JobId") != job_id:
        reasons.append("scontrol JobId does not match SLURM_JOB_ID")
    if record.get("JobState") != "RUNNING":
        reasons.append("Slurm job is not RUNNING")
    job_exclusive = record.get("Exclusive", "").upper() in {"YES", "NODE"}
    partition_exclusive = partition_record.get("Exclusive", "").upper() in {
        "YES",
        "NODE",
    }
    if not job_exclusive and not partition_exclusive:
        reasons.append("neither the Slurm job nor partition is node-exclusive")
    if partition_record.get("OverSubscribe", "").upper().startswith("FORCE"):
        reasons.append("Slurm partition forces node sharing")
    if record.get("Partition") != partition_record.get("PartitionName"):
        reasons.append("Slurm job and partition records do not match")
    try:
        if int(record.get("NumNodes", "0")) != 1:
            reasons.append("exclusivity proof requires exactly one allocated node")
        if int(record.get("NumCPUs", "0")) != allocated_cpus:
            reasons.append("Slurm NumCPUs does not match the process CPU affinity")
    except ValueError:
        reasons.append("Slurm allocation has invalid NumNodes or NumCPUs")
    if len(node_names) != 1 or not _same_hostname(node_names[0], hostname):
        reasons.append(
            "current hostname does not match the single Slurm allocation node"
        )
    return reasons


def _run(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command), capture_output=True, text=True, check=False, timeout=15
    )


def _slurm_evidence(*, hostname: str, cpus: int) -> dict[str, Any]:
    job_id = str(
        os.environ.get("SLURM_JOB_ID") or os.environ.get("SLURM_JOBID") or ""
    ).strip()
    if not job_id:
        raise HostExclusivityError(
            "--exclusive-host requires an active node-exclusive Slurm allocation or "
            "--exclusivity-proof"
        )
    job = _run(["scontrol", "show", "job", "-o", job_id])
    if job.returncode != 0 or not job.stdout.strip():
        detail = job.stderr.strip() or "no scontrol job output"
        raise HostExclusivityError(f"could not verify Slurm allocation: {detail}")
    record = parse_slurm_job_record(job.stdout)
    partition_name = record.get("Partition", "")
    if not partition_name:
        raise HostExclusivityError("Slurm job record is missing Partition")
    partition = _run(["scontrol", "show", "partition", "-o", partition_name])
    if partition.returncode != 0 or not partition.stdout.strip():
        detail = partition.stderr.strip() or "no scontrol partition output"
        raise HostExclusivityError(f"could not verify Slurm partition: {detail}")
    partition_record = parse_slurm_job_record(partition.stdout)
    node_list = record.get("NodeList", "")
    nodes = _run(["scontrol", "show", "hostnames", node_list])
    if nodes.returncode != 0:
        detail = nodes.stderr.strip() or "could not expand Slurm NodeList"
        raise HostExclusivityError(detail)
    node_names = [line.strip() for line in nodes.stdout.splitlines() if line.strip()]
    reasons = assess_slurm_exclusivity(
        record,
        partition_record=partition_record,
        job_id=job_id,
        hostname=hostname,
        node_names=node_names,
        allocated_cpus=cpus,
    )
    if reasons:
        raise HostExclusivityError("; ".join(reasons))
    source = (
        job.stdout.strip()
        + "\n"
        + partition.stdout.strip()
        + "\n"
        + nodes.stdout.strip()
        + "\n"
    )
    return {
        "schema": "ces-host-exclusivity/v1",
        "requested": True,
        "verified": True,
        "method": "slurm-node-exclusive",
        "hostname": hostname,
        "allocatedCpus": cpus,
        "cpuAffinity": cpu_affinity(),
        "schedulerJobId": job_id,
        "evidenceId": f"slurm-job-{job_id}",
        "issuer": "slurmctld",
        "sourceSha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "schedulerRecord": job.stdout.strip(),
        "partitionRecord": partition.stdout.strip(),
        "nodeNames": node_names,
        "verifiedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def _timestamp(value: object, *, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise HostExclusivityError(f"operator proof has invalid {field}") from exc
    if parsed.tzinfo is None:
        raise HostExclusivityError(f"operator proof {field} must include a timezone")
    return parsed


def _operator_evidence(
    path: Path,
    *,
    hostname: str,
    cpus: int,
    now: datetime,
) -> dict[str, Any]:
    try:
        raw = path.read_bytes()
        document = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise HostExclusivityError(
            f"could not read exclusivity proof {path}: {exc}"
        ) from exc
    required = {
        "schema",
        "verified",
        "method",
        "hostname",
        "allocatedCpus",
        "validFrom",
        "validUntil",
        "evidenceId",
        "issuer",
    }
    if not isinstance(document, dict) or set(document) != required:
        raise HostExclusivityError(
            "operator exclusivity proof does not match schema v1"
        )
    if (
        document["schema"] != "ces-host-exclusivity/v1"
        or document["verified"] is not True
        or document["method"] != "dedicated-host-reservation"
    ):
        raise HostExclusivityError(
            "operator proof is not a verified dedicated-host reservation"
        )
    if not _same_hostname(str(document["hostname"]), hostname):
        raise HostExclusivityError("operator proof hostname does not match this host")
    if int(document["allocatedCpus"]) != cpus:
        raise HostExclusivityError(
            "operator proof allocatedCpus does not match CPU affinity"
        )
    valid_from = _timestamp(document["validFrom"], field="validFrom")
    valid_until = _timestamp(document["validUntil"], field="validUntil")
    if not valid_from <= now <= valid_until or valid_until <= valid_from:
        raise HostExclusivityError(
            "operator exclusivity proof is outside its validity window"
        )
    if not str(document["evidenceId"]).strip() or not str(document["issuer"]).strip():
        raise HostExclusivityError("operator proof requires evidenceId and issuer")
    return {
        **document,
        "requested": True,
        "cpuAffinity": cpu_affinity(),
        "sourceSha256": hashlib.sha256(raw).hexdigest(),
        "proofPath": str(path.resolve()),
        "verifiedAt": now.isoformat().replace("+00:00", "Z"),
    }


def resolve_host_exclusivity(
    *,
    requested: bool,
    proof_path: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Resolve a requested claim to verified scheduler or operator evidence."""
    hostname = socket.getfqdn()
    cpus = allocated_cpu_count()
    if not requested:
        if proof_path is not None:
            raise HostExclusivityError("--exclusivity-proof requires --exclusive-host")
        return {
            "schema": "ces-host-exclusivity/v1",
            "requested": False,
            "verified": False,
            "method": "not-requested",
            "hostname": hostname,
            "allocatedCpus": cpus,
            "cpuAffinity": cpu_affinity(),
            "sourceSha256": "",
        }
    if proof_path is not None:
        instant = now or datetime.now(timezone.utc)
        return _operator_evidence(proof_path, hostname=hostname, cpus=cpus, now=instant)
    return _slurm_evidence(hostname=hostname, cpus=cpus)
