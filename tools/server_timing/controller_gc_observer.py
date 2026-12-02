"""GC-only parent observation: no per-task clock calls or lock wrappers."""

from __future__ import annotations
from array import array
import gc
import math
import threading
import time
from typing import Any

Json = dict[str, Any]


# Install a scoped parent-process GC callback for diagnostic runs. The
# ordinary V6 acquisition uses normal GC without this extra observer.
class ControllerGcObserver:
    def __init__(self, capacity: int = 4096) -> None:
        if type(capacity) is not int or not 2 <= capacity <= 100000:
            raise ValueError("bounded GC event capacity required")
        self.capacity = capacity
        self.used = 0
        self.overflow = 0
        self.installed = False
        self.wall = array("d", [0.0]) * capacity
        self.cpu = array("d", [0.0]) * capacity
        self.tid = array("q", [0]) * capacity
        self.phase = array("i", [0]) * capacity
        self.generation = array("i", [0]) * capacity
        self.collected = array("q", [0]) * capacity
        self.uncollectable = array("q", [0]) * capacity
        self.native: dict[str, int] = {}
        self.enabled = gc.isenabled()
        self.thresholds = gc.get_threshold()
        self.callback = self._event
        self.start = self.end = None

    def register(self, role: str) -> None:
        if role not in ("producer", "collector"):
            raise ValueError("unknown GC observation role")
        tid = threading.get_native_id()
        if role in self.native and self.native[role] != tid:
            raise ValueError("GC role changed thread")
        self.native[role] = tid

    def _event(self, phase: str, info: Json) -> None:
        i = self.used
        if i >= self.capacity:
            self.overflow += 1
            return
        self.wall[i] = time.perf_counter()
        self.cpu[i] = time.thread_time()
        self.tid[i] = threading.get_native_id()
        self.phase[i] = 0 if phase == "start" else 1
        self.generation[i] = info.get("generation", -1)
        self.collected[i] = info.get("collected", 0)
        self.uncollectable[i] = info.get("uncollectable", 0)
        self.used = i + 1

    def __enter__(self) -> ControllerGcObserver:
        if self.installed or self.callback is None or not self.enabled:
            raise ValueError("fresh observer and normal enabled GC required")
        self.register("producer")
        self.start = time.perf_counter()
        gc.callbacks.append(self.callback)
        self.installed = True
        return self

    def __exit__(self, *exc: object) -> None:
        if self.installed:
            gc.callbacks.remove(self.callback)
            self.installed = False
            self.callback = None
        self.end = time.perf_counter()

    # Export only after the callback is removed and the observation window closes.
    def export(self) -> Json:
        if self.installed or self.start is None or self.end is None:
            raise ValueError("GC capture incomplete")
        n = self.used
        return dict(
            schema="ces-controller-gc-only/v1",
            capacity=self.capacity,
            overflow=self.overflow,
            scopeStart=self.start,
            scopeEnd=self.end,
            nativeThreadIds=self.native,
            enabledBefore=self.enabled,
            enabledAfter=gc.isenabled(),
            thresholdsBefore=list(self.thresholds),
            thresholdsAfter=list(gc.get_threshold()),
            wall=list(self.wall[:n]),
            threadCpu=list(self.cpu[:n]),
            nativeThreadId=list(self.tid[:n]),
            phase=list(self.phase[:n]),
            generation=list(self.generation[:n]),
            collected=list(self.collected[:n]),
            uncollectable=list(self.uncollectable[:n]),
            limits="GC callbacks only; no per-task clocks or lock hooks. Overhead is measured independently. Callback duration brackets GC activity, not arbitrary GIL/OS waiting.",
        )


def audit_gc_observer(trace: Json) -> list[Json]:
    o = trace["controllerGcObservation"]
    if (
        o["schema"] != "ces-controller-gc-only/v1"
        or o["overflow"]
        or not o["enabledBefore"]
        or not o["enabledAfter"]
        or o["thresholdsBefore"] != o["thresholdsAfter"]
        or set(o["nativeThreadIds"]) != {"producer", "collector"}
        or len(set(o["nativeThreadIds"].values())) != 2
    ):
        raise ValueError("GC observation policy/identity/overflow mismatch")
    arrays = [
        o[k]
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
    if len({len(x) for x in arrays}) != 1 or len(arrays[0]) > o["capacity"]:
        raise ValueError("GC event inventory mismatch")
    if (
        not math.isfinite(o["scopeStart"] + o["scopeEnd"])
        or o["scopeEnd"] < o["scopeStart"]
    ):
        raise ValueError("invalid GC capture scope")
    active = None
    events = []
    previous = o["scopeStart"]
    for wall, cpu, tid, phase, gen, collected, uncollectable in zip(*arrays):
        if (
            not math.isfinite(wall + cpu)
            or not previous <= wall <= o["scopeEnd"]
            or cpu < 0
            or gen not in (0, 1, 2)
            or tid not in o["nativeThreadIds"].values()
            or collected < 0
            or uncollectable < 0
        ):
            raise ValueError("invalid GC event")
        previous = wall
        if phase == 0:
            if active is not None:
                raise ValueError("nested GC interval")
            active = (wall, cpu, tid, gen)
        elif phase == 1:
            if active is None or active[2:] != (tid, gen) or cpu < active[1]:
                raise ValueError("unmatched GC stop")
            events.append(
                dict(
                    start=active[0],
                    end=wall,
                    seconds=wall - active[0],
                    cpuSeconds=cpu - active[1],
                    nativeThreadId=tid,
                    role=next(k for k, v in o["nativeThreadIds"].items() if v == tid),
                    generation=gen,
                    collected=collected,
                    uncollectable=uncollectable,
                )
            )
            active = None
        else:
            raise ValueError("invalid GC phase")
    if active is not None:
        raise ValueError("incomplete GC interval")
    if trace.get("tasks"):
        if o["scopeStart"] > min(r["released"] for r in trace["tasks"]) or o[
            "scopeEnd"
        ] < max(r["workerReleased"] for r in trace["tasks"]):
            raise ValueError("GC scope omits task window")
    return events
