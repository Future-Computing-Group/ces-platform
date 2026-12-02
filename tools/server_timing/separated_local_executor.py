"""Independent deadline producer and event-driven FIFO worker collector.

The producer never reads worker IPC. Shared-state locks cover only bookkeeping;
no wait, send, receive, checksum verification, or process join holds that lock.
"""

from __future__ import annotations

from collections import deque
from contextlib import ExitStack
from dataclasses import asdict
import math
import os
import selectors
import socket
import threading
import time
from typing import Any

from tools.local_concurrent_executor import (
    LocalRunConfig,
    LocalWorkerPool,
    summarize_tasks,
)


def wait_until_deadline(deadline: float, cancelled: threading.Event) -> float | None:
    """Interruptible positive waits only; an overdue deadline causes no OS wait."""
    if not math.isfinite(deadline):
        raise ValueError("deadline must be finite")
    while not cancelled.is_set():
        now = time.perf_counter()
        remaining = deadline - now
        if remaining <= 0:
            return now
        if cancelled.wait(remaining):
            return None
    return None


# Wait on an absolute monotonic deadline. Cancellation wakes the producer
# promptly when the collector fails or shuts down.
class DeadlineWaiter:
    """One producer, cancellable by its collector; close only after both stop.

    The selector is persistent and watches only a cancellation socket. Positive
    timeout expiry drives arrivals; readiness never fabricates a timer expiry.
    """

    def __init__(self, method: str = "event") -> None:
        if method not in {"event", "selector"}:
            raise ValueError("arrival wait must be event or selector")
        self.method = method
        self.cancelled = threading.Event()
        self._resources = ExitStack()
        self._selector: selectors.BaseSelector | None = None
        self._writer: socket.socket | None = None
        self.backend = "threading.Event.wait"
        try:
            if method == "selector":
                reader, writer = socket.socketpair()
                self._resources.enter_context(reader)
                self._resources.enter_context(writer)
                reader.setblocking(False)
                writer.setblocking(False)
                self._writer = writer
                self._selector = self._resources.enter_context(
                    selectors.DefaultSelector()
                )
                self._selector.register(reader, selectors.EVENT_READ)
                self.backend = type(self._selector).__name__
        except BaseException:
            self._resources.close()
            raise

    def __enter__(self) -> DeadlineWaiter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def cancel(self) -> None:
        self.cancelled.set()
        if self._writer is not None:
            try:
                self._writer.send(b"c")
            except BlockingIOError:
                pass  # A pending cancellation byte already makes it readable.

    def close(self) -> None:
        self._resources.close()

    def wait_until(self, deadline: float) -> float | None:
        if self._selector is None:
            return wait_until_deadline(deadline, self.cancelled)
        if not math.isfinite(deadline):
            raise ValueError("deadline must be finite")
        while not self.cancelled.is_set():
            now = time.perf_counter()
            remaining = deadline - now
            if remaining <= 0:
                return now
            self._selector.select(remaining)
        return None


