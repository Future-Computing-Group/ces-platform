"""One FIFO collector and explicit worker pipes for actual HTTP payloads.

The admission/send/select/receive/verify loop follows separated_local_executor.
HTTP handlers only enqueue and await results; they never read worker pipes.
"""

from __future__ import annotations
from collections import deque
from concurrent.futures import Future
from dataclasses import dataclass, asdict
import hashlib
import json
import math
import os
import re
import selectors
import socket
import threading
import time
from typing import Any
from tools.application_payloads import fixture, execute, MAX_BYTES
from tools.local_concurrent_executor import LocalRunConfig, LocalWorkerPool
from tools.server_timing.separated_local_executor import verify_result
from tools.poll_window_contract import SCHEMA as POLL_SCHEMA, WAKE_RULE

SCHEMA = "canonical-serial-collector/full-payload/v1"
MAX_REQUESTS = 4096
MAX_CONTROL_EVENTS = 16384


@dataclass
class Request:
    sequence: int
    external_id: int
    body: bytes
    input_sha: str
    expected_sha: str
    output_bytes: int
    arrival: float
    future: Future
    row: dict[str, Any]


@dataclass(frozen=True)
class Result:
    output: bytes
    observation: dict[str, Any]
    collector: dict[str, Any]


class CanonicalCollector:
    def __init__(
        self,
        workload: str,
        scale: int,
        workers: int,
        *,
        worker_cpus: tuple[int, ...] | None = None,
        control_cpus: tuple[int, ...] | None = None,
        ram_mib: float | None = None,
        task_ram_mib: float = 128.0,
        max_outstanding: int = 8,
    ) -> None:
        # By default every worker slot gets a RAM credit; a smaller budget or
        # outstanding cap would silently run fewer workers than the label says.
        if ram_mib is None:
            ram_mib = workers * task_ram_mib
        if (
            type(max_outstanding) is not int
            or not workers <= max_outstanding <= MAX_REQUESTS
        ):
            raise ValueError("max_outstanding must cover every worker")
        if ram_mib < workers * task_ram_mib:
            raise ValueError("RAM budget must cover every worker")
        self.workload, self.scale, self.worker_count = workload, scale, workers
        self.control_cpus = control_cpus
        self.ram_mib, self.task_ram_mib = ram_mib, task_ram_mib
        self.max_outstanding = max_outstanding
        self.rejected = 0
        self.lock = threading.Lock()
        self.pending: deque[Request] = deque()
        self.active: dict[int, Request] = {}
        self.history: list[dict[str, Any]] = []
        self.passes: list[dict[str, Any]] = []
        self.polls: list[dict[str, Any]] = []
        self.cancelled = False
        self.failure: BaseException | None = None
        self.sequence = 0
        self.overflow = False
        config = LocalRunConfig(
            workers=workers,
            tasks=24,
            workload=workload,
            size=scale,
            task_ram_mib=task_ram_mib,
            ram_budget_mib=ram_mib,
        )
        config.validate()
        body = fixture(workload, scale)
        self.reader, self.writer = socket.socketpair()
        self.reader.setblocking(False)
        self.writer.setblocking(False)
        self.config = config
        self.pool: LocalWorkerPool | None = None
        self.thread: threading.Thread | None = None
        try:
            if control_cpus is not None:
                allowed = set(os.sched_getaffinity(0))
                if (
                    not worker_cpus
                    or set(worker_cpus) & set(control_cpus)
                    or set(worker_cpus) | set(control_cpus) != allowed
                ):
                    raise ValueError(
                        "Worker/control masks must partition the allocation"
                    )
                os.sched_setaffinity(0, set(control_cpus))
            self.pool = LocalWorkerPool(
                config,
                body,
                hashlib.sha256(execute(workload, body)).hexdigest(),
                worker_cpus,
                component_diagnostics=True,
                full_payload=True,
            )
            self.thread = threading.Thread(
                target=self._collect, name="ces-canonical-collector"
            )
            self.thread.start()
        except BaseException:
            if self.pool is not None:
                self.pool.close()
            self.reader.close()
            self.writer.close()
            if control_cpus is not None:
                os.sched_setaffinity(0, allowed)
            raise

    def _notify(self) -> None:
        try:
            self.writer.send(b"a")
        except BlockingIOError:
            pass

    def submit(
        self,
        *,
        task_id: int,
        body: bytes,
        input_sha: str,
        expected_sha: str,
        output_bytes: int,
        arrival: float,
    ) -> Future:
        if (
            not isinstance(body, bytes)
            or not 0 < len(body) <= MAX_BYTES
            or type(arrival) not in (int, float)
            or not math.isfinite(arrival)
            or arrival > time.perf_counter()
            or type(task_id) is not int
            or task_id < 0
            or not isinstance(input_sha, str)
            or not re.fullmatch("[0-9a-f]{64}", input_sha)
            or not isinstance(expected_sha, str)
            or not re.fullmatch("[0-9a-f]{64}", expected_sha)
            or type(output_bytes) is not int
            or not 1 <= output_bytes <= MAX_BYTES
        ):
            raise ValueError("Invalid collector request")
        future: Future = Future()
        with self.lock:
            if self.cancelled or self.failure is not None:
                raise RuntimeError("Collector is not accepting work")
            if self.sequence >= MAX_REQUESTS:
                self.overflow = True
                raise RuntimeError("Canonical collector request recorder is full")
            if len(self.pending) + len(self.active) >= self.max_outstanding:
                # Refused before it is recorded; the trace stays complete.
                self.rejected += 1
                raise RuntimeError(
                    "Canonical collector bounded request capacity exceeded"
                )
            self.sequence += 1
            row = dict(
                taskId=self.sequence,
                externalTaskId=task_id,
                status="WAITING",
                released=arrival,
                enqueued=time.perf_counter(),
                activeWorkersAtArrival=len(self.active),
                queueDepthAtArrival=len(self.pending),
                queuedAtArrival=bool(self.active or self.pending),
                ramReservationMiB=self.task_ram_mib,
                payloadIdentity=dict(
                    inputSha256=input_sha,
                    expectedChecksum=expected_sha,
                    requestBytes=len(body),
                    outputBytes=output_bytes,
                ),
            )
            request = Request(
                self.sequence,
                task_id,
                body,
                input_sha,
                expected_sha,
                output_bytes,
                arrival,
                future,
                row,
            )
            self.pending.append(request)
            self.history.append(row)
            row["notificationSendStarted"] = time.perf_counter()
            self._notify()
            row["notificationSendReturned"] = time.perf_counter()
        return future

    def _collect(self) -> None:
        reserved = 0.0
        batch_id = 0
        try:
            if self.control_cpus is not None and set(os.sched_getaffinity(0)) != set(
                self.control_cpus
            ):
                raise RuntimeError("Collector CPU affinity differs from controls")
            assert self.pool is not None
            with selectors.DefaultSelector() as selector:
                selector.register(self.reader, selectors.EVENT_READ, None)
                for worker in self.pool.workers:
                    selector.register(worker.channel, selectors.EVENT_READ, worker.slot)
                while True:
                    started = time.perf_counter()
                    assignments = []
                    with self.lock:
                        if self.cancelled:
                            return
                        if len(self.passes) >= MAX_CONTROL_EVENTS:
                            self.overflow = True
                            raise RuntimeError("Canonical admission recorder overflow")
                        acquired = time.perf_counter()
                        pass_record = dict(
                            passId=len(self.passes),
                            started=started,
                            lockAcquired=acquired,
                            taskIds=[],
                        )
                        for worker in self.pool.workers:
                            if (
                                not self.pending
                                or worker.slot in self.active
                                or reserved + self.task_ram_mib > self.ram_mib
                            ):
                                continue
                            request = self.pending.popleft()
                            row = request.row
                            row.update(
                                workerSlot=worker.slot,
                                workerPid=worker.process.pid,
                                admitted=time.perf_counter(),
                                admissionPassId=pass_record["passId"],
                                status="RUNNING",
                            )
                            pass_record["taskIds"].append(request.sequence)
                            self.active[worker.slot] = request
                            reserved += self.task_ram_mib
                            assignments.append((worker, request))
                        pass_record["finished"] = time.perf_counter()
                        self.passes.append(pass_record)
                    # Only this collector sends commands, in reservation order.
                    for worker, request in assignments:
                        request.row["dispatched"] = time.perf_counter()
                        worker.channel.send(
                            dict(
                                taskId=request.sequence,
                                submitted=request.row["dispatched"],
                                workload=self.workload,
                                body=request.body,
                            )
                        )
                        request.row["dispatchReturned"] = time.perf_counter()
                    poll_started = time.perf_counter()
                    selected = selector.select()
                    poll_returned = time.perf_counter()
                    poll = dict(
                        pollId=len(self.polls),
                        started=poll_started,
                        returned=poll_returned,
                        arrivalReadable=any(key.data is None for key, _ in selected),
                        resultSlots=[
                            key.data for key, _ in selected if key.data is not None
                        ],
                    )
                    with self.lock:
                        if len(self.polls) >= MAX_CONTROL_EVENTS:
                            self.overflow = True
                            raise RuntimeError("Canonical poll recorder overflow")
                        self.polls.append(poll)
                    batch_id += 1
                    position = 0
                    # Drain one immutable selector snapshot serially, as in V6.
                    for key, _ in selected:
                        if key.data is None:
                            while True:
                                try:
                                    if not self.reader.recv(4096):
                                        raise RuntimeError(
                                            "Collector wake channel closed"
                                        )
                                except BlockingIOError:
                                    break
                            continue
                        slot = key.data
                        with self.lock:
                            if self.cancelled:
                                return
                            request = self.active[slot]
                        row = request.row
                        row["receiveStarted"] = time.perf_counter()
                        message = self.pool.workers[slot].channel.recv()
                        received = time.perf_counter()
                        verified = verify_result(
                            message,
                            row,
                            slot=slot,
                            pid=self.pool.workers[slot].process.pid,
                            expected=request.expected_sha,
                            input_sha=request.input_sha,
                            output_bytes=request.output_bytes,
                            received=received,
                        )
                        output = message.get("output")
                        if (
                            not isinstance(output, bytes)
                            or len(output) != request.output_bytes
                            or hashlib.sha256(output).hexdigest()
                            != request.expected_sha
                        ):
                            raise RuntimeError(
                                "Actual worker output bytes failed collector verification"
                            )
                        with self.lock:
                            released = time.perf_counter()
                            row.update(
                                verified,
                                status="SUCCESS",
                                workerReleased=released,
                                reservationOccupancySeconds=released - row["admitted"],
                                resultValidationSeconds=released - received,
                                componentTiming={
                                    **message["componentTiming"],
                                    "pollReturned": poll_returned,
                                    "receiveStarted": row["receiveStarted"],
                                },
                                resultBatchId=batch_id,
                                resultBatchPosition=position,
                                resultBatchSize=len(poll["resultSlots"]),
                                pollId=poll["pollId"],
                            )
                            del self.active[slot]
                            reserved -= self.task_ram_mib
                            position += 1
                        observation = dict(message["observation"])
                        observation.update(
                            collectorRequestId=request.sequence,
                            logicalWorkerSlot=slot,
                            queueSeconds=observation["workerStartedMonotonicSeconds"]
                            - request.arrival,
                            modeledServiceSeconds=observation["serviceElapsedSeconds"],
                            admissionGrantedMonotonicSeconds=row["admitted"],
                            parentResultReceivedSeconds=received,
                            workerSlotReleasedSeconds=released,
                            applicationWorkerLifecycle=SCHEMA,
                            workingRamReservationBytes=round(
                                self.task_ram_mib * 1048576
                            ),
                            swapReservationBytes=0,
                            activeWorkersAtArrival=row["activeWorkersAtArrival"],
                            queueDepthAtArrival=row["queueDepthAtArrival"],
                            queuedAtArrival=row["queuedAtArrival"],
                        )
                        request.future.set_result(
                            Result(output, observation, dict(row))
                        )
        except BaseException as exc:
            with self.lock:
                self.failure = exc
                requests = list(self.pending) + list(self.active.values())
                self.pending.clear()
            for request in requests:
                request.row.update(
                    status="FAILED", error=f"{type(exc).__name__}: {exc}"
                )
                if not request.future.done():
                    request.future.set_exception(exc)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return json.loads(
                json.dumps(
                    dict(
                        schema=SCHEMA,
                        tasks=self.history,
                        config=dict(asdict(self.config), tasks=len(self.history)),
                        status=(
                            "SUCCESS"
                            if self.history
                            and all(r["status"] == "SUCCESS" for r in self.history)
                            and not self.overflow
                            else "INCOMPLETE"
                        ),
                        targetMonotonicStartSeconds=min(
                            (r["released"] for r in self.history), default=None
                        ),
                        workers=(
                            [
                                dict(slot=w.slot, pid=w.process.pid)
                                for w in self.pool.workers
                            ]
                            if self.pool
                            else []
                        ),
                        contract=dict(
                            measurementContract=SCHEMA,
                            scheduler="separated",
                            arrivalClock="HTTP_BODY_COMPLETION",
                            fullInputOutputBytes=True,
                        ),
                        boundedComponentRecorder=dict(
                            captureMode="poll_window_v2",
                            phaseSnapshots=False,
                            overflow=self.overflow,
                            rejectedRequests=self.rejected,
                            maximumOutstandingRequests=self.max_outstanding,
                            passes=len(self.passes),
                            polls=len(self.polls),
                            maximumRequests=MAX_REQUESTS,
                            maximumControlEvents=MAX_CONTROL_EVENTS,
                        ),
                        collectorDiagnostics=dict(
                            schema=POLL_SCHEMA,
                            wakeEligibility=WAKE_RULE,
                            admissionPasses=self.passes,
                            pollWindows=self.polls,
                        ),
                        pending=len(self.pending),
                        active=len(self.active),
                        failure=None if self.failure is None else str(self.failure),
                    )
                )
            )

    def close(self) -> None:
        with self.lock:
            if self.cancelled:
                return
            self.cancelled = True
            requests = list(self.pending) + list(self.active.values())
        self._notify()
        if self.thread is not None:
            self.thread.join(timeout=2)
        if self.pool is not None:
            self.pool.close()
        if self.thread is not None:
            self.thread.join(timeout=2)
        for request in requests:
            if not request.future.done():
                request.future.set_exception(RuntimeError("Collector closed"))
        self.reader.close()
        self.writer.close()
