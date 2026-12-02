"""Concurrency contracts and failure cleanup for separated arrivals/collection."""

from __future__ import annotations

import hashlib
import multiprocessing as mp
import os
import threading
import time

import pytest

from tools.server_timing import separated_local_executor as separated
from tools.application_payloads import execute, fixture
from tools.local_concurrent_executor import (
    LocalRunConfig,
    LocalWorkerPool,
    run_local_trace,
)


def test_overdue_deadline_never_calls_wait(monkeypatch) -> None:
    event = threading.Event()
    monkeypatch.setattr(separated.time, "perf_counter", lambda: 2.0)
    monkeypatch.setattr(
        event, "wait", lambda _: pytest.fail("overdue arrivals must not wait/poll")
    )
    assert separated.wait_until_deadline(1.0, event) == 2.0


def test_early_wakeup_rechecks_deadline_with_positive_waits_only(monkeypatch) -> None:
    event = threading.Event()
    clocks = iter([1.0, 1.5, 2.0])
    waits = []
    monkeypatch.setattr(separated.time, "perf_counter", lambda: next(clocks))
    monkeypatch.setattr(event, "wait", lambda seconds: waits.append(seconds) or False)
    assert separated.wait_until_deadline(2.0, event) == 2.0
    assert waits == [1.0, 0.5]


def test_cancelled_or_invalid_deadline() -> None:
    event = threading.Event()
    event.set()
    assert separated.wait_until_deadline(time.perf_counter() + 60, event) is None
    with pytest.raises(ValueError):
        separated.wait_until_deadline(float("nan"), event)


@pytest.mark.parametrize("method", ["event", "selector"])
@pytest.mark.parametrize("budget,peak", [(128.0, 2), (64.0, 1)])
def test_separated_fifo_memory_identity_and_slot_reuse(
    budget: float, peak: int, method: str
) -> None:
    if (os.cpu_count() or 1) < 2:
        pytest.skip("two CPUs required")
    trace = run_local_trace(
        LocalRunConfig(
            workers=2,
            tasks=6,
            size=1_048_576,
            arrival_interval_seconds=0,
            ram_budget_mib=budget,
        ),
        scheduler="separated",
        diagnostics=True,
        arrival_wait=method,
    )
    assert trace["status"] == "SUCCESS", trace["failureReason"]
    assert trace["schema"] == "ces-local-concurrent-trace/v2"
    assert trace["arrivalWait"]["method"] == method
    assert trace["summary"]["maxOverlappingExecutionIntervals"] == peak
    rows = trace["tasks"]
    assert [
        row["taskId"] for row in sorted(rows, key=lambda row: row["admitted"])
    ] == list(range(1, 7))
    for row in rows:
        assert (
            row["plannedArrival"]
            <= row["released"]
            <= row["admitted"]
            <= row["dispatched"]
        )
        assert (
            row["dispatched"]
            <= row["executionStarted"]
            <= row["executionFinished"]
            <= row["resultReceived"]
            <= row["workerReleased"]
        )
        assert row["queueSeconds"] + row["executionSeconds"] == pytest.approx(
            row["serverSojournSeconds"]
        )
        assert row["reservationOccupancySeconds"] == pytest.approx(
            row["workerReleased"] - row["admitted"]
        )
    for slot in (0, 1):
        assigned = [row for row in rows if row["workerSlot"] == slot]
        for first, second in zip(assigned, assigned[1:]):
            assert first["workerReleased"] <= second["admitted"]
    assert trace["controllerCpu"]["schedulerThreadSeconds"] >= 0
    assert trace["controllerCpu"]["collectorThreadSeconds"] >= 0
    assert not any(
        thread.name == "ces-local-collector" for thread in threading.enumerate()
    )


@pytest.mark.parametrize("method", ["event", "selector"])
def test_result_collection_stall_does_not_stop_arrival_producer(
    monkeypatch, method: str
) -> None:
    entered = threading.Event()
    intervals = []
    original = separated.verify_result

    def deliberately_slow_verification(*args, **kwargs):
        if not entered.is_set():
            entered.set()
            start = time.perf_counter()
            time.sleep(0.15)
            intervals.append((start, time.perf_counter()))
        return original(*args, **kwargs)

    monkeypatch.setattr(separated, "verify_result", deliberately_slow_verification)
    trace = run_local_trace(
        LocalRunConfig(workers=1, tasks=12, size=4096, arrival_interval_seconds=0.01),
        scheduler="separated",
        arrival_wait=method,
    )
    assert trace["status"] == "SUCCESS"
    start, end = intervals[0]
    assert sum(start < row["released"] < end for row in trace["tasks"]) >= 3


