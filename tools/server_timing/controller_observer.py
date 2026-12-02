"""Opt-in bounded controller clocks, shared-lock brackets and parent GC events.

Buffers are allocated before the arrival origin. No GC policy is changed. The
ordinary/component-only paths do not construct this observer or install hooks.
"""

from __future__ import annotations
from array import array
import gc
import math
import threading
import time
from typing import Any

Json = dict[str, Any]
LABELS = (
    "scope_start",
    "scope_end",
    "admission_start",
    "dispatch_start",
    "dispatch_return",
    "poll_start",
    "poll_return",
    "receive_start",
    "receive_end",
    "verified_release",
    "producer_release",
    "lock_wait",
    "lock_acquired",
    "lock_releasing",
    "lock_released",
)
LOCKS = ("admission", "phase", "verification", "producer", "failure", "poll_state")


# Keep the event boundary and the later sampling clock separate so observer
# work is not mistaken for time spent in the measured operation.
class ClockBuffer:
    def __init__(self, capacity: int) -> None:
        if type(capacity) is not int or not 1 <= capacity <= 1_000_000:
            raise ValueError("bounded positive event capacity required")
        self.capacity = capacity
        self.used = 0
        self.overflow = 0
        self.label = array("i", [0]) * capacity
        self.ident = array("q", [0]) * capacity
        self.anchor = array("d", [0.0]) * capacity
        self.cpu = array("d", [0.0]) * capacity
        self.sampled = array("d", [0.0]) * capacity

    def put(self, label: int, ident: int, anchor: float | None = None) -> None:
        i = self.used
        if i >= self.capacity:
            self.overflow += 1
            return
        a = time.perf_counter() if anchor is None else anchor
        c = time.thread_time()
        end = time.perf_counter()
        self.label[i] = label
        self.ident[i] = ident
        self.anchor[i] = a
        self.cpu[i] = c
        self.sampled[i] = end
        self.used = i + 1

    def export(self) -> Json:
        return dict(
            capacity=self.capacity,
            overflow=self.overflow,
            label=list(self.label[: self.used]),
            identity=list(self.ident[: self.used]),
            anchorWall=list(self.anchor[: self.used]),
            threadCpu=list(self.cpu[: self.used]),
            sampledWall=list(self.sampled[: self.used]),
        )


# Wrap the same bookkeeping lock to record acquisition and release brackets.
# The wrapper does not extend the protected operation to include worker IPC.
class ObservedLock:
    def __init__(
        self, observer: ControllerObserver, lock: Any, role: str, name: str
    ) -> None:
        self.observer = observer
        self.lock = lock
        self.role = role
        self.ident = LOCKS.index(name)

    def __enter__(self) -> ObservedLock:
        self.observer.point(self.role, "lock_wait", self.ident)
        self.lock.acquire()
        self.observer.point(self.role, "lock_acquired", self.ident)
        return self

    def __exit__(self, *exc: object) -> None:
        try:
            self.observer.point(self.role, "lock_releasing", self.ident)
        finally:
            self.lock.release()
        self.observer.point(self.role, "lock_released", self.ident)


