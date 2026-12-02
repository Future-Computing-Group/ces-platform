"""Fail-fast Linux physical-core mapping and scoped controller affinity."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import sys
from typing import Any, Iterator, Mapping, Sequence


def parse_cpu_list(text: str) -> tuple[int, ...]:
    values: set[int] = set()
    for component in text.strip().split(","):
        bounds = component.split("-")
        if len(bounds) not in (1, 2):
            raise ValueError("invalid CPU list")
        low, high = int(bounds[0]), int(bounds[-1])
        if low < 0 or high < low or high - low > 65536:
            raise ValueError("invalid CPU range")
        values.update(range(low, high + 1))
    return tuple(sorted(values))


def read_topology(
    cpus: Sequence[int], root: Path = Path("/sys/devices/system/cpu")
) -> dict[int, dict[str, Any]]:
    result = {}
    for cpu in cpus:
        folder = root / f"cpu{cpu}" / "topology"
        result[cpu] = {
            "package": int((folder / "physical_package_id").read_text()),
            "core": int((folder / "core_id").read_text()),
            "siblings": list(
                parse_cpu_list((folder / "thread_siblings_list").read_text())
            ),
        }
        if cpu not in result[cpu]["siblings"]:
            raise ValueError("CPU is missing from its physical-core sibling set")
    return result


@dataclass(frozen=True)
class CpuPlacement:
    # Each worker gets one CPU. The producer and collector share the controller mask.
    workers: tuple[int, ...]
    controller: tuple[int, ...]
    allowed: tuple[int, ...]

    def validate(self, topology: Mapping[int, Mapping[str, Any]]) -> None:
        selected = self.workers + self.controller
        if (
            not self.workers
            or not self.controller
            or len(set(selected)) != len(selected)
        ):
            raise ValueError("worker/controller CPUs must be nonempty and disjoint")
        if not set(selected) <= set(self.allowed):
            raise ValueError("selected CPU is outside the allocation affinity")
        physical = set()
        siblings: set[int] = set()
        for cpu in selected:
            info = topology[cpu]
            key = (info["package"], info["core"])
            if key in physical or siblings.intersection(info["siblings"]):
                raise ValueError("selected CPUs share a physical core")
            physical.add(key)
            siblings.update(info["siblings"])

    def evidence(self) -> dict[str, Any]:
        topology = read_topology(self.allowed)
        self.validate(topology)
        return {
            **asdict(self),
            "topology": topology,
            "placement": "distinct physical cores; disjoint worker/controller masks",
            "exclusiveHostVerified": False,
        }


# Select from the process affinity mask so a worker stays inside its Slurm allocation.
# Deduplicate by physical package/core identity to avoid assigning SMT siblings.
def discover_placement(workers: int = 4, controller_cores: int = 2) -> CpuPlacement:
    if sys.platform != "linux" or not hasattr(os, "sched_setaffinity"):
        raise ValueError("pinned execution requires Linux CPU affinity")
    if workers < 1 or controller_cores < 1:
        raise ValueError("worker and controller counts must be positive")
    allowed = tuple(sorted(os.sched_getaffinity(0)))
    topology = read_topology(allowed)
    chosen: list[int] = []
    cores = set()
    for cpu in allowed:
        key = (topology[cpu]["package"], topology[cpu]["core"])
        if key not in cores:
            chosen.append(cpu)
            cores.add(key)
    if len(chosen) < workers + controller_cores:
        raise ValueError(
            "allocation lacks enough distinct physical cores for workers and controller"
        )
    plan = CpuPlacement(
        tuple(chosen[:workers]),
        tuple(chosen[workers : workers + controller_cores]),
        allowed,
    )
    plan.validate(topology)
    return plan


# On Linux, PID 0 applies affinity to the calling thread. Verify the effective mask
# after setting it so a restricted allocation cannot silently alter the mapping.
def pin_current(cpus: Sequence[int]) -> None:
    os.sched_setaffinity(0, set(cpus))
    if set(os.sched_getaffinity(0)) != set(cpus):
        raise RuntimeError("requested CPU affinity was not applied")


@contextmanager
def controller_affinity(plan: CpuPlacement | None) -> Iterator[dict[str, Any] | None]:
    if plan is None:
        yield None
        return
    if sys.platform != "linux" or not hasattr(os, "sched_setaffinity"):
        raise ValueError("pinned execution requires Linux CPU affinity")
    original = tuple(sorted(os.sched_getaffinity(0)))
    if not set(plan.workers + plan.controller) <= set(original):
        raise ValueError("placement no longer fits the live allocation")
    if len(list(Path("/proc/self/task").iterdir())) != 1:
        raise ValueError(
            "controller affinity must be established before creating threads"
        )
    evidence = plan.evidence()
    try:
        pin_current(plan.controller)
        yield evidence
    finally:
        pin_current(original)
