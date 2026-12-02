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
    worker_cpu: int | None = None,
    control_cpus: list[int] | None = None,
) -> dict[str, Any]:
    """Build the target-side identity returned to a physical-run controller."""
    return {
        "schema": "ces-physical-agent-evidence/v2",
        "createdAtUtc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "workers": workers,
        "applicationWorker": {
            "lifecycle": "persistent",
            "tasksPerChild": None,
            "pinnedCpu": worker_cpu,
        },
        "controlPlane": {
            "pinnedCpus": sorted(control_cpus) if control_cpus is not None else None,
            "sharesWorkerCpu": (
                worker_cpu in control_cpus
                if worker_cpu is not None and control_cpus is not None
                else None
            ),
            "pinningVerified": False if control_cpus is not None else None,
            "actualCpuAffinity": None,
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
