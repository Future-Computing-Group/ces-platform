"""Real processes plus analytical invariants for the local concurrency harness."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from tools.application_payloads import execute, fixture
from tools.local_concurrent_executor import (
    LocalRunConfig,
    LocalWorkerPool,
    execute_schedule,
    run_local_trace,
    summarize_tasks,
)
from tools.run_local_multicore_experiment import main


@pytest.mark.parametrize(
    "changes",
    [
        {"workers": 0},
        {"workers": True},
        {"tasks": 513},
        {"size": 5},
        {"arrival_interval_seconds": float("nan")},
        {"timeout_seconds": 0},
        {"task_ram_mib": 100, "ram_budget_mib": 99},
        {"workload": "unknown"},
        {"workload": "image", "size": 4096},
        {"seed": -1},
        {"tasks": 10, "arrival_interval_seconds": 1, "timeout_seconds": 9},
    ],
)
def test_invalid_contract_rejected(changes: dict) -> None:
    with pytest.raises(ValueError):
        replace(LocalRunConfig(), **changes).validate()


def assert_measurements(trace: dict) -> None:
    assert trace["status"] == "SUCCESS", trace.get("failureReason")
    for row in trace["tasks"]:
        assert row["status"] == "SUCCESS"
        assert row["checksum"] == trace["fixture"]["expectedChecksum"]
        assert row["plannedArrival"] <= row["released"] <= row["dispatched"]
        assert (
            row["dispatched"]
            <= row["executionStarted"]
            <= row["executionFinished"]
            <= row["resultReceived"]
        )
        assert row["queueSeconds"] + row["executionSeconds"] == pytest.approx(
            row["serverSojournSeconds"]
        )
        assert row["admissionWaitSeconds"] + row[
            "dispatchToExecutionSeconds"
        ] == pytest.approx(row["queueSeconds"])
        assert row["workerReleased"] == row["resultReceived"]
    for worker in trace["workers"]:
        assert (
            worker["warmup"]["workerFinishedMonotonicSeconds"]
            < trace["targetMonotonicStartSeconds"]
        )
        matching = [
            row for row in trace["tasks"] if row["workerSlot"] == worker["slot"]
        ]
        assert all(row["workerPid"] == worker["pid"] for row in matching)
        for previous, current in zip(matching, matching[1:]):
            assert previous["workerReleased"] <= current["dispatched"]
    assert trace["contract"]["dedicatedCorePlacementVerified"] is False


def test_real_processes_overlap_and_preserve_fifo_and_measurements() -> None:
    if (os.cpu_count() or 1) < 2:
        pytest.skip("requires two logical CPUs")
    trace = run_local_trace(
        LocalRunConfig(
            workers=2,
            tasks=6,
            size=1_048_576,
            arrival_interval_seconds=0,
            timeout_seconds=20,
        )
    )
    assert_measurements(trace)
    assert len({worker["pid"] for worker in trace["workers"]}) == 2
    assert trace["summary"]["maxOverlappingExecutionIntervals"] == 2
    assert [
        row["taskId"]
        for row in sorted(trace["tasks"], key=lambda row: row["dispatched"])
    ] == list(range(1, 7))
    assert trace["tasks"][-1]["released"] < min(
        row["executionFinished"] for row in trace["tasks"]
    )
    assert trace["tasks"][2]["admissionWaitSeconds"] > 0


def test_ram_reservations_limit_concurrency_without_losing_tasks() -> None:
    trace = run_local_trace(
        LocalRunConfig(
            workers=min(2, os.cpu_count() or 1),
            tasks=4,
            size=262144,
            arrival_interval_seconds=0,
            task_ram_mib=64,
            ram_budget_mib=64,
        )
    )
    assert_measurements(trace)
    assert trace["summary"]["maxOverlappingExecutionIntervals"] == 1
    assert all(row["activeWorkersAtAdmission"] == 0 for row in trace["tasks"])


def test_scheduled_offsets_are_not_shifted_by_execution() -> None:
    trace = run_local_trace(
        LocalRunConfig(workers=1, tasks=4, size=262144, arrival_interval_seconds=0.005)
    )
    assert_measurements(trace)
    planned = [row["plannedArrival"] for row in trace["tasks"]]
    assert [value - planned[0] for value in planned] == pytest.approx(
        [0, 0.005, 0.010, 0.015]
    )
    assert trace["summary"]["maxOverlappingExecutionIntervals"] == 1


def test_timeout_retains_all_task_outcomes_and_stops_children() -> None:
    before = {child.pid for child in mp.active_children()}
    trace = run_local_trace(
        LocalRunConfig(
            workers=1,
            tasks=4,
            size=4_194_304,
            arrival_interval_seconds=0,
            timeout_seconds=0.001,
        )
    )
    assert trace["status"] == "FAILED"
    assert "TimeoutError" in trace["failureReason"]
    assert len(trace["tasks"]) == 4
    assert all(
        row["status"] in {"SUCCESS", "FAILED", "CANCELLED"} for row in trace["tasks"]
    )
    assert trace["summary"]["throughputTasksPerSecond"] is None
    assert {child.pid for child in mp.active_children()} <= before


@pytest.mark.parametrize("crash", [False, True])
def test_bad_result_or_worker_exit_aborts_without_hanging(crash: bool) -> None:
    config = LocalRunConfig(workers=1, tasks=2, size=4096, arrival_interval_seconds=0)
    body = fixture(config.workload, config.size, config.seed)
    result = execute(config.workload, body)
    checksum = hashlib.sha256(result).hexdigest()
    with LocalWorkerPool(config, body, checksum) as pool:
        if crash:
            pool.workers[0].process.terminate()
            pool.workers[0].process.join(timeout=2)
        started = time.perf_counter()
        trace = execute_schedule(
            config,
            pool,
            checksum if crash else "0" * 64,
            hashlib.sha256(body).hexdigest(),
            len(result),
        )
        assert time.perf_counter() - started < 5
        assert trace["status"] == "FAILED"
        assert trace["summary"]["throughputTasksPerSecond"] is None


def test_warmup_failure_cleans_up_every_started_process() -> None:
    before = {child.pid for child in mp.active_children()}
    config = LocalRunConfig(workers=min(2, os.cpu_count() or 1), tasks=2, size=4096)
    body = fixture(config.workload, config.size, config.seed)
    with pytest.raises(RuntimeError, match="warm-up"):
        LocalWorkerPool(config, body, "0" * 64)
    assert {child.pid for child in mp.active_children()} <= before


def test_peak_overlap_and_cpu_rate_are_distinct_metrics() -> None:
    rows = [
        dict(
            status="SUCCESS",
            executionStarted=0.0,
            executionFinished=2.0,
            resultReceived=2.1,
            workerPid=pid,
            queueSeconds=0.0,
            executionSeconds=2.0,
            resourceObservation={"processCpuSeconds": 0.4},
        )
        for pid in (1, 2)
    ]
    summary = summarize_tasks(rows, 0)
    assert summary["maxOverlappingExecutionIntervals"] == 2
    assert summary["cpuSecondsPerExecutionWindowSecond"] == pytest.approx(0.4)


@pytest.mark.parametrize("scheduler", ["shared", "separated"])
def test_cli_preserves_sources_and_never_overwrites(
    tmp_path: Path, scheduler: str
) -> None:
    target = tmp_path / "pilot"
    command = [
        sys.executable,
        "tools/run_local_multicore_experiment.py",
        "--output",
        str(target),
        "--workers",
        "1",
        "--repetitions",
        "1",
        "--tasks",
        "2",
        "--size",
        "4096",
        "--scheduler",
        scheduler,
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((target / "report.json").read_text())
    assert report["status"] == "SUCCESS"
    assert report["scheduler"] == scheduler
    for name, digest in report["artifactSha256"].items():
        assert hashlib.sha256((target / name).read_bytes()).hexdigest() == digest
    # The staged fixture comes from campaign_fixtures, so its source is pinned too.
    assert "source/campaign_fixtures.py" in report["artifactSha256"]
    original = (target / "report.json").read_bytes()
    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert (target / "report.json").read_bytes() == original


def test_invalid_cli_leaves_no_output(tmp_path: Path) -> None:
    target = tmp_path / "invalid"
    with pytest.raises(SystemExit):
        main(["--output", str(target), "--workers", "0"])
    assert not target.exists()


def test_cli_rejects_worker_counts_the_ram_budget_cannot_run(tmp_path: Path) -> None:
    target = tmp_path / "under-budget"
    with pytest.raises(SystemExit):
        main(
            [
                "--output",
                str(target),
                "--workers",
                "2",
                "--task-ram-mib",
                "100",
                "--ram-budget-mib",
                "150",
                "--repetitions",
                "1",
                "--tasks",
                "2",
                "--size",
                "4096",
            ]
        )
    assert not target.exists()
