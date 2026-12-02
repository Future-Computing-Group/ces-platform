"""Bounded controller component capture; rich records are built after collection."""

from __future__ import annotations
from array import array
from typing import Any


# Preallocate fixed-size buffers before timing. The collector writes primitive
# values during capture; export assembles per-task and per-poll records afterward.
class BoundedComponentRecorder:
    def __init__(
        self,
        tasks: int,
        workers: int,
        *,
        event_capacity: int | None = None,
        worker_components: bool = True,
        phase_snapshots: bool = True,
    ) -> None:
        if tasks <= 0 or workers <= 0:
            raise ValueError("positive dimensions required")
        self.worker_components = worker_components
        self.phase_snapshots = phase_snapshots
        self.tasks = tasks
        self.workers = workers
        self.capacity = event_capacity if event_capacity is not None else 8 * tasks + 32
        if self.capacity <= 0:
            raise ValueError("positive event capacity required")
        self.passes = 0
        self.polls = 0
        self.overflow = False
        self.started = array("d", [0.0]) * self.capacity
        self.locked = array("d", [0.0]) * self.capacity
        self.finished = array("d", [0.0]) * self.capacity
        self.poll_start = array("d", [0.0]) * self.capacity
        self.poll_end = array("d", [0.0]) * self.capacity
        self.arrival_readable = array("b", [0]) * self.capacity
        self.slot_count = array("i", [0]) * self.capacity
        self.slots = array("i", [0]) * (self.capacity * workers)
        self.task_pass = array("i", [-1]) * tasks
        self.arrival_phase: list[str | None] = [None] * tasks if phase_snapshots else []
        self.arrival_poll: list[int | None] = [None] * tasks if phase_snapshots else []
        self.command = array("d", [0.0]) * tasks
        self.send = array("d", [0.0]) * tasks
        self.poll_return = array("d", [0.0]) * tasks
        self.receive = array("d", [0.0]) * tasks
        self.received = array("b", [0]) * tasks

    def limit(self, index: int) -> None:
        if index >= self.capacity:
            self.overflow = True
            raise RuntimeError("bounded component recorder overflow")

    def begin(self, started: float, locked: float) -> int:
        i = self.passes
        self.limit(i)
        self.started[i] = started
        self.locked[i] = locked
        self.passes += 1
        return i

    def admitted(self, task: int, ident: int) -> None:
        self.task_pass[task - 1] = ident

    def finish(self, ident: int, when: float) -> None:
        self.finished[ident] = when

    # Save the selector snapshot as returned. A readable worker is eligible for
    # receipt in this poll; the recorded receive start can occur later.
    def poll(self, started: float, returned: float, selected: list[Any]) -> None:
        i = self.polls
        self.limit(i)
        self.poll_start[i] = started
        self.poll_end[i] = returned
        n = 0
        for key, _ in selected:
            if key.data is None:
                self.arrival_readable[i] = 1
            else:
                if n >= self.workers:
                    self.overflow = True
                    raise RuntimeError("poll slot buffer overflow")
                self.slots[i * self.workers + n] = key.data
                n += 1
        self.slot_count[i] = n
        self.polls += 1

    def arrival(self, task: int, state: dict[str, Any]) -> None:
        if not self.phase_snapshots:
            raise ValueError("phase snapshots disabled by poll-window contract")
        self.arrival_phase[task - 1] = state["phase"]
        self.arrival_poll[task - 1] = state["pollId"]

    def result(
        self, task: int, worker: dict[str, float] | None, poll: float, receive: float
    ) -> None:
        i = task - 1
        if self.worker_components:
            if worker is None:
                raise ValueError("worker component evidence missing")
            self.command[i] = worker["commandReceived"]
            self.send[i] = worker["resultSendStarted"]
        elif worker is not None:
            raise ValueError("unexpected worker component evidence")
        self.poll_return[i] = poll
        self.receive[i] = receive
        self.received[i] = 1

    def export(
        self, rows: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        passes = [
            dict(
                passId=i,
                started=self.started[i],
                lockAcquired=self.locked[i],
                finished=self.finished[i],
                taskIds=[],
            )
            for i in range(self.passes)
        ]
        for row in rows:
            i = row["taskId"] - 1
            if self.task_pass[i] >= 0:
                row["admissionPassId"] = self.task_pass[i]
                passes[self.task_pass[i]]["taskIds"].append(row["taskId"])
            if self.phase_snapshots and self.arrival_phase[i] is not None:
                row["collectorAtArrival"] = dict(
                    phase=self.arrival_phase[i], pollId=self.arrival_poll[i]
                )
            if self.received[i]:
                row["componentTiming"] = dict(
                    pollReturned=self.poll_return[i], receiveStarted=self.receive[i]
                )
                if self.worker_components:
                    row["componentTiming"].update(
                        commandReceived=self.command[i], resultSendStarted=self.send[i]
                    )
        polls = [
            dict(
                pollId=i,
                started=self.poll_start[i],
                returned=self.poll_end[i],
                arrivalReadable=bool(self.arrival_readable[i]),
                resultSlots=list(
                    self.slots[i * self.workers : i * self.workers + self.slot_count[i]]
                ),
            )
            for i in range(self.polls)
        ]
        return passes, polls