# Use separate producer and collector buffers. Record their native IDs so
# offline analysis can attribute process-wide GC callbacks to the right thread.
class ControllerObserver:
    def __init__(
        self, tasks: int, *, capacity: int | None = None, gc_capacity: int = 4096
    ) -> None:
        if type(tasks) is not int or tasks < 1:
            raise ValueError("positive task count required")
        size = capacity if capacity is not None else tasks * 64 + 4096
        self.buffers = {r: ClockBuffer(size) for r in ("producer", "collector")}
        self.native: dict[str, int] = {}
        self.gc_capacity = gc_capacity
        if type(gc_capacity) is not int or not 1 <= gc_capacity <= 100000:
            raise ValueError("bounded GC capacity required")
        self.gc_used = 0
        self.gc_overflow = 0
        self.installed = False
        self.gc_wall = array("d", [0.0]) * gc_capacity
        self.gc_cpu = array("d", [0.0]) * gc_capacity
        self.gc_thread = array("q", [0]) * gc_capacity
        self.gc_phase = array("i", [0]) * gc_capacity
        self.gc_generation = array("i", [0]) * gc_capacity
        self.gc_collected = array("q", [0]) * gc_capacity
        self.gc_uncollectable = array("q", [0]) * gc_capacity
        self.enabled = gc.isenabled()
        self.thresholds = gc.get_threshold()
        self.callback = self._gc_event  # Keep one stable callback identity for cleanup.

    def register(self, role: str) -> None:
        if role not in self.buffers:
            raise ValueError("unknown controller role")
        native = threading.get_native_id()
        if role in self.native and self.native[role] != native:
            raise ValueError("controller role changed thread")
        self.native[role] = native

    def point(
        self, role: str, label: str, ident: int = 0, anchor: float | None = None
    ) -> None:
        self.buffers[role].put(LABELS.index(label), ident, anchor)

    def wrap(self, lock: Any, role: str, name: str) -> ObservedLock:
        return ObservedLock(self, lock, role, name)

    def _gc_event(self, phase: str, info: Json) -> None:
        i = self.gc_used
        if i >= self.gc_capacity:
            self.gc_overflow += 1
            return
        self.gc_wall[i] = time.perf_counter()
        self.gc_cpu[i] = time.thread_time()
        self.gc_thread[i] = threading.get_native_id()
        self.gc_phase[i] = 0 if phase == "start" else 1
        self.gc_generation[i] = info.get("generation", -1)
        self.gc_collected[i] = info.get("collected", 0)
        self.gc_uncollectable[i] = info.get("uncollectable", 0)
        self.gc_used = i + 1

    def __enter__(self) -> ControllerObserver:
        if self.installed or not self.enabled or self.callback is None:
            raise ValueError("normal enabled GC and an uninstalled observer required")
        self.register("producer")
        gc.callbacks.append(self.callback)
        self.installed = True
        self.point("producer", "scope_start")
        return self

    def __exit__(self, *exc: object) -> None:
        # Remove even if a measured operation or audit raises.
        if self.installed:
            gc.callbacks.remove(self.callback)
            self.installed = False
            self.callback = None  # Break the observer/bound-method cycle after capture.
        self.point("producer", "scope_end")

    def export(self) -> Json:
        if self.installed:
            raise ValueError("export only after hooks removed and collector joined")
        if gc.isenabled() != self.enabled or gc.get_threshold() != self.thresholds:
            raise ValueError("GC policy changed during observation")
        n = self.gc_used
        return dict(
            schema="ces-controller-observation/v1",
            labels=list(LABELS),
            lockNames=list(LOCKS),
            nativeThreadIds=self.native,
            clocks={r: b.export() for r, b in self.buffers.items()},
            gc=dict(
                capacity=self.gc_capacity,
                overflow=self.gc_overflow,
                wall=list(self.gc_wall[:n]),
                threadCpu=list(self.gc_cpu[:n]),
                nativeThreadId=list(self.gc_thread[:n]),
                phase=list(self.gc_phase[:n]),
                generation=list(self.gc_generation[:n]),
                collected=list(self.gc_collected[:n]),
                uncollectable=list(self.gc_uncollectable[:n]),
            ),
            gcPolicy=dict(enabled=self.enabled, thresholds=list(self.thresholds)),
            limits="Diagnostic perturbation is measured separately. CPU samples occur between anchorWall and sampledWall; "
            "a pause inside that bracket cannot be localized to a single original boundary. Lock wait includes observation overhead. "
            "GC is process-global; thread CPU is the callback thread clock. GIL waiting is not directly measured.",
        )


