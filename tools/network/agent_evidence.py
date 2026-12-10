"""Target-side evidence schema for the canonical HTTP server harness."""

from __future__ import annotations

from datetime import datetime, timezone
import os
import platform
import socket
import sys
from typing import Any

from tools.calibration.hardware_domain_evidence import collect_hardware_domain_evidence

TRANSACTION_PROTOCOL = "single-request-response/v10-corrected-service-boundary"


def build_agent_evidence(
    *,
    workers: int,
    exclusivity: dict[str, Any],
    worker_cpus: list[int] | None = None,
    control_cpus: list[int] | None = None,
    control_thread_affinity: dict[int, list[int]] | None = None,
) -> dict[str, Any]:
    """Build the target-side identity returned to a physical-run controller.

    ``worker_cpus`` maps worker slots to CPUs. ``control_thread_affinity`` is
    the per-thread affinity returned by ``verify_control_threads``; passing it
    records the control-plane pinning as verified.
    """
    pinned = control_cpus is not None
    verified = pinned and control_thread_affinity is not None
    return {
        "schema": "ces-physical-agent-evidence/v2",
        "createdAtUtc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "workers": workers,
        "applicationWorker": {
            "lifecycle": "persistent",
            "tasksPerChild": None,
            "pinnedCpus": list(worker_cpus) if worker_cpus is not None else None,
        },
        "controlPlane": {
            "pinnedCpus": sorted(control_cpus) if pinned else None,
            "sharesWorkerCpu": (
                bool(set(worker_cpus) & set(control_cpus))
                if worker_cpus is not None and pinned
                else None
            ),
            "pinningVerified": verified if pinned else None,
            "actualCpuAffinity": (
                sorted(set().union(*control_thread_affinity.values()))
                if verified
                else None
            ),
        },
        "host": {
            "hostname": socket.getfqdn(),
            "platform": platform.platform(),
            "python": sys.version,
            "logicalCpus": os.cpu_count(),
            "allocatedCpus": exclusivity["allocatedCpus"],
            "cpuAffinity": exclusivity["cpuAffinity"],
        },
        "exclusivity": exclusivity,
        "hardwareDomain": collect_hardware_domain_evidence(),
    }
