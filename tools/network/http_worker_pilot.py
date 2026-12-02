"""Verified worker placement and bounded response slots for direct HTTP pilots."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
import multiprocessing
import os
from pathlib import Path
import struct
from threading import Condition
import time
from typing import Any, Iterator

from tools.application_payloads import fixture, measured_execute

CONTROL_AFFINITY_CONTRACT = "all-server-threads/v1"


CANONICAL_WORKER_COUNTS = (1, 2, 4)


def canonical_control_cpus(workers: int) -> list[int]:
    """Keep the original one/two-worker placement and reserve two controls."""
    if type(workers) is not int or workers not in CANONICAL_WORKER_COUNTS:
        raise ValueError("Canonical HTTP experiments require one, two, or four workers")
    first = max(2, workers)
    return [first, first + 1]


def validate_control_affinities(
    mapping: dict[Any, list[int]],
    controls: list[int],
    *,
    minimum_threads: int = 3,
) -> None:
    """Reject incomplete attestations and any control thread sharing worker CPUs."""
    if (
        not mapping
        or len(mapping) < minimum_threads
        or not controls
        or len(set(controls)) != len(controls)
        or any(
            not isinstance(cpus, list) or cpus != sorted(set(controls))
            for cpus in mapping.values()
        )
    ):
        raise ValueError("Incomplete or incorrect control-thread CPU attestation")


def _boot_worker(cpus: list[int], index: Any, ready: Any, barrier: Any) -> None:
    with index.get_lock():
        cpu = cpus[index.value]
        index.value += 1
    os.sched_setaffinity(0, {cpu})
    for workload, size in (
        ("scalar", 32768),
        ("image", 1024),
        ("compression", 1048576),
        ("object-retrieval", 1048576),
    ):
        measured_execute(workload, fixture(workload, size), time.perf_counter())
    ready.put((os.getpid(), sorted(os.sched_getaffinity(0))))
    barrier.wait(timeout=20)


def validate_partition(
    allocated: set[int], workers: list[int], controls: list[int]
) -> None:
    if (
        not workers
        or not controls
        or len(workers) != len(set(workers))
        or len(controls) != len(set(controls))
        or set(workers) & set(controls)
        or set(workers) | set(controls) != allocated
    ):
        raise ValueError(
            "Pilot worker and control CPUs must partition the allocated guest CPUs"
        )


def boot_workers(
    cpus: list[int], controls: list[int]
) -> tuple[ProcessPoolExecutor, dict[int, int]]:
    allocated = set(os.sched_getaffinity(0))
    validate_partition(allocated, cpus, controls)
    # Linux affinity is per thread. Pin before ProcessPoolExecutor starts its
    # manager/feeder threads so they inherit the control partition. Pinning only
    # the main thread after pool startup leaves IPC threads on worker CPUs.
    os.sched_setaffinity(0, set(controls))
    executor: ProcessPoolExecutor | None = None
    try:
        ctx = multiprocessing.get_context("forkserver")
        ready = ctx.Queue()
        executor = ProcessPoolExecutor(
            max_workers=len(cpus),
            mp_context=ctx,
            initializer=_boot_worker,
            initargs=(cpus, ctx.Value("i", 0), ready, ctx.Barrier(len(cpus))),
        )
        # All initializers wait at the barrier, so queued calls force every
        # process to boot before any process can take a call.
        calls = [executor.submit(os.getpid) for _ in cpus]
        observations = [ready.get(timeout=25) for _ in cpus]
        mapping = {
            pid: affinity[0] for pid, affinity in observations if len(affinity) == 1
        }
        if len(mapping) != len(cpus) or set(mapping.values()) != set(cpus):
            raise RuntimeError(
                "Pilot failed to verify one booted process per worker CPU"
            )
        for call in calls:
            if call.result(timeout=25) not in mapping:
                raise RuntimeError("Unverified process accepted a boot task")
        verify_control_threads(controls)
    except BaseException:
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=True)
        os.sched_setaffinity(0, allocated)
        raise
    return executor, mapping


def verify_control_threads(
    controls: list[int], *, minimum_threads: int = 3
) -> dict[int, list[int]]:
    """Attest every live parent thread, including pool manager and IPC feeder."""
    observed: dict[int, list[int]] = {}
    for path in Path("/proc/self/task").iterdir():
        tid = int(path.name)
        try:
            observed[tid] = sorted(os.sched_getaffinity(tid))
        except ProcessLookupError:
            continue  # A request-handler thread may exit during enumeration.
    validate_control_affinities(observed, controls, minimum_threads=minimum_threads)
    return observed


def expected_response_bytes(workload: str, body: bytes) -> int:
    if workload == "scalar" and body and len(body) % 4 == 0:
        return 24
    if workload == "object-retrieval" and len(body) == 64:
        return int.from_bytes(body[:8], "little")
    if workload == "image" and len(body) >= 8:
        width, height = struct.unpack_from("<II", body)
        if width >= 2 and height >= 2 and width * height == len(body) - 8:
            return 8 + ((width + 1) // 2) * ((height + 1) // 2)
    raise ValueError("Invalid pilot application response shape")


def validate_response_size(
    workload: str, body: bytes, declared: int, maximum: int
) -> None:
    """Check the reservation without executing a data-dependent application early."""
    if not body or not 0 < declared <= maximum:
        raise ValueError("Invalid pilot response reservation")
    if workload == "compression":
        # Conservative zlib bound, including block and wrapper overhead. The
        # default level-6 kernel runs only inside measured_execute; its exact
        # output length and checksum are checked after execution.
        length = len(body)
        bound = length + (length + 7) // 8 + (length + 63) // 64 + 11
        if bound > maximum or declared > bound:
            raise ValueError("Compression can exceed the response reservation")
    elif declared != expected_response_bytes(workload, body):
        raise ValueError("Pilot result size differs from its reservation")


@dataclass
class ResponseSlot:
    requested: float
    granted: float
    reserved_slots: int
    slot_released: float | None = None

    def mark_slot_released(self) -> None:
        self.slot_released = time.perf_counter()


class ResponseBudget:
    """Reserve one bounded output slot before admission until the socket write returns."""

    def __init__(self, slots: int) -> None:
        if slots < 1:
            raise ValueError("Response slot count must be positive")
        self.slots = slots
        self.used = 0
        self.condition = Condition()

    @contextmanager
    def reserve(self) -> Iterator[ResponseSlot]:
        requested = time.perf_counter()
        with self.condition:
            self.condition.wait_for(lambda: self.used < self.slots)
            self.used += 1
            slot = ResponseSlot(requested, time.perf_counter(), self.used)
        try:
            yield slot
        finally:
            with self.condition:
                self.used -= 1
                self.condition.notify()