def audit_observer(trace: Json) -> Json:
    obs = trace["controllerObservation"]
    if (
        obs["schema"] != "ces-controller-observation/v1"
        or obs["labels"] != list(LABELS)
        or obs["lockNames"] != list(LOCKS)
    ):
        raise ValueError("unknown observer schema")
    native = obs["nativeThreadIds"]
    if set(native) != {"producer", "collector"} or len(set(native.values())) != 2:
        raise ValueError("distinct producer and collector threads required")
    points: dict[tuple[str, str, int], list[Json]] = {}
    max_bracket = 0.0
    lock_intervals = []
    held = []
    if set(obs["clocks"]) != {"producer", "collector"}:
        raise ValueError("controller clock roles incomplete")
    for role, b in obs["clocks"].items():
        arrays = [
            b[k]
            for k in ("label", "identity", "anchorWall", "threadCpu", "sampledWall")
        ]
        if (
            b["overflow"]
            or len({len(a) for a in arrays}) != 1
            or len(arrays[0]) > b["capacity"]
        ):
            raise ValueError("controller buffer overflow or inventory mismatch")
        previous_wall = previous_cpu = -math.inf
        pending_lock = None
        for code, ident, anchor, cpu, wall in zip(*arrays):
            if (
                not 0 <= code < len(LABELS)
                or any(not math.isfinite(v) for v in (anchor, cpu, wall))
                or anchor > wall
                or wall < previous_wall
                or cpu < previous_cpu
            ):
                raise ValueError("invalid controller clock bracket")
            previous_wall = wall
            previous_cpu = cpu
            max_bracket = max(max_bracket, wall - anchor)
            name = LABELS[code]
            points.setdefault((role, name, ident), []).append(
                dict(anchor=anchor, cpu=cpu, sampled=wall)
            )
            if name == "lock_wait":
                if pending_lock is not None or not 0 <= ident < len(LOCKS):
                    raise ValueError("invalid nested lock observation")
                pending_lock = dict(
                    role=role,
                    lock=LOCKS[ident],
                    ident=ident,
                    wait=anchor,
                    waitCpu=cpu,
                    state="wait",
                )
            elif name in ("lock_acquired", "lock_releasing", "lock_released"):
                expected = {
                    "lock_acquired": "wait",
                    "lock_releasing": "acquired",
                    "lock_released": "releasing",
                }[name]
                if (
                    pending_lock is None
                    or pending_lock["ident"] != ident
                    or pending_lock["state"] != expected
                ):
                    raise ValueError("lock observation order mismatch")
                pending_lock[name] = anchor
                pending_lock["state"] = name.removeprefix("lock_")
                if name == "lock_acquired":
                    pending_lock["acquiredCpu"] = cpu
                if name == "lock_released":
                    if (
                        not pending_lock["wait"]
                        <= pending_lock["lock_acquired"]
                        <= pending_lock["lock_releasing"]
                        <= anchor
                    ):
                        raise ValueError("invalid lock clock order")
                    lock_intervals.append(pending_lock)
                    held.append(
                        (pending_lock["lock_acquired"], pending_lock["lock_releasing"])
                    )
                    pending_lock = None
        if pending_lock is not None:
            raise ValueError("incomplete lock observation")
    held.sort()
    if any(a[1] > b[0] for a, b in zip(held, held[1:])):
        raise ValueError("shared lock ownership overlaps")
    for role in ("producer", "collector"):
        if (
            len(points.get((role, "scope_start", 0), [])) != 1
            or len(points.get((role, "scope_end", 0), [])) != 1
        ):
            raise ValueError("controller scope incomplete")
    # Exact authoritative task/poll anchors must each have one matching clock observation.
    expected = []
    for row in trace["tasks"]:
        ident = row["taskId"]
        expected.extend(
            ("collector", label, ident, value)
            for label, value in (
                ("dispatch_start", row["dispatched"]),
                ("dispatch_return", row["dispatchReturned"]),
                ("receive_start", row["componentTiming"]["receiveStarted"]),
                ("receive_end", row["resultReceived"]),
                ("verified_release", row["workerReleased"]),
            )
        )
        expected.append(("producer", "producer_release", ident, row["released"]))
    for poll in trace["collectorDiagnostics"]["pollWindows"]:
        expected.extend(
            ("collector", label, poll["pollId"], poll[key])
            for label, key in (("poll_start", "started"), ("poll_return", "returned"))
        )
    for entry in trace["collectorDiagnostics"].get("admissionPasses", []):
        expected.append(
            ("collector", "admission_start", entry["passId"], entry["started"])
        )
    for role, label, ident, anchor in expected:
        rows = points.get((role, label, ident), [])
        if len(rows) != 1 or rows[0]["anchor"] != anchor:
            raise ValueError("controller clock not bound to authoritative timestamp")
    g = obs["gc"]
    arrays = [
        g[k]
        for k in (
            "wall",
            "threadCpu",
            "nativeThreadId",
            "phase",
            "generation",
            "collected",
            "uncollectable",
        )
    ]
    if (
        g["overflow"]
        or len({len(a) for a in arrays}) != 1
        or len(arrays[0]) > g["capacity"]
    ):
        raise ValueError("GC buffer overflow or inventory mismatch")
    active = None
    episodes = []
    for wall, cpu, tid, phase, generation, collected, uncollectable in zip(*arrays):
        if (
            not math.isfinite(wall + cpu)
            or generation not in (0, 1, 2)
            or tid not in native.values()
        ):
            raise ValueError("invalid GC event identity/clock")
        if phase == 0:
            if active is not None:
                raise ValueError("nested/incomplete GC interval")
            active = (wall, cpu, tid, generation)
        elif phase == 1:
            if (
                active is None
                or (tid, generation) != active[2:]
                or wall < active[0]
                or cpu < active[1]
            ):
                raise ValueError("unmatched GC stop")
            episodes.append(
                dict(
                    start=active[0],
                    end=wall,
                    cpuSeconds=cpu - active[1],
                    nativeThreadId=tid,
                    generation=generation,
                    collected=collected,
                    uncollectable=uncollectable,
                )
            )
            active = None
        else:
            raise ValueError("invalid GC phase")
    if active is not None:
        raise ValueError("incomplete GC at observation end")
    return dict(
        clockEvents=sum(len(b["label"]) for b in obs["clocks"].values()),
        maximumCpuBracketSeconds=max_bracket,
        gcEpisodes=episodes,
        lockIntervals=lock_intervals,
    )
