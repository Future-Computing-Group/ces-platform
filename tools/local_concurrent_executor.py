"""Local physical FIFO executor with persistent worker processes.

This is a new measurement contract, not the legacy single-worker RQ1 replay.
The default is OS-scheduled; optional Linux placement verifies distinct cores
and disjoint controller affinity. Host exclusivity is not claimed. Workload
execution uses the existing CES measurement boundaries.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import hashlib
import math
import multiprocessing as mp
from multiprocessing.connection import Connection, wait
from multiprocessing.process import BaseProcess
import os
import time
from typing import Any

from tools.application_payloads import MAX_BYTES, execute, fixture, measured_execute
from tools.linux_worker_affinity import CpuPlacement, controller_affinity, pin_current


# A trace uses one staged fixture, a fixed worker pool, and an arrival schedule.
# The RAM values are admission credits. Python and Linux allocate memory independently.
@dataclass(frozen=True)
class LocalRunConfig:
    workers: int = 2
    tasks: int = 24
    workload: str = "scalar"
    size: int = 1_048_576
    seed: int = 1
    fixture_version: str = "legacy-v1"
    arrival_interval_seconds: float = 0.005
    task_ram_mib: float = 64.0
    ram_budget_mib: float = 256.0
    timeout_seconds: float = 60.0
    arrival_offsets_seconds: tuple[float, ...] | None = None

    def planned_offsets(self) -> tuple[float, ...]:
        if self.arrival_offsets_seconds is None:
            return tuple(
                index * self.arrival_interval_seconds for index in range(self.tasks)
            )
        return self.arrival_offsets_seconds

    def validate(self) -> None:
        for name, value, low, high in (
            ("workers", self.workers, 1, min(32, os.cpu_count() or 1)),
            ("tasks", self.tasks, 1, 512),
            ("size", self.size, 1, MAX_BYTES),
            ("seed", self.seed, 0, 2**32 - 1),
        ):
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{name} must be an integer in {low}..{high}")
        for name, value in (
            ("arrival interval", self.arrival_interval_seconds),
            ("task RAM", self.task_ram_mib),
            ("RAM budget", self.ram_budget_mib),
            ("timeout", self.timeout_seconds),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (float, int))
                or not math.isfinite(value)
            ):
                raise ValueError(f"{name} must be finite")
        if not 0 <= self.arrival_interval_seconds <= 10:
            raise ValueError("arrival interval outside 0..10 seconds")
        if not 0 < self.task_ram_mib <= self.ram_budget_mib <= 16384:
            raise ValueError(
                "task RAM must fit the reservation budget (maximum 16384 MiB)"
            )
        if not 0 < self.timeout_seconds <= 600:
            raise ValueError("timeout outside 0..600 seconds")
        if (self.tasks - 1) * self.arrival_interval_seconds >= self.timeout_seconds:
            if self.arrival_offsets_seconds is None:
                raise ValueError(
                    "arrival horizon must be shorter than the trace timeout"
                )
        if self.arrival_offsets_seconds is not None:
            offsets = self.arrival_offsets_seconds
            if (
                not isinstance(offsets, tuple)
                or len(offsets) != self.tasks
                or offsets[0] != 0
                or any(
                    type(v) not in (int, float) or not math.isfinite(v) or v < 0
                    for v in offsets
                )
                or list(offsets) != sorted(offsets)
                or offsets[-1] >= self.timeout_seconds
            ):
                raise ValueError(
                    "explicit arrival offsets must start at zero, be finite, ordered and fit the timeout"
                )
        if self.workload not in {"scalar", "image", "compression", "object-retrieval"}:
            raise ValueError("unknown workload")
        if self.workload == "scalar" and self.size % 4:
            raise ValueError("scalar size must be divisible by four")
        if self.workload == "image" and not 2 <= self.size <= 4095:
            raise ValueError("image size is its side length and must be in 2..4095")


# This process owns one slot. Its command loop lasts for the entire trace.
# The ready message confirms that warm-up and affinity checks passed before timed arrivals.
def _worker_main(
    channel: Connection,
    slot: int,
    workload: str,
    body: bytes,
    cpu: int | None = None,
    component_diagnostics: bool = False,
    deferred_validation: bool = False,
    full_payload: bool = False,
) -> None:
    """One process per slot; full-payload mode reads actual bytes in each command."""
    try:
        if deferred_validation:
            from tools.deferred_payloads import measured_execute_deferred
        if cpu is not None:
            pin_current((cpu,))
        output, warmup = measured_execute(workload, body, time.perf_counter())
        staged_input_sha = (
            hashlib.sha256(body).hexdigest() if deferred_validation else ""
        )
        ready = {
            "kind": "ready",
            "slot": slot,
            "pid": os.getpid(),
            "checksum": hashlib.sha256(output).hexdigest(),
            "warmup": warmup,
            "pinnedCpu": cpu,
            "verifiedAffinity": (
                sorted(os.sched_getaffinity(0)) if cpu is not None else None
            ),
        }
        if deferred_validation:
            ready["stagedInputSha256"] = staged_input_sha
        channel.send(ready)
        while True:
            command = channel.recv()
            if command is None:
                return
            command_received = time.perf_counter() if component_diagnostics else None
            before_affinity = (
                sorted(os.sched_getaffinity(0)) if cpu is not None else None
            )
            if cpu is not None and before_affinity != [cpu]:
                raise RuntimeError("worker CPU affinity changed before execution")
            if deferred_validation:
                output, observation = measured_execute_deferred(
                    workload,
                    body,
                    command["submitted"],
                    staged_input_sha256=staged_input_sha,
                )
            else:
                actual_workload = command["workload"] if full_payload else workload
                actual_body = command["body"] if full_payload else body
                if full_payload and (
                    actual_workload != workload
                    or not isinstance(actual_body, bytes)
                    or not 0 < len(actual_body) <= MAX_BYTES
                ):
                    raise ValueError("Invalid full-payload worker command")
                output, observation = measured_execute(
                    actual_workload, actual_body, command["submitted"]
                )
            if cpu is not None and set(os.sched_getaffinity(0)) != {cpu}:
                raise RuntimeError("worker CPU affinity changed during execution")
            if cpu is not None:
                observation.update(
                    cpuAffinityBefore=before_affinity,
                    cpuAffinityAfter=sorted(os.sched_getaffinity(0)),
                )
            # Application finish is already recorded. Affinity checks, output hashing,
            # and result serialization contribute to the interval before slot release.
            if deferred_validation:
                message = {
                    "kind": "result",
                    "taskId": command["taskId"],
                    "slot": slot,
                    "pid": os.getpid(),
                    "output": output,
                    "outputBytes": len(output),
                    "observation": observation,
                }
            elif full_payload:
                message = {
                    "kind": "result",
                    "taskId": command["taskId"],
                    "slot": slot,
                    "pid": os.getpid(),
                    "output": output,
                    "checksum": observation["outputSha256"],
                    "outputBytes": len(output),
                    "observation": observation,
                }
            else:
                message = {
                    "kind": "result",
                    "taskId": command["taskId"],
                    "slot": slot,
                    "pid": os.getpid(),
                    "checksum": hashlib.sha256(output).hexdigest(),
                    "outputBytes": len(output),
                    "observation": observation,
                }
            if component_diagnostics:
                message["componentTiming"] = {
                    "commandReceived": command_received,
                    "resultSendStarted": time.perf_counter(),
                }
            # The legacy protocol sends metadata; full-payload HTTP also sends output bytes.
            channel.send(message)
    except (EOFError, BrokenPipeError):
        return
    except Exception as exc:
        try:
            channel.send(
                {
                    "kind": "error",
                    "errorType": type(exc).__name__,
                    "message": str(exc),
                    "slot": slot,
                }
            )
        except (EOFError, BrokenPipeError, OSError):
            pass
    finally:
        channel.close()


@dataclass
class Worker:
    # The parent holds this handle for one stable slot and its command/result connection.
    slot: int
    process: BaseProcess
    channel: Connection
    warmup: dict[str, Any] | None = None


# Create workers before the trace clock starts, then reuse their duplex connections.
# A new trace creates a new pool and repeats warm-up.
class LocalWorkerPool:
    """Own every child explicitly so failure/timeout cleanup is bounded."""

    def __init__(
        self,
        config: LocalRunConfig,
        body: bytes,
        expected: str,
        worker_cpus: tuple[int, ...] | None = None,
        component_diagnostics: bool = False,
        deferred_validation: bool = False,
        full_payload: bool = False,
    ) -> None:
        self.workers: list[Worker] = []
        self.started = time.perf_counter()
        if deferred_validation and full_payload:
            raise ValueError(
                "Full payload verification and deferred validation are distinct protocols"
            )
        if deferred_validation and (
            config.workload != "scalar"
            or config.size != 32768
            or not isinstance(body, bytes)
            or len(body) != 32768
        ):
            raise ValueError("deferred validation is versioned for scalar 32 KiB only")
        staged_input_sha = (
            hashlib.sha256(body).hexdigest() if deferred_validation else None
        )
        if worker_cpus is not None and len(worker_cpus) != config.workers:
            raise ValueError("CPU mapping must name every worker")
        context = mp.get_context("spawn")
        try:
            for slot in range(config.workers):
                parent, child = context.Pipe(duplex=True)
                process = context.Process(
                    target=_worker_main,
                    args=(
                        child,
                        slot,
                        config.workload,
                        body,
                        worker_cpus[slot] if worker_cpus else None,
                        component_diagnostics,
                        deferred_validation,
                        full_payload,
                    ),
                    name=f"ces-local-worker-{slot}",
                )
                try:
                    process.start()
                except BaseException:
                    parent.close()
                    raise
                finally:
                    child.close()
                self.workers.append(Worker(slot, process, parent))
            deadline = time.perf_counter() + 30
            for worker in self.workers:
                if not worker.channel.poll(max(0, deadline - time.perf_counter())):
                    raise TimeoutError("worker startup/warm-up timed out")
                message = worker.channel.recv()
                if (
                    message.get("kind") != "ready"
                    or message.get("slot") != worker.slot
                    or message.get("pid") != worker.process.pid
                    or message.get("checksum") != expected
                ):
                    raise RuntimeError(
                        "worker warm-up identity/checksum verification failed"
                    )
                observation = message["warmup"]
                if (
                    deferred_validation
                    and message.get("stagedInputSha256") != staged_input_sha
                ):
                    raise RuntimeError("staged worker input identity mismatch")
                if worker_cpus is not None and (
                    message.get("verifiedAffinity") != [worker_cpus[worker.slot]]
                    or set(os.sched_getaffinity(worker.process.pid))
                    != {worker_cpus[worker.slot]}
                ):
                    raise RuntimeError("worker live affinity verification failed")
                if not (
                    self.started
                    <= observation["workerStartedMonotonicSeconds"]
                    <= observation["workerFinishedMonotonicSeconds"]
                    <= time.perf_counter()
                ):
                    raise RuntimeError(
                        "parent and worker monotonic clocks are incompatible"
                    )
                worker.warmup = message
            if len({worker.process.pid for worker in self.workers}) != config.workers:
                raise RuntimeError("workers must have distinct process identities")
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        for worker in self.workers:
            try:
                worker.channel.send(None)
            except (BrokenPipeError, EOFError, OSError):
                pass
        deadline = time.perf_counter() + 1
        for worker in self.workers:
            worker.process.join(timeout=max(0, deadline - time.perf_counter()))
        for worker in self.workers:
            if worker.process.is_alive():
                worker.process.terminate()
        for worker in self.workers:
            worker.process.join(timeout=1)
            if worker.process.is_alive():
                worker.process.kill()
                worker.process.join(timeout=1)
            worker.channel.close()

    def __enter__(self) -> LocalWorkerPool:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


# Summaries are derived from the recorded task rows. Keep the raw timestamps
# so the campaign can audit the boundaries and recompute statistics independently.
def summarize_tasks(rows: list[dict[str, Any]], origin: float) -> dict[str, Any]:
    """Describe measured completion and interval overlap, not assigned CPU cores."""
    import statistics

    successful = [row for row in rows if row["status"] == "SUCCESS"]
    events: list[tuple[float, int]] = []
    for row in successful:
        events.extend([(row["executionStarted"], 1), (row["executionFinished"], -1)])
    occupied = peak = 0
    for _, change in sorted(events):  # finishes precede starts at an equal time
        occupied += change
        peak = max(peak, occupied)
    completed_window = (
        max((row["resultReceived"] for row in successful), default=origin) - origin
    )
    execution_window = max(
        (row["executionFinished"] for row in successful), default=origin
    ) - min((row["executionStarted"] for row in successful), default=origin)
    cpu = sum(row["resourceObservation"]["processCpuSeconds"] for row in successful)
    complete = len(successful) == len(rows)
    return {
        "submittedTaskCount": len(rows),
        "successfulTaskCount": len(successful),
        "completionFraction": len(successful) / len(rows) if rows else 0,
        "maxOverlappingExecutionIntervals": peak,
        "workerPidsUsed": sorted({row["workerPid"] for row in successful}),
        "completedResultWindowSeconds": completed_window,
        "throughputTasksPerSecond": (
            len(rows) / completed_window if complete and completed_window > 0 else None
        ),
        "throughputWindow": "planned first release to final result receipt; includes queue and IPC, excludes warm-up",
        "aggregateProcessCpuSeconds": cpu,
        "cpuSecondsPerExecutionWindowSecond": (
            cpu / execution_window if execution_window > 0 else None
        ),
        "medianQueueSeconds": (
            statistics.median(row["queueSeconds"] for row in successful)
            if successful
            else None
        ),
        "medianExecutionSeconds": (
            statistics.median(row["executionSeconds"] for row in successful)
            if successful
            else None
        ),
        "maximumReleaseLatenessSeconds": max(
            (row.get("releaseLatenessSeconds", 0) for row in rows), default=0
        ),
        "timingSummaryPopulation": "successful tasks only; throughput withheld for incomplete traces",
    }


# Legacy shared scheduler. The V6 acquisition wrapper selects the separated path.
def execute_schedule(
    config: LocalRunConfig,
    pool: LocalWorkerPool,
    expected: str,
    input_sha: str,
    output_bytes: int,
    *,
    diagnostics: bool = False,
) -> dict[str, Any]:
    """Open-loop releases with FIFO admission and controller-observed slot release.

    Task arrivals are independent of completion; late releases are retained, not
    re-anchored. IPC/result handling occupies the slot until the parent receives
    its result. Memory is a logical reservation, not an OS-enforced RSS limit.
    """
    origin = time.perf_counter() + 0.05
    deadline = origin + config.timeout_seconds
    rows: list[dict[str, Any]] = [
        {
            "taskId": index + 1,
            "status": "NOT_RELEASED",
            "plannedArrivalOffsetSeconds": index * config.arrival_interval_seconds,
            "plannedArrival": origin + index * config.arrival_interval_seconds,
        }
        for index in range(config.tasks)
    ]
    pending: deque[int] = deque()
    busy: dict[int, int] = {}
    reserved = 0.0
    next_task = completed = 0
    failure: str | None = None
    controller_loops: list[dict[str, Any]] = []
    try:
        while completed < config.tasks:
            diagnostic: dict[str, Any] | None = None
            if diagnostics:
                diagnostic = {
                    "loopIndex": len(controller_loops),
                    "phases": [],
                    "started": time.perf_counter(),
                    "threadCpuStarted": time.thread_time(),
                }
                controller_loops.append(diagnostic)

            def mark_phase(name: str) -> None:
                if diagnostic is not None:
                    diagnostic["phases"].append(
                        {
                            "name": name,
                            "finished": time.perf_counter(),
                            "threadCpuFinished": time.thread_time(),
                        }
                    )

            now = time.perf_counter()
            if now >= deadline:
                raise TimeoutError("trace execution exceeded its timeout")
            for worker in pool.workers:
                if not worker.process.is_alive():
                    raise RuntimeError(f"worker {worker.slot} exited unexpectedly")
            mark_phase("workerHealth")
            while (
                next_task < config.tasks
                and rows[next_task]["plannedArrival"] <= time.perf_counter()
            ):
                row = rows[next_task]
                released = time.perf_counter()
                row.update(
                    status="QUEUED",
                    released=released,
                    releaseLatenessSeconds=released - row["plannedArrival"],
                    activeWorkersAtArrival=len(busy),
                    queueDepthAtArrival=len(pending),
                )
                if diagnostic is not None:
                    row["releaseLoopIndex"] = diagnostic["loopIndex"]
                pending.append(next_task)
                next_task += 1
            mark_phase("arrivalRelease")
            for slot, index in list(busy.items()):
                worker = pool.workers[slot]
                if not worker.channel.poll():
                    continue
                message = worker.channel.recv()
                received = time.perf_counter()
                row = rows[index]
                if (
                    message.get("kind") != "result"
                    or message.get("taskId") != row["taskId"]
                    or message.get("slot") != slot
                    or message.get("pid") != worker.process.pid
                    or message.get("checksum") != expected
                    or message.get("outputBytes") != output_bytes
                ):
                    raise RuntimeError(
                        f"worker {slot} result identity/checksum verification failed"
                    )
                observation = message["observation"]
                started, finished = (
                    observation["workerStartedMonotonicSeconds"],
                    observation["workerFinishedMonotonicSeconds"],
                )
                if (
                    observation["inputSha256"] != input_sha
                    or observation["outputSha256"] != expected
                    or observation["workerProcessId"] != worker.process.pid
                    or not row["released"]
                    <= row["dispatched"]
                    <= started
                    <= finished
                    <= received
                ):
                    raise RuntimeError(
                        "task measurement identity or timing contract violated"
                    )
                if (
                    not math.isfinite(observation["processCpuSeconds"])
                    or observation["processCpuSeconds"] < 0
                    or not math.isclose(
                        observation["serviceElapsedSeconds"],
                        finished - started,
                        rel_tol=1e-6,
                        abs_tol=1e-8,
                    )
                ):
                    raise RuntimeError(
                        "worker CPU or execution-duration measurement is invalid"
                    )
                row.update(
                    status="SUCCESS",
                    executionStarted=started,
                    executionFinished=finished,
                    resultReceived=received,
                    workerReleased=received,
                    checksum=expected,
                    resourceObservation=observation,
                    queueSeconds=started - row["released"],
                    admissionWaitSeconds=row["dispatched"] - row["released"],
                    dispatchToExecutionSeconds=started - row["dispatched"],
                    executionSeconds=finished - started,
                    serverSojournSeconds=finished - row["released"],
                    resultLatencySeconds=received - row["released"],
                    workerOccupancySeconds=received - row["dispatched"],
                )
                del busy[slot]
                reserved -= config.task_ram_mib
                completed += 1
            mark_phase("resultCollection")
            for worker in pool.workers:
                if (
                    not pending
                    or worker.slot in busy
                    or reserved + config.task_ram_mib > config.ram_budget_mib + 1e-9
                ):
                    continue
                index = pending.popleft()
                row = rows[index]
                submitted = time.perf_counter()
                row.update(
                    status="RUNNING",
                    workerSlot=worker.slot,
                    workerPid=worker.process.pid,
                    dispatched=submitted,
                    activeWorkersAtAdmission=len(busy),
                    ramReservationMiB=config.task_ram_mib,
                )
                busy[worker.slot] = index
                reserved += config.task_ram_mib
                worker.channel.send({"taskId": row["taskId"], "submitted": submitted})
            mark_phase("dispatch")
            if completed == config.tasks:
                break
            next_arrival = (
                rows[next_task]["plannedArrival"]
                if next_task < config.tasks
                else deadline
            )
            wait_seconds = max(0, min(next_arrival, deadline) - time.perf_counter())
            if diagnostic is not None:
                diagnostic.update(
                    waitRequestedSeconds=wait_seconds,
                    nextArrivalDeadline=next_arrival,
                    busyWorkerCount=len(busy),
                    queueDepth=len(pending),
                    waitStarted=time.perf_counter(),
                )
            # Include sentinels to detect an idle or active worker crash promptly.
            ready = wait(
                [worker.channel for worker in pool.workers if worker.slot in busy]
                + [worker.process.sentinel for worker in pool.workers],
                timeout=wait_seconds,
            )
            mark_phase("wait")
            if diagnostic is not None:
                diagnostic["readyObjectCount"] = len(ready)
    except Exception as exc:
        failure = f"{type(exc).__name__}: {exc}"
        for row in rows:
            if row["status"] != "SUCCESS":
                row["statusAtAbort"] = row["status"]
                row["status"] = "FAILED" if row["status"] == "RUNNING" else "CANCELLED"
                row["failureReason"] = failure
    result = {
        "schema": "ces-local-concurrent-trace/v1",
        "status": "FAILED" if failure else "SUCCESS",
        "failureReason": failure,
        "config": asdict(config),
        "targetMonotonicStartSeconds": origin,
        "tasks": rows,
        "summary": summarize_tasks(rows, origin),
    }
    if diagnostics:
        result["controllerDiagnostics"] = {
            "schema": "ces-controller-phase-timing/v1",
            "clock": "perf_counter wall time and controller-thread thread_time",
            "loops": controller_loops,
        }
    return result


def run_local_trace(
    config: LocalRunConfig,
    *,
    diagnostics: bool = False,
    scheduler: str = "shared",
    arrival_wait: str = "event",
    placement: CpuPlacement | None = None,
    component_diagnostics: bool = False,
    controller_diagnostics: bool = False,
    controller_gc_diagnostics: bool = False,
    bounded_components: bool = False,
    diagnostic_parts: str | None = None,
    poll_window_components: bool = False,
    deferred_validation: bool = False,
) -> dict[str, Any]:
    config.validate()
    if deferred_validation and (
        scheduler != "separated"
        or config.workload != "scalar"
        or config.size != 32768
        or diagnostics
        or controller_diagnostics
        or controller_gc_diagnostics
        or diagnostic_parts is not None
        or component_diagnostics != poll_window_components
    ):
        raise ValueError(
            "deferred validation requires scalar 32 KiB separated ordinary or poll-window capture"
        )
    if poll_window_components and (
        scheduler != "separated"
        or not component_diagnostics
        or not bounded_components
        or diagnostic_parts is not None
        or controller_diagnostics
        or controller_gc_diagnostics
        or diagnostics
    ):
        raise ValueError(
            "poll-window capture requires separated bounded full components without other observers"
        )
    if diagnostic_parts is not None and (
        diagnostic_parts not in ("worker_only", "controller_only")
        or scheduler != "separated"
        or component_diagnostics
        or bounded_components
        or controller_diagnostics
        or controller_gc_diagnostics
    ):
        raise ValueError(
            "partial diagnostics require separated execution and exclude other observation flags"
        )
    if bounded_components and (
        scheduler != "separated"
        or not component_diagnostics
        or controller_diagnostics
        or controller_gc_diagnostics
    ):
        raise ValueError(
            "bounded components require separated component mode without other observers"
        )
    if scheduler not in {"shared", "separated"}:
        raise ValueError("scheduler must be shared or separated")
    if config.arrival_offsets_seconds is not None and scheduler != "separated":
        raise ValueError("explicit arrival schedules require the separated scheduler")
    if controller_gc_diagnostics and (
        scheduler != "separated" or controller_diagnostics
    ):
        raise ValueError(
            "GC-only diagnostics require separated execution and exclude full observation"
        )
    if controller_diagnostics and (
        scheduler != "separated" or not component_diagnostics
    ):
        raise ValueError(
            "controller diagnostics require separated component observation"
        )
    if component_diagnostics and scheduler != "separated":
        raise ValueError("component diagnostics require the separated collector")
    if arrival_wait not in {"event", "selector"} or (
        scheduler == "shared" and arrival_wait != "event"
    ):
        raise ValueError(
            "event/selector arrival wait requires separated scheduler; shared uses its original wait"
        )
    from tools.campaign_fixtures import campaign_fixture

    # Stage one fixture and compute its reference checksum outside the measured schedule.
    # The application executes on each task; only the input and expected output are reused.
    body = campaign_fixture(
        config.workload, config.size, config.seed, config.fixture_version
    )
    output = execute(config.workload, body)
    expected = hashlib.sha256(output).hexdigest()
    input_sha = hashlib.sha256(body).hexdigest()
    if placement is not None and len(placement.workers) != config.workers:
        raise ValueError("CPU mapping must name every worker")
    with (
        controller_affinity(placement) as affinity,
        LocalWorkerPool(
            config,
            body,
            expected,
            placement.workers if placement else None,
            component_diagnostics or diagnostic_parts == "worker_only",
            deferred_validation=deferred_validation,
        ) as pool,
    ):
        if scheduler == "separated":
            from tools.server_timing.separated_local_executor import (
                execute_separated_schedule,
            )

            result = execute_separated_schedule(
                config,
                pool,
                expected,
                input_sha,
                len(output),
                diagnostics=diagnostics,
                arrival_wait=arrival_wait,
                component_diagnostics=component_diagnostics
                or diagnostic_parts == "controller_only",
                controller_diagnostics=controller_diagnostics,
                controller_gc_diagnostics=controller_gc_diagnostics,
                bounded_components=bounded_components
                or diagnostic_parts == "controller_only",
                diagnostic_parts=diagnostic_parts,
                poll_window_components=poll_window_components,
                deferred_validation=deferred_validation,
            )
        else:
            cpu_started = time.thread_time()
            result = execute_schedule(
                config, pool, expected, input_sha, len(output), diagnostics=diagnostics
            )
            result["controllerCpu"] = {
                "totalThreadSeconds": time.thread_time() - cpu_started,
                "scope": "shared scheduler/collector thread",
            }
        result["workers"] = [worker.warmup for worker in pool.workers]
        if placement is not None:
            result["affinity"] = affinity
            result["affinity"]["controllerVerifiedAfter"] = sorted(
                os.sched_getaffinity(0)
            )
            if set(os.sched_getaffinity(0)) != set(placement.controller):
                raise RuntimeError("controller affinity changed during trace")
            if (
                scheduler == "separated"
                and result["collectorAffinityStartEnd"]
                != [list(placement.controller)] * 2
            ):
                raise RuntimeError("collector affinity verification failed")
        result["fixture"] = {
            "inputSha256": input_sha,
            "expectedChecksum": expected,
            "inputBytes": len(body),
            "outputBytes": len(output),
        }
        result["contract"] = {
            "scheduler": scheduler,
            "affinityMode": "os-scheduled",
            "dedicatedCorePlacementVerified": False,
            "exclusiveHostVerified": False,
            "processStartMethod": "spawn",
            "workerLifecycle": "persistent; each process warmed before measured arrivals",
            "inputStaging": "one deterministic fixture per trace, staged in every worker before timing",
            "admission": "shared FIFO, bounded slots and logical RAM reservations; no swap",
            "workerRelease": "controller receipt of result, including IPC/bookkeeping after workload finish",
            "arrivals": "open-loop fixed offsets; actual release lateness retained",
            "scope": "local execution and queue measurements; no simulated or physical network transfer",
        }
        if placement is not None:
            result["contract"].update(
                affinityMode="linux-pinned-distinct-physical-cores",
                dedicatedCorePlacementVerified=True,
                corePlacementLimit="verified disjoint affinity and physical topology; host exclusivity not asserted",
            )
        if scheduler == "separated":
            result["contract"].update(
                schedulerArchitecture="deadline producer plus separate IPC collector thread; shared Python GIL",
                workerRelease="collector verifies result and releases reservation; timestamp recorded separately from receipt",
                workerOccupancyMetric="receipt minus IPC dispatch, as in v1; reservationOccupancySeconds additionally covers admission through slot release",
            )
        if config.arrival_offsets_seconds is not None:
            result["contract"][
                "arrivals"
            ] = "open-loop explicit offsets; actual release lateness retained"
        if deferred_validation:
            from tools.deferred_validation import CONTRACT

            result["contract"].update(
                measurementContract=CONTRACT,
                workerRelease="collector receives result and checks routing identity; releases reservation before deferred full verification",
                verification="input hash before arrivals; output hash and full verification after collector termination; invalid trace rejected",
                resultValidationSeconds="legacy field alias for receipt-to-release bookkeeping; excludes deferred verification",
            )
        return result