@pytest.mark.parametrize("failure", ["timeout", "crash", "checksum"])
@pytest.mark.parametrize("method", ["event", "selector"])
def test_failure_stops_producer_collector_and_workers(
    failure: str, method: str
) -> None:
    children = {child.pid for child in mp.active_children()}
    config = LocalRunConfig(
        workers=1,
        tasks=4,
        size=1_048_576,
        arrival_interval_seconds=0,
        timeout_seconds=0.001 if failure == "timeout" else 10,
    )
    body = fixture(config.workload, config.size, config.seed)
    result = execute(config.workload, body)
    checksum = hashlib.sha256(result).hexdigest()
    with LocalWorkerPool(config, body, checksum) as pool:
        if failure == "crash":
            pool.workers[0].process.terminate()
            pool.workers[0].process.join(timeout=2)
        trace = separated.execute_separated_schedule(
            config,
            pool,
            "0" * 64 if failure == "checksum" else checksum,
            hashlib.sha256(body).hexdigest(),
            len(result),
            arrival_wait=method,
        )
    assert trace["status"] == "FAILED"
    assert len(trace["tasks"]) == 4
    assert trace["summary"]["throughputTasksPerSecond"] is None
    assert all(
        row["status"] in {"SUCCESS", "FAILED", "CANCELLED"} for row in trace["tasks"]
    )
    assert not any(
        thread.name == "ces-local-collector" for thread in threading.enumerate()
    )
    assert {child.pid for child in mp.active_children()} <= children


def test_selector_overdue_and_early_wakeup(monkeypatch) -> None:
    with separated.DeadlineWaiter("selector") as waiter:
        waits = []
        clocks = iter([1.0, 1.5, 2.0, 3.0])
        monkeypatch.setattr(separated.time, "perf_counter", lambda: next(clocks))
        monkeypatch.setattr(
            waiter._selector, "select", lambda seconds: waits.append(seconds) or []
        )
        assert waiter.wait_until(2.0) == 2.0
        assert waits == [1.0, 0.5]
        assert waiter.wait_until(2.0) == 3.0
        assert waits == [1.0, 0.5]  # No zero-timeout call for an overdue release.


@pytest.mark.parametrize("method", ["event", "selector"])
def test_waiter_cancellation_interrupts_long_wait_and_closes_resources(
    method: str, monkeypatch
) -> None:
    entered = threading.Event()
    results = []
    with separated.DeadlineWaiter(method) as waiter:
        target = waiter._selector if method == "selector" else waiter.cancelled
        name = "select" if method == "selector" else "wait"
        original = getattr(target, name)

        def signalled_wait(timeout: float):
            entered.set()
            return original(timeout)

        monkeypatch.setattr(target, name, signalled_wait)
        thread = threading.Thread(
            target=lambda: results.append(waiter.wait_until(time.perf_counter() + 60))
        )
        thread.start()
        try:
            assert entered.wait(2)
        finally:
            waiter.cancel()
            thread.join(2)
        assert not thread.is_alive()
        assert results == [None]
        assert waiter.wait_until(time.perf_counter() + 60) is None
        with pytest.raises(ValueError):
            waiter.wait_until(float("nan"))
    if method == "selector":
        assert waiter._writer.fileno() == -1
        assert waiter._selector.get_map() is None


def test_invalid_waiter_rejected_before_workers_start(monkeypatch) -> None:
    monkeypatch.setattr(
        LocalWorkerPool,
        "__enter__",
        lambda _: pytest.fail("must validate before spawning"),
    )
    with pytest.raises(ValueError):
        run_local_trace(LocalRunConfig(), scheduler="separated", arrival_wait="spin")
    with pytest.raises(ValueError):
        run_local_trace(LocalRunConfig(), scheduler="shared", arrival_wait="selector")
    with pytest.raises(ValueError):
        separated.DeadlineWaiter("spin")