# Validate the local result envelope before the caller can free the slot.
# The workload finish timestamp is earlier than result receipt and verification.
def verify_result(
    message: dict[str, Any],
    row: dict[str, Any],
    *,
    slot: int,
    pid: int | None,
    expected: str,
    input_sha: str,
    output_bytes: int,
    received: float,
) -> dict[str, Any]:
    if (
        message.get("kind") != "result"
        or message.get("taskId") != row["taskId"]
        or message.get("slot") != slot
        or message.get("pid") != pid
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
        or observation["workerProcessId"] != pid
        or not row["released"]
        <= row["admitted"]
        <= row["dispatched"]
        <= started
        <= finished
        <= received
    ):
        raise RuntimeError("task measurement identity or timing contract violated")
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
        raise RuntimeError("worker CPU or execution-duration measurement is invalid")
    # Some historical field names use dispatch as a boundary. For V6, queueSeconds
    # is release to application start, and reservationOccupancySeconds (set by the
    # caller at verification) is admission to verified release.
    return dict(
        executionStarted=started,
        executionFinished=finished,
        resultReceived=received,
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


def execute_separated_schedule(
    config: LocalRunConfig,
    pool: LocalWorkerPool,
    expected: str,
    input_sha: str,
    output_bytes: int,
    *,
    diagnostics: bool = False,
    arrival_wait: str = "event",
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
        config.workload != "scalar"
        or config.size != 32768
        or controller_diagnostics
        or controller_gc_diagnostics
        or diagnostics
        or diagnostic_parts is not None
        or component_diagnostics != poll_window_components
    ):
        raise ValueError("invalid deferred-validation measurement configuration")
    if poll_window_components and (
        not component_diagnostics
        or not bounded_components
        or diagnostic_parts is not None
        or controller_diagnostics
        or controller_gc_diagnostics
        or diagnostics
    ):
        raise ValueError(
            "poll-window capture requires bounded full components without other observers"
        )
    if diagnostic_parts is not None and (
        diagnostic_parts not in ("worker_only", "controller_only")
        or controller_diagnostics
        or controller_gc_diagnostics
        or (
            diagnostic_parts == "worker_only"
            and (component_diagnostics or bounded_components)
        )
        or (
            diagnostic_parts == "controller_only"
            and not (component_diagnostics and bounded_components)
        )
    ):
        raise ValueError("inconsistent partial capture configuration")
    if bounded_components and (
        not component_diagnostics or controller_diagnostics or controller_gc_diagnostics
    ):
        raise ValueError(
            "bounded recorder requires component mode without other observers"
        )
    if controller_gc_diagnostics and controller_diagnostics:
        raise ValueError("GC-only and full observation are mutually exclusive")
    with DeadlineWaiter(arrival_wait) as waiter:
        if controller_gc_diagnostics:
            from tools.server_timing.controller_gc_observer import ControllerGcObserver

            with ControllerGcObserver() as gc_observer:
                result = _execute_separated_schedule(
                    config,
                    pool,
                    expected,
                    input_sha,
                    output_bytes,
                    diagnostics=diagnostics,
                    waiter=waiter,
                    component_diagnostics=component_diagnostics,
                    gc_observer=gc_observer,
                )
            result["controllerGcObservation"] = gc_observer.export()
            return result
        if controller_diagnostics:
            if not component_diagnostics:
                raise ValueError(
                    "controller observation requires component diagnostics"
                )
            from tools.server_timing.controller_observer import ControllerObserver

            with ControllerObserver(config.tasks) as observer:
                result = _execute_separated_schedule(
                    config,
                    pool,
                    expected,
                    input_sha,
                    output_bytes,
                    diagnostics=diagnostics,
                    waiter=waiter,
                    component_diagnostics=True,
                    observer=observer,
                )
            result["controllerObservation"] = observer.export()
            return result
        return _execute_separated_schedule(
            config,
            pool,
            expected,
            input_sha,
            output_bytes,
            diagnostics=diagnostics,
            waiter=waiter,
            component_diagnostics=component_diagnostics,
            bounded_components=bounded_components,
            diagnostic_parts=diagnostic_parts,
            poll_window_components=poll_window_components,
            deferred_validation=deferred_validation,
        )


def _execute_separated_schedule(
    config: LocalRunConfig,
    pool: LocalWorkerPool,
    expected: str,
    input_sha: str,
    output_bytes: int,
    *,
    diagnostics: bool,
    waiter: DeadlineWaiter,
    component_diagnostics: bool = False,
    observer: Any = None,
    gc_observer: Any = None,
    bounded_components: bool = False,
    diagnostic_parts: str | None = None,
    poll_window_components: bool = False,
    deferred_validation: bool = False,
) -> dict[str, Any]:
    deferred_messages: list[tuple[dict[str, Any], float] | None] = (
        [None] * config.tasks if deferred_validation else []
    )
    if deferred_validation:
        from tools.deferred_validation import check_envelope
    recorder = None
    if bounded_components:
        from tools.server_timing.bounded_component_recorder import (
            BoundedComponentRecorder,
        )

        recorder = BoundedComponentRecorder(
            config.tasks,
            config.workers,
            worker_components=diagnostic_parts != "controller_only",
            phase_snapshots=not poll_window_components,
        )
    origin = time.perf_counter() + 0.05
    deadline = origin + config.timeout_seconds
    # All thread and worker timestamps use the same monotonic clock on this node.
    # The planned offsets set deadlines; the actual enqueue timestamps define arrivals.
    offsets = config.planned_offsets()
    rows: list[dict[str, Any]] = [
        {
            "taskId": index + 1,
            "status": "NOT_RELEASED",
            "plannedArrivalOffsetSeconds": offsets[index],
            "plannedArrival": origin + offsets[index],
        }
        for index in range(config.tasks)
    ]
    pending: deque[int] = deque()
    busy: dict[int, int] = {}
    lock = threading.Lock()
    admission_lock = observer.wrap(lock, "collector", "admission") if observer else lock
    phase_lock = observer.wrap(lock, "collector", "phase") if observer else lock
    verification_lock = (
        observer.wrap(lock, "collector", "verification") if observer else lock
    )
    producer_lock = observer.wrap(lock, "producer", "producer") if observer else lock
    poll_lock = observer.wrap(lock, "collector", "poll_state") if observer else lock
    cancelled, done = waiter.cancelled, threading.Event()
    failures: list[str] = []
    events: list[dict[str, Any]] = []
    collector_cpu: list[float] = []
    collector_affinity: list[list[int]] = []
    admission_passes: list[dict[str, Any]] = []
    poll_windows: list[dict[str, Any]] = []
    collector_state: dict[str, Any] = {"phase": "STARTING", "pollId": None}
    # The socket pair only wakes the collector. Task IDs remain in the FIFO, and
    # commands and results use the separate worker connections.
    wake_read, wake_write = socket.socketpair()
    wake_read.setblocking(False)
    wake_write.setblocking(False)

    def notify() -> tuple[float, float] | None:
        started = time.perf_counter() if component_diagnostics else None
        try:
            wake_write.send(b"a")
        except BlockingIOError:
            pass  # Existing unread notifications already wake the collector.
        return (started, time.perf_counter()) if component_diagnostics else None

    def phase(name: str) -> None:
        if component_diagnostics and not poll_window_components:
            with phase_lock:
                collector_state["phase"] = name

    def fail(exc: BaseException) -> None:
        with lock:
            if not failures:
                failures.append(f"{type(exc).__name__}: {exc}")
        waiter.cancel()

    def collect() -> None:
        cpu_start = time.thread_time()
        if gc_observer:
            gc_observer.register("collector")
        if observer:
            observer.register("collector")
            observer.point("collector", "scope_start")
        completed, reserved = 0, 0.0
        try:
            if hasattr(os, "sched_getaffinity"):
                collector_affinity.append(sorted(os.sched_getaffinity(0)))
            with selectors.DefaultSelector() as selector:
                selector.register(wake_read, selectors.EVENT_READ, None)
                for worker in pool.workers:
                    selector.register(worker.channel, selectors.EVENT_READ, worker.slot)
                while not cancelled.is_set():
                    if time.perf_counter() >= deadline:
                        raise TimeoutError("trace execution exceeded its timeout")
                    assignments = []
                    pass_started = (
                        time.perf_counter() if component_diagnostics else None
                    )
                    if observer:
                        observer.point(
                            "collector",
                            "admission_start",
                            len(admission_passes),
                            pass_started,
                        )
                    with admission_lock:
                        if component_diagnostics:
                            if not poll_window_components:
                                collector_state["phase"] = "ADMISSION"
                            if recorder:
                                pass_id = recorder.begin(
                                    pass_started, time.perf_counter()
                                )
                            else:
                                admission_pass = {
                                    "passId": len(admission_passes),
                                    "started": pass_started,
                                    "lockAcquired": time.perf_counter(),
                                    "taskIds": [],
                                }
                        # Reserve each eligible slot and its logical RAM under the same
                        # lock that protects the FIFO. No worker command has been sent yet.
                        for worker in pool.workers:
                            if (
                                not pending
                                or worker.slot in busy
                                or reserved + config.task_ram_mib
                                > config.ram_budget_mib + 1e-9
                            ):
                                continue
                            index = pending.popleft()
                            row = rows[index]
                            row.update(
                                status="RUNNING",
                                workerSlot=worker.slot,
                                workerPid=worker.process.pid,
                                admitted=time.perf_counter(),
                                activeWorkersAtAdmission=len(busy),
                                ramReservationMiB=config.task_ram_mib,
                            )
                            if component_diagnostics:
                                if recorder:
                                    recorder.admitted(row["taskId"], pass_id)
                                else:
                                    row["admissionPassId"] = admission_pass["passId"]
                                    admission_pass["taskIds"].append(row["taskId"])
                            busy[worker.slot] = index
                            reserved += config.task_ram_mib
                            assignments.append((worker, row))
                    if component_diagnostics:
                        if recorder:
                            recorder.finish(pass_id, time.perf_counter())
                        else:
                            admission_pass["finished"] = time.perf_counter()
                            admission_passes.append(admission_pass)
                    phase("DISPATCH")
                    # Send the reserved batch serially outside the shared-state lock.
                    # A worker may decode and start before send() returns. The producer
                    # can continue enqueueing even while a send is in progress.
                    for worker, row in assignments:
                        row["dispatched"] = time.perf_counter()
                        if observer:
                            observer.point(
                                "collector",
                                "dispatch_start",
                                row["taskId"],
                                row["dispatched"],
                            )
                        worker.channel.send(
                            {"taskId": row["taskId"], "submitted": row["dispatched"]}
                        )
                        if component_diagnostics:
                            row["dispatchReturned"] = time.perf_counter()
                            if observer:
                                observer.point(
                                    "collector",
                                    "dispatch_return",
                                    row["taskId"],
                                    row["dispatchReturned"],
                                )
                    if completed == config.tasks:
                        return
                    remaining = deadline - time.perf_counter()
                    if remaining <= 0:
                        raise TimeoutError("trace execution exceeded its timeout")
                    if component_diagnostics:
                        if poll_window_components:
                            poll_started = time.perf_counter()
                        else:
                            with poll_lock:
                                collector_state.update(
                                    phase="POLLING",
                                    pollId=(
                                        recorder.polls
                                        if recorder
                                        else len(poll_windows)
                                    ),
                                )
                                poll_started = time.perf_counter()
                    if observer:
                        observer.point(
                            "collector", "poll_start", len(poll_windows), poll_started
                        )
                    selected = selector.select(remaining)
                    poll_returned = (
                        time.perf_counter() if component_diagnostics else None
                    )
                    if observer:
                        observer.point(
                            "collector", "poll_return", len(poll_windows), poll_returned
                        )
                    if component_diagnostics:
                        if recorder:
                            recorder.poll(poll_started, poll_returned, selected)
                        else:
                            poll_windows.append(
                                {
                                    "pollId": len(poll_windows),
                                    "started": poll_started,
                                    "returned": poll_returned,
                                    "arrivalReadable": any(
                                        key.data is None for key, _ in selected
                                    ),
                                    "resultSlots": [
                                        key.data
                                        for key, _ in selected
                                        if key.data is not None
                                    ],
                                }
                            )
                    phase("RESULT_BATCH")
                    for key, _ in selected:
                        if cancelled.is_set():
                            return
                        if key.data is None:
                            while True:
                                try:
                                    if not wake_read.recv(4096):
                                        raise RuntimeError(
                                            "arrival notification channel closed"
                                        )
                                except BlockingIOError:
                                    break
                            continue
                        slot = key.data
                        worker = pool.workers[slot]
                        phase("RECEIVING")
                        receive_started = (
                            time.perf_counter() if component_diagnostics else None
                        )
                        if observer:
                            observer.point(
                                "collector",
                                "receive_start",
                                rows[busy[slot]]["taskId"],
                                receive_started,
                            )
                        # Only this thread drains worker connections. One result at a
                        # time goes through receipt and verification.
                        message = (
                            worker.channel.recv()
                        )  # Never executed by the producer.
                        received = time.perf_counter()
                        if slot not in busy:
                            raise RuntimeError(f"unsolicited result from worker {slot}")
                        row = rows[busy[slot]]
                        if observer:
                            observer.point(
                                "collector", "receive_end", row["taskId"], received
                            )
                        phase("VERIFYING")
                        if deferred_validation:
                            deferred_messages[busy[slot]] = (message, received)
                            check_envelope(message, row, slot, worker.process.pid)
                            verified = {}
                        else:
                            verified = verify_result(
                                message,
                                row,
                                slot=slot,
                                pid=worker.process.pid,
                                expected=expected,
                                input_sha=input_sha,
                                output_bytes=output_bytes,
                                received=received,
                            )
                        # Free both reservations together. In the verified-release path
                        # this runs only after the result checks pass.
                        with verification_lock:
                            released = time.perf_counter()
                            row.update(
                                verified,
                                status=(
                                    "RECEIVED_UNVERIFIED"
                                    if deferred_validation
                                    else "SUCCESS"
                                ),
                                workerReleased=released,
                                reservationOccupancySeconds=released - row["admitted"],
                                resultValidationSeconds=released - received,
                            )
                            del busy[slot]
                            reserved -= config.task_ram_mib
                            completed += 1
                        if observer:
                            observer.point(
                                "collector", "verified_release", row["taskId"], released
                            )
                        if component_diagnostics:
                            if recorder:
                                recorder.result(
                                    row["taskId"],
                                    message.get("componentTiming"),
                                    poll_returned,
                                    receive_started,
                                )
                            else:
                                row["componentTiming"] = {
                                    **message["componentTiming"],
                                    "pollReturned": poll_returned,
                                    "receiveStarted": receive_started,
                                }
                        if diagnostic_parts == "worker_only":
                            row["partialWorkerTiming"] = message["componentTiming"]
                        phase("RESULT_BATCH")
        except Exception as exc:
            fail(exc)
        finally:
            if hasattr(os, "sched_getaffinity"):
                collector_affinity.append(sorted(os.sched_getaffinity(0)))
            collector_cpu.append(time.thread_time() - cpu_start)
            if observer:
                observer.point("collector", "scope_end")
            done.set()

    # The calling thread runs the producer loop below. The collector is a separate
    # thread in the same process, and the workers are separate processes.
    collector = threading.Thread(target=collect, name="ces-local-collector")
    try:
        collector.start()
    except BaseException:
        wake_read.close()
        wake_write.close()
        raise
    producer_cpu_start = time.thread_time()
    producer_cpu = 0.0
    try:
        for index, row in enumerate(rows):
            before_wait = time.perf_counter()
            if waiter.wait_until(row["plannedArrival"]) is None:
                break
            if time.perf_counter() >= deadline:
                raise TimeoutError("trace execution exceeded its timeout")
            with producer_lock:
                if cancelled.is_set():
                    break
                released = time.perf_counter()
                row.update(
                    status="QUEUED",
                    released=released,
                    releaseLatenessSeconds=released - row["plannedArrival"],
                    activeWorkersAtArrival=len(busy),
                    queueDepthAtArrival=len(pending),
                )
                if component_diagnostics and not poll_window_components:
                    if recorder:
                        recorder.arrival(row["taskId"], collector_state)
                    else:
                        row["collectorAtArrival"] = dict(collector_state)
                pending.append(index)
            if observer:
                observer.point("producer", "producer_release", row["taskId"], released)
            notification = notify()
            if notification is not None:
                row["notificationSendStarted"], row["notificationSendReturned"] = (
                    notification
                )
            if diagnostics:
                events.append(
                    {
                        "taskId": row["taskId"],
                        "beforeDeadlineWait": before_wait,
                        "deadlineAlreadyDue": before_wait >= row["plannedArrival"],
                        "released": released,
                        "notificationSent": time.perf_counter(),
                    }
                )
        producer_cpu = time.thread_time() - producer_cpu_start
        remaining = deadline - time.perf_counter()
        if not done.is_set() and (remaining <= 0 or not done.wait(remaining)):
            raise TimeoutError("trace execution exceeded its timeout")
    except Exception as exc:
        fail(exc)
    finally:
        if producer_cpu == 0:
            producer_cpu = time.thread_time() - producer_cpu_start
        waiter.cancel()
        notify()
        collector.join(timeout=0.2)
        if collector.is_alive():
            # An incomplete IPC frame may block recv. Stop owned children to
            # unblock it; never leave a collector operating on returned rows.
            for worker in pool.workers:
                if worker.process.is_alive():
                    worker.process.terminate()
            collector.join(timeout=2)
        wake_read.close()
        wake_write.close()
        if collector.is_alive():
            raise RuntimeError("collector did not stop after worker termination")
    deferred_receipt = None
    if deferred_validation:
        from tools.deferred_validation import CONTRACT, materialize

        deferred_receipt = dict(
            schema=CONTRACT, started=time.perf_counter(), verifiedTasks=0
        )
        for row, stored in zip(rows, deferred_messages):
            if stored is None:
                continue
            message, received = stored
            if "workerReleased" not in row:
                # Malformed envelopes stop capture; retain their payload after timing.
                row["rejectedResult"] = (
                    {
                        k: (dict(bytesHex=v.hex()) if isinstance(v, bytes) else v)
                        for k, v in message.items()
                    }
                    if isinstance(message, dict)
                    else repr(message)
                )
                continue
            # Preserve actual returned bytes and observation even if verification fails.
            row["deferredResult"] = dict(
                outputHex=message["output"].hex(),
                observation=message.get("observation"),
            )
            try:
                materialized = materialize(message)
                verified = verify_result(
                    materialized,
                    row,
                    slot=row["workerSlot"],
                    pid=row["workerPid"],
                    expected=expected,
                    input_sha=input_sha,
                    output_bytes=output_bytes,
                    received=received,
                )
                row.update(
                    verified,
                    status="SUCCESS",
                    verificationCompleted=time.perf_counter(),
                    releaseBookkeepingSeconds=row["resultValidationSeconds"],
                )
                deferred_receipt["verifiedTasks"] += 1
            except Exception as exc:
                failure = f"{type(exc).__name__}: {exc}"
                row.update(status="FAILED", failureReason=failure)
                if not failures:
                    failures.append(failure)
        deferred_receipt.update(
            finished=time.perf_counter(), status="FAILED" if failures else "SUCCESS"
        )
    failure = failures[0] if failures else None
    if failure:
        for row in rows:
            if row["status"] != "SUCCESS":
                row["statusAtAbort"] = row["status"]
                row["status"] = (
                    "FAILED"
                    if row["status"] in {"RUNNING", "FAILED", "RECEIVED_UNVERIFIED"}
                    else "CANCELLED"
                )
                row["failureReason"] = failure
    if failure is None and any(row["status"] != "SUCCESS" for row in rows):
        raise RuntimeError("collector completed without terminalizing every task")
    result = {
        "schema": "ces-local-concurrent-trace/v2",
        "status": "FAILED" if failure else "SUCCESS",
        "failureReason": failure,
        "config": asdict(config),
        "targetMonotonicStartSeconds": origin,
        "tasks": rows,
        "summary": summarize_tasks(rows, origin),
        "arrivalWait": {"method": waiter.method, "backend": waiter.backend},
        "controllerCpu": {
            "schedulerThreadSeconds": producer_cpu,
            "collectorThreadSeconds": sum(collector_cpu),
            "totalThreadSeconds": producer_cpu + sum(collector_cpu),
        },
        "collectorAffinityStartEnd": collector_affinity,
    }
    if deferred_receipt is not None:
        result["deferredVerification"] = deferred_receipt
    if diagnostics:
        result["schedulerDiagnostics"] = {
            "schema": "ces-separated-arrivals/v1",
            "releases": events,
            "waitPolicy": "interruptible positive deadline waits; no wait/poll for overdue arrivals",
        }
    if recorder:
        admission_passes, poll_windows = recorder.export(rows)
        result["boundedComponentRecorder"] = dict(
            capacity=recorder.capacity,
            passes=recorder.passes,
            polls=recorder.polls,
            overflow=recorder.overflow,
            scope=diagnostic_parts
            or "controller buffers only; worker instrumentation and diagnostic synchronization unchanged",
        )
        if poll_window_components:
            result["boundedComponentRecorder"].update(
                captureMode="poll_window_v2",
                phaseSnapshots=False,
                scope="bounded poll windows; no diagnostic phase publication or producer snapshot; essential bookkeeping locks retained",
            )
    if component_diagnostics:
        result["collectorDiagnostics"] = {
            "schema": "ces-collector-control-audit/v1",
            "admissionPasses": admission_passes,
            "pollWindows": poll_windows,
            "stateMeaning": "phase observed under bookkeeping lock; POLLING brackets a call, not proof of OS sleep",
            "purpose": "development measurements; source/version and instrumentation overhead must be retained",
        }
        result["componentTimingContract"] = {
            "schema": "ces-worker-component-audit/v1",
            "purpose": "development identifiability audit; not independent validation",
            "readiness": "pollReturned is an upper bound on first-byte readiness, not a worker completion timestamp",
            "instrumentation": "extra monotonic reads and message fields; overhead not assumed zero",
        }
        if poll_window_components:
            from tools.poll_window_contract import SCHEMA, WAKE_RULE

            result["collectorDiagnostics"].update(
                schema=SCHEMA,
                wakeEligibility=WAKE_RULE,
                stateMeaning="strict interior poll-call eligibility only; collector phases unavailable; not proof of OS sleep",
            )
    if diagnostic_parts:
        result["diagnosticParts"] = diagnostic_parts
        result["evidenceRole"] = "PARTIAL_DIAGNOSTIC_NOT_FOR_COMPONENT_FITTING"
        if diagnostic_parts == "controller_only":
            result["partialCollectorDiagnostics"] = result.pop("collectorDiagnostics")
            result["partialComponentTimingContract"] = result.pop(
                "componentTimingContract"
            )
            for row in rows:
                if "componentTiming" in row:
                    row["partialControllerTiming"] = row.pop("componentTiming")
    return result
