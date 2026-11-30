"""Bounded, redacted diagnostic exports; never collect credentials or environment."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Any

_SECRET_KEY = re.compile(
    r"token|password|secret|credential|authorization|private.?key", re.I
)
_PEM = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----", re.S
)
_BEARER = re.compile(r"\bBearer\s+[^\s\"']+", re.I)
_ASSIGNMENT = re.compile(
    r"\b((?:[\w-]*(?:token|password|secret|credential)[\w-]*|authorization))([\"']?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)",
    re.I,
)
_URL_CREDENTIAL = re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+@", re.I)
_CONFIG_FIELDS = {
    "topology",
    "server_count",
    "device_count",
    "duration",
    "iterations",
    "seed",
    "pricing_model",
    "execution_mode",
    "target",
    "target_name",
    "container_runtime",
    "remote_scheduler",
    "remote_job_id",
    "container_image",
    "docker_image",
    "container_digest",
    "apptainer_sif_sha256",
    "resource_mode",
    "resource_spec",
    "publication_evidence_required",
    "config_sha256",
}


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): "[REDACTED]" if _SECRET_KEY.search(str(key)) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        value = _PEM.sub("[REDACTED PRIVATE KEY]", value)
        value = _BEARER.sub("Bearer [REDACTED]", value)
        value = _ASSIGNMENT.sub(r"\1\2[REDACTED]", value)
        return _URL_CREDENTIAL.sub(r"\1[REDACTED]@", value)
    return value


def build_report(
    experiment: dict[str, Any],
    logs: list[str],
    runtime: dict[str, Any],
    quota: dict[str, Any],
) -> dict[str, Any]:
    config = experiment.get("config") or {}
    return redact(
        {
            "schema_version": 1,
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "experiment": {
                key: experiment.get(key)
                for key in (
                    "id",
                    "status",
                    "created_at",
                    "started_at",
                    "completed_at",
                    "queue_job_status",
                    "queue_position",
                    "active_workers",
                    "remote_job_id",
                )
            },
            "configuration": {
                key: config[key] for key in sorted(_CONFIG_FIELDS) if key in config
            },
            "runtime_at_collection": {
                key: runtime.get(key) for key in ("backend", "runtime")
            },
            "quota_at_collection": quota,
            "logs": redact("\n".join(logs[-10000:])).split("\n") if logs else [],
            "limits": {
                "log_line_limit": 10000,
                "logs_may_be_truncated": len(logs) >= 10000,
                "quota_note": "Current shared quota; admission-time evidence is in logs. "
                "No remote SSH commands are executed by this export.",
            },
        }
    )


# Classifications require explicit runtime evidence. Unrecognized failures remain unknown.


@dataclass(frozen=True)
class FailureRule:
    code: str
    pattern: str
    cause: str
    fix: str
    stage: str
    certainty: str = "confirmed"


_FAILURE_RULES = (
    FailureRule(
        "QUOTA_EXCEEDED",
        r"quota admission failed|exceeded quota",
        "The shared cluster quota could not admit this run.",
        "Wait for capacity to become available, choose a target with enough CPU and memory, or request more project quota.",
        "admission",
    ),
    FailureRule(
        "OUT_OF_MEMORY",
        r"\bOOM_KILLED\b|(?:reason[=:]\s*|reported\s+)OOMKilled\b|^OOMKilled$|\bOOMKilled[=:]\s*true\b|\bSLURM_OUT_OF_MEMORY\b|SLURM state:\s*OUT_OF_MEMORY|Detected \d+ oom.kill|java.lang.OutOfMemoryError",
        "The runtime reported that the run exceeded its memory allocation.",
        "Increase the runtime memory allocation within the target quota, or reduce the workload. Check the Java heap limit against the container limit.",
        "execution",
    ),
    FailureRule(
        "TIME_LIMIT",
        r"\bSLURM_(?:TIMEOUT|TO)\b|SLURM state:\s*TIMEOUT|DUE TO TIME LIMIT|time limit exceeded",
        "The scheduler stopped the run at its time limit.",
        "Increase the Slurm wall-time allocation or reduce the workload, then submit a new run.",
        "execution",
    ),
    FailureRule(
        "SSH_HOST_KEY",
        r"Host key verification failed|REMOTE HOST IDENTIFICATION HAS CHANGED",
        "SSH could not verify the remote host identity.",
        "Verify the host fingerprint with the administrator and update the backend known_hosts entry. Keep host verification enabled.",
        "connection",
    ),
    FailureRule(
        "SSH_AUTHENTICATION",
        r"Permission denied \((?:publickey|password|keyboard-interactive)[^)]*\)|certificate has expired|Certificate invalid: expired",
        "The remote host rejected the SSH identity or certificate.",
        "Check the configured remote user and SSH identity on the backend, and renew an expired SSH certificate.",
        "connection",
    ),
    FailureRule(
        "SSH_CONNECTION",
        r"Connection refused|No route to host|Could not resolve hostname|Connection timed out|Connection reset by peer",
        "The connection to the execution target failed.",
        "Check the target address, port, gateway or VPN and host availability, then run the target connectivity check again.",
        "connection",
    ),
    FailureRule(
        "IMAGE_STARTUP",
        r"ImagePullBackOff|ErrImagePull|InvalidImageName|CreateContainerConfigError|CreateContainerError",
        "The execution container could not start.",
        "Check the reported image name or digest, registry access, image-pull Secret and container configuration.",
        "startup",
    ),
    FailureRule(
        "REMOTE_SYNC",
        r"REMOTE_SYNC_FAILED|output rsync failed|model rsync failed|remote result sync not ready|remote .*sync.*failed",
        "The remote run artifacts could not be synchronized.",
        "Check SSH connectivity, available disk space and permissions on the output directories. Preserve the remote artifacts for recovery.",
        "artifact_sync",
    ),
    FailureRule(
        "QUEUE_DISPATCH",
        r"QUEUE_DISPATCH_FAILED|Queue dispatch failed",
        "The backend could not dispatch the run to its queue.",
        "Check Redis and worker health in the runtime indicator, restore the unavailable service and submit a new run.",
        "dispatch",
    ),
    FailureRule(
        "WORKER_LOST",
        r"RQ_JOB_MISSING|BACKEND_RESTART",
        "The backend lost the execution worker or its queue record.",
        "Check worker restarts and Redis persistence. Verify whether the original runtime is still active before submitting a replacement run.",
        "dispatch",
    ),
    FailureRule(
        "NODE_FAILURE",
        r"\bSLURM_(?:NODE_FAIL|NF|BOOT_FAIL|PREEMPTED)\b",
        "Slurm reported a node failure or preemption.",
        "Check the scheduler accounting record and cluster status. Select an appropriate partition or resubmit when capacity is restored.",
        "execution",
    ),
    FailureRule(
        "FORCED_TERMINATION",
        r"\bEXIT_137\b|exit(?:ed)?(?: with)?(?: code)?[ :=]+137|Killed \(OOM\)|likely OOM",
        "The process was forcibly terminated. Memory exhaustion is possible but is not confirmed.",
        "Check the runtime termination record for OOMKilled and inspect host memory, scheduler limits and stop events before changing memory limits.",
        "execution",
        "possible",
    ),
    FailureRule(
        "REMOTE_INCOMPLETE",
        r"REMOTE_FINISH_MARKER_MISSING",
        "The remote process did not produce its completion marker.",
        "Inspect the captured remote runtime logs and scheduler exit status. Preserve output files and confirm the process has ended before resubmitting.",
        "execution",
        "possible",
    ),
)


def diagnose_failure(reason: str, logs: list[str]) -> dict[str, Any]:
    """Prefer explicit failure reasons; never infer a cause from generic exit codes."""
    safe_reason = str(redact(reason))[:4000]
    safe_logs = str(redact("\n".join(logs[-200:]))).splitlines()
    # A terminal reason takes precedence over an earlier, potentially recovered error.
    sources = [safe_reason] if safe_reason else []
    sources += list(reversed(safe_logs))
    possible: tuple[FailureRule, str] | None = None
    for evidence in sources:
        for rule in _FAILURE_RULES:
            if re.search(rule.pattern, evidence, re.I):
                if rule.certainty != "confirmed":
                    if possible is None:
                        possible = (rule, evidence)
                    continue
                return {
                    "code": rule.code,
                    "cause": rule.cause,
                    "suggested_fix": rule.fix,
                    "stage": rule.stage,
                    "certainty": rule.certainty,
                    "evidence": [evidence[:4000]],
                }
    if possible:
        rule, evidence = possible
        return {
            "code": rule.code,
            "cause": rule.cause,
            "suggested_fix": rule.fix,
            "stage": rule.stage,
            "certainty": rule.certainty,
            "evidence": [evidence[:4000]],
        }
    return {
        "code": "UNKNOWN",
        "cause": "The run failed, but the available evidence does not identify the cause.",
        "suggested_fix": "Review the captured failure evidence below and check runtime or scheduler health. Avoid changing the experiment model until the runtime failure is understood.",
        "stage": "unknown",
        "certainty": "unknown",
        "evidence": list(
            dict.fromkeys(
                ([safe_reason] if safe_reason else [])
                + [
                    line[:4000]
                    for line in safe_logs
                    if re.search(
                        r"error|exception|traceback|failed|exit|fatal", line, re.I
                    )
                ][-10:]
                + (safe_logs[-3:] if not safe_reason else [])
            )
        ),
    }


def _read_failure_log_tail(exp_id: str) -> list[str]:
    from collections import deque
    from pathlib import Path

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", exp_id):
        return []
    path = (
        Path(__file__).resolve().parents[1]
        / "data"
        / "container_logs"
        / f"{exp_id}.log"
    )
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            return list(deque((line.rstrip("\n") for line in handle), maxlen=10000))
    except OSError:
        return []


async def _remote_failure_tail(experiment: dict[str, Any]) -> tuple[list[str], str]:
    """Read only known per-run log files from the already configured SSH target."""
    import shlex
    from services import queue_manager

    config = experiment.get("config") or {}
    if config.get("target") != "remote" or not str(
        experiment.get("container_id") or ""
    ).startswith("slurm:"):
        return [], "not_applicable"
    ssh = queue_manager._build_remote_ssh(config)
    if not ssh:
        return [], "missing_target"
    paths = queue_manager._build_remote_paths(config, experiment["id"])
    base = paths["remote_base"]
    names = [
        f"{base}/runtime_{experiment['id']}.log",
        f"{base}/slurm_{experiment['id']}.out",
        f"{base}/slurm_{experiment['id']}.err",
    ]
    command = (
        "for f in "
        + " ".join(shlex.quote(name) for name in names)
        + '; do if [ -f "$f" ]; then printf "\\n--- %s ---\\n" "$f"; tail -c 32768 -- "$f"; fi; done'
    )
    rc, out, err = await queue_manager._run_remote_cmd(
        ssh["ssh_prefix"] + ["bash -lc " + shlex.quote(command)], timeout_sec=8.0
    )
    if rc:
        return [], "unavailable: " + str(redact(err))[:1000]
    return str(redact(out)).splitlines(), (
        "captured" if out.strip() else "no_remote_logs"
    )


async def capture_failure(
    exp_id: str, reason: str = "", *, include_live: bool = False
) -> dict[str, Any] | None:
    """Persist failure evidence, enriching a core snapshot when a terminal reason arrives.

    Core capture performs no network operations. Live enrichment is bounded and
    must not prevent the original failed state from being committed or published.
    """
    import asyncio
    import os
    import socket
    from services import database, metrics_streamer, runtime_status, task_queue

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", exp_id):
        return None
    experiment = await database.get_experiment(exp_id)
    if not experiment or str(experiment.get("status", "")).lower() != "failed":
        return None
    saved = await database.get_failure_diagnostics(exp_id)
    if saved and not include_live and not reason:
        return saved
    reason = reason or (saved or {}).get("capture", {}).get("reason", "")
    if (
        saved
        and saved.get("capture", {}).get("reason") == str(redact(reason))
        and saved.get("capture", {}).get("live_attempted")
    ):
        return saved
    logs = _read_failure_log_tail(exp_id)
    collection_errors: list[str] = []
    remote_status = "not_attempted"
    if include_live:
        try:
            streamed = await asyncio.wait_for(
                metrics_streamer.get_logs_for_experiment(exp_id, limit=10000),
                timeout=2.0,
            )
            if streamed:
                logs = streamed
        except Exception:
            collection_errors.append(
                "Live log history unavailable; persisted log tail used."
            )
        if reason == "RQ_JOB_FAILED":
            try:
                exception = await asyncio.wait_for(
                    asyncio.to_thread(task_queue.get_job_failure_details, exp_id),
                    timeout=2.0,
                )
                if exception:
                    logs += str(redact(exception)).splitlines()
            except Exception:
                collection_errors.append("Retained RQ exception evidence unavailable.")
        try:
            remote_logs, remote_status = await _remote_failure_tail(experiment)
            logs += remote_logs
        except Exception:
            remote_status = "unavailable"
        # Preserve the core evidence if both live and file history have expired.
        if not logs and saved:
            logs = saved.get("logs", [])
    revision_path = runtime_status.repo_root() / ".ces-build-revision"
    revision = (
        revision_path.read_text(encoding="utf-8").strip()
        if revision_path.is_file()
        else None
    )
    runtime = {
        "backend": {
            "instance_id": runtime_status.INSTANCE_ID,
            "hostname": socket.gethostname(),
            "git_revision": revision,
        },
        "runtime": {"mode": os.getenv("CES_LOCAL_RUNTIME", "docker")},
    }
    report = build_report(
        experiment,
        logs,
        runtime,
        {
            "status": "not_collected",
            "note": "Admission-time quota evidence, when available, is in the captured logs.",
        },
    )
    report["failure"] = diagnose_failure(
        reason or experiment.get("failure_reason") or "", report["logs"]
    )
    report["capture"] = {
        "automatic": True,
        "live_attempted": include_live,
        "reason": str(redact(reason)),
        "remote_logs": remote_status,
        "collection_errors": collection_errors,
    }
    if saved:
        report["first_captured_at"] = saved.get(
            "first_captured_at", saved.get("collected_at")
        )
    else:
        report["first_captured_at"] = report["collected_at"]
    await database.save_failure_diagnostics(exp_id, report)
    return report


async def capture_failure_safely(
    exp_id: str, reason: str = "", *, include_live: bool = False
) -> dict[str, Any] | None:
    """Diagnostic failures must never mask or replace the original run failure."""
    import logging

    try:
        return await capture_failure(exp_id, reason, include_live=include_live)
    except Exception:
        logging.getLogger(__name__).exception(
            "Could not capture failure diagnostics for %s", exp_id
        )
        return None
