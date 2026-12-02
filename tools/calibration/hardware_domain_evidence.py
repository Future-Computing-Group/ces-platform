#!/usr/bin/env python3
"""Capture and validate immutable hardware-domain and allocation evidence."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
from typing import Any, Callable, Mapping, Sequence

# Keep this runtime type alias compatible with Python 3.8 environments.
# ``from __future__ import annotations`` defers function annotations, but it
# does not defer the right-hand side of a type-alias assignment.
CommandRunner = Callable[[Sequence[str]], subprocess.CompletedProcess]


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def parse_cpuinfo(text: str) -> dict[str, str | None]:
    """Return stable CPU identity fields from the first /proc/cpuinfo record."""
    first = text.split("\n\n", 1)[0]
    fields = {
        key.strip(): value.strip()
        for line in first.splitlines()
        if ":" in line
        for key, value in [line.split(":", 1)]
    }
    return {
        "vendorId": fields.get("vendor_id") or fields.get("CPU implementer"),
        "modelName": fields.get("model name") or fields.get("Processor"),
        "cpuFamily": fields.get("cpu family"),
        "model": fields.get("model"),
        "stepping": fields.get("stepping"),
        "microcode": fields.get("microcode"),
    }


def parse_cpu_stat(text: str, *, clock_ticks: int) -> dict[str, int | float | None]:
    """Parse cumulative aggregate CPU and steal counters from /proc/stat."""
    line = next((line for line in text.splitlines() if line.startswith("cpu ")), "")
    values = line.split()[1:]
    if len(values) < 8 or clock_ticks <= 0:
        return {"stealTicks": None, "stealSeconds": None, "totalTicks": None}
    try:
        ticks = [int(value) for value in values]
    except ValueError:
        return {"stealTicks": None, "stealSeconds": None, "totalTicks": None}
    steal = ticks[7]
    return {
        "stealTicks": steal,
        "stealSeconds": steal / clock_ticks,
        "totalTicks": sum(ticks),
    }


def _run(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=10
    )


def _command_output(command: Sequence[str], runner: CommandRunner) -> str | None:
    try:
        result = runner(command)
    except (OSError, subprocess.SubprocessError):
        return None
    return (
        result.stdout.strip()
        if result.returncode == 0 and result.stdout.strip()
        else None
    )


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _memory_kib(text: str | None, key: str) -> int | None:
    if not text:
        return None
    for line in text.splitlines():
        if line.startswith(f"{key}:"):
            try:
                return int(line.split()[1])
            except (IndexError, ValueError):
                return None
    return None


def _cgroup_value(root: Path, name: str) -> str | int | None:
    value = _read(root / name)
    if value is None:
        return None
    if value == "max":
        return "max"
    try:
        return int(value)
    except ValueError:
        return value


def _cpu_frequency(cpu: int, sys_root: Path) -> dict[str, str | int | None]:
    base = sys_root / "devices/system/cpu" / f"cpu{cpu}" / "cpufreq"
    result: dict[str, str | int | None] = {}
    for output, source in {
        "driver": "scaling_driver",
        "governor": "scaling_governor",
        "minimumKHz": "scaling_min_freq",
        "maximumKHz": "scaling_max_freq",
        "currentKHz": "scaling_cur_freq",
    }.items():
        raw = _read(base / source)
        result[output] = _int(raw) if output.endswith("KHz") else raw
    return result


def _cpu_topology(logical_cpus: int | None, sys_root: Path) -> dict[str, int | None]:
    packages: set[str] = set()
    cores: set[tuple[str, str]] = set()
    numa_nodes = list((sys_root / "devices/system/node").glob("node[0-9]*"))
    for cpu_path in (sys_root / "devices/system/cpu").glob("cpu[0-9]*"):
        package = _read(cpu_path / "topology/physical_package_id")
        core = _read(cpu_path / "topology/core_id")
        if package is not None:
            packages.add(package)
        if package is not None and core is not None:
            cores.add((package, core))
    physical_cores = len(cores) or None
    return {
        "packages": len(packages) or None,
        "physicalCores": physical_cores,
        "threadsPerCore": (
            logical_cpus // physical_cores
            if logical_cpus and physical_cores and logical_cpus % physical_cores == 0
            else None
        ),
        "numaNodes": len(numa_nodes) or None,
    }


def _runtime_environment(
    environ: Mapping[str, str], runner: CommandRunner
) -> dict[str, Any]:
    apptainer_marker = environ.get("APPTAINER_CONTAINER") or environ.get(
        "SINGULARITY_CONTAINER"
    )
    version = _command_output(["apptainer", "--version"], runner)
    if version is None:
        version = _command_output(["singularity", "--version"], runner)
    return {
        "containerRuntime": (
            "apptainer" if apptainer_marker or version else "none-detected"
        ),
        "containerRuntimeVersion": version,
        "containerImage": apptainer_marker,
        "containerImageSha256": environ.get("CES_APPTAINER_SIF_SHA256"),
        "scheduler": "slurm" if environ.get("SLURM_JOB_ID") else "none-detected",
        "hostLdPreloadRemoved": environ.get("CES_HOST_LD_PRELOAD_REMOVED") == "1",
    }


def collect_hardware_domain_evidence(
    *,
    proc_root: Path = Path("/proc"),
    sys_root: Path = Path("/sys"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
    environ: Mapping[str, str] | None = None,
    runner: CommandRunner = _run,
) -> dict[str, Any]:
    """Collect identity, topology, allocation, virtualization, and runtime evidence."""
    env = dict(os.environ if environ is None else environ)
    hostname = socket.getfqdn()
    affinity = (
        sorted(os.sched_getaffinity(0))
        if hasattr(os, "sched_getaffinity")
        else list(range(os.cpu_count() or 1))
    )
    cpuinfo = parse_cpuinfo(_read(proc_root / "cpuinfo") or "")
    if not cpuinfo["modelName"]:
        cpuinfo["modelName"] = (
            _command_output(["sysctl", "-n", "machdep.cpu.brand_string"], runner)
            or _command_output(["sysctl", "-n", "hw.model"], runner)
            or platform.processor()
            or platform.machine()
        )
    if not cpuinfo["vendorId"]:
        cpuinfo["vendorId"] = _command_output(
            ["sysctl", "-n", "machdep.cpu.vendor"], runner
        ) or (
            "Apple" if platform.machine().lower() in {"arm64", "aarch64"} else "unknown"
        )
    stat = parse_cpu_stat(
        _read(proc_root / "stat") or "",
        clock_ticks=int(os.sysconf("SC_CLK_TCK")),
    )
    meminfo = _read(proc_root / "meminfo")
    virtualization = _command_output(["systemd-detect-virt"], runner)
    slurm = {
        "jobId": env.get("SLURM_JOB_ID"),
        "cluster": env.get("SLURM_CLUSTER_NAME"),
        "partition": env.get("SLURM_JOB_PARTITION"),
        "nodeList": env.get("SLURM_JOB_NODELIST"),
        "cpusPerTask": _int(env.get("SLURM_CPUS_PER_TASK")),
        "jobCpusPerNode": env.get("SLURM_JOB_CPUS_PER_NODE"),
        "tasks": _int(env.get("SLURM_NTASKS")),
    }
    cgroup_stat = _read(cgroup_root / "cpu.stat") or ""
    cgroup_stat_fields: dict[str, int] = {}
    for line in cgroup_stat.splitlines():
        parts = line.split()
        if len(parts) == 2:
            try:
                cgroup_stat_fields[parts[0]] = int(parts[1])
            except ValueError:
                pass
    identity_source = f"{hostname}\0{_read(Path('/etc/machine-id')) or ''}"
    logical_cpus = os.cpu_count()
    evidence: dict[str, Any] = {
        "schema": "ces-hardware-domain-evidence/v1",
        "capturedAtUtc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "hostIdentitySha256": hashlib.sha256(identity_source.encode()).hexdigest(),
        "host": {
            "hostname": hostname,
            "architecture": platform.machine(),
            "kernel": platform.release(),
            "operatingSystem": platform.platform(),
        },
        "cpu": {
            **cpuinfo,
            "logicalCpus": logical_cpus,
            "allocatedCpuCount": len(affinity),
            "affinity": affinity,
            "topology": _cpu_topology(logical_cpus, sys_root),
            "frequencyPolicy": _cpu_frequency(affinity[0], sys_root),
            "cumulativeAccounting": stat,
        },
        "memory": {
            "totalKiB": _memory_kib(meminfo, "MemTotal"),
            "availableKiB": _memory_kib(meminfo, "MemAvailable"),
            "swapTotalKiB": _memory_kib(meminfo, "SwapTotal"),
            "cgroupCurrentBytes": _cgroup_value(cgroup_root, "memory.current"),
            "cgroupMaximumBytes": _cgroup_value(cgroup_root, "memory.max"),
        },
        "allocation": {
            "manager": "slurm" if slurm["jobId"] else "process-affinity",
            "slurm": slurm,
            "cgroupCpuMax": _read(cgroup_root / "cpu.max"),
            "cgroupCpuSetEffective": _read(cgroup_root / "cpuset.cpus.effective"),
            "cgroupCpuStat": cgroup_stat_fields,
        },
        "virtualization": {
            "kind": virtualization or "none-detected",
            "dmiSystemVendor": _read(sys_root / "class/dmi/id/sys_vendor"),
            "dmiProductName": _read(sys_root / "class/dmi/id/product_name"),
        },
        "runtime": {
            **_runtime_environment(env, runner),
            "python": platform.python_version(),
            "libc": list(platform.libc_ver()),
        },
    }
    evidence["domainFingerprintSha256"] = hardware_domain_fingerprint(evidence)
    return evidence


def hardware_domain_fingerprint(evidence: Mapping[str, Any]) -> str:
    """Hash hardware and environment class, deliberately excluding allocation size."""
    cpu = evidence.get("cpu", {})
    host = evidence.get("host", {})
    virtualization = evidence.get("virtualization", {})
    runtime = evidence.get("runtime", {})
    material = {
        "architecture": host.get("architecture"),
        "cpuVendor": cpu.get("vendorId"),
        "cpuModelName": cpu.get("modelName"),
        "cpuFamily": cpu.get("cpuFamily"),
        "cpuModel": cpu.get("model"),
        "virtualization": virtualization.get("kind"),
        "systemVendor": virtualization.get("dmiSystemVendor"),
        "productName": virtualization.get("dmiProductName"),
        "scheduler": runtime.get("scheduler"),
        "containerRuntime": runtime.get("containerRuntime"),
    }
    return hashlib.sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def validate_hardware_domain_evidence(evidence: object) -> dict[str, Any]:
    """Fail closed when evidence cannot support a distinct-domain claim."""
    if (
        not isinstance(evidence, dict)
        or evidence.get("schema") != "ces-hardware-domain-evidence/v1"
    ):
        raise ValueError("hardware-domain evidence schema is invalid")
    host, cpu = evidence.get("host"), evidence.get("cpu")
    allocation, runtime = evidence.get("allocation"), evidence.get("runtime")
    digest = evidence.get("domainFingerprintSha256")
    if (
        not isinstance(host, dict)
        or not host.get("architecture")
        or not isinstance(cpu, dict)
        or not cpu.get("vendorId")
        or not cpu.get("modelName")
        or not isinstance(cpu.get("allocatedCpuCount"), int)
        or cpu["allocatedCpuCount"] < 1
        or not isinstance(cpu.get("affinity"), list)
        or not isinstance(allocation, dict)
        or not isinstance(runtime, dict)
        or runtime.get("scheduler") not in {"slurm", "none-detected"}
        or runtime.get("containerRuntime") not in {"apptainer", "none-detected"}
        or not isinstance(evidence.get("hostIdentitySha256"), str)
        or len(evidence["hostIdentitySha256"]) != 64
        or digest != hardware_domain_fingerprint(evidence)
    ):
        raise ValueError("hardware-domain evidence is incomplete or inconsistent")
    return evidence
