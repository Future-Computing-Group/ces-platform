"""Failure capture must persist independently of Redis and preserve known causes."""

import json
import shlex
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

import main
from services import database, diagnostics, metrics_streamer, queue_manager


@pytest.mark.parametrize(
    "reason, logs, code, certainty",
    [
        (
            "OpenShift quota admission failed before Job creation: shared quota has 1300m CPU available; the Job requires 1400m",
            [],
            "QUOTA_EXCEEDED",
            "confirmed",
        ),
        ("SLURM_OUT_OF_MEMORY", [], "OUT_OF_MEMORY", "confirmed"),
        ("EXIT_137", [], "FORCED_TERMINATION", "possible"),
        (
            "EXIT_137",
            ["OpenShift container termination: exitCode=137, reason=OOMKilled"],
            "OUT_OF_MEMORY",
            "confirmed",
        ),
        ("SLURM_TIMEOUT", [], "TIME_LIMIT", "confirmed"),
        ("Permission denied (publickey)", [], "SSH_AUTHENTICATION", "confirmed"),
        ("Certificate invalid: expired", [], "SSH_AUTHENTICATION", "confirmed"),
        ("Host key verification failed", [], "SSH_HOST_KEY", "confirmed"),
        ("Connection refused", [], "SSH_CONNECTION", "confirmed"),
        ("pod cannot start: ImagePullBackOff", [], "IMAGE_STARTUP", "confirmed"),
        ("REMOTE_SYNC_FAILED", [], "REMOTE_SYNC", "confirmed"),
        ("QUEUE_DISPATCH_FAILED", [], "QUEUE_DISPATCH", "confirmed"),
        ("RQ_JOB_MISSING", [], "WORKER_LOST", "confirmed"),
        ("SLURM_NODE_FAIL", [], "NODE_FAILURE", "confirmed"),
        ("EXIT_1", ["SLURM state: OUT_OF_MEMORY"], "OUT_OF_MEMORY", "confirmed"),
        ("EXIT_1", [], "UNKNOWN", "unknown"),
    ],
)
def test_evidence_classification(reason, logs, code, certainty):
    result = diagnostics.diagnose_failure(reason, logs)
    assert result["code"] == code
    assert result["certainty"] == certainty
    assert result["suggested_fix"]


def test_final_reason_wins_over_old_recovered_error():
    result = diagnostics.diagnose_failure(
        "REMOTE_SYNC_FAILED", ["Old warning: ImagePullBackOff"]
    )
    assert result["code"] == "REMOTE_SYNC"


@pytest_asyncio.fixture
async def failure_db(monkeypatch, tmp_path):
    await database.close_connection()
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "failures.db"))
    monkeypatch.setattr(database, "_db_lock", None)
    monkeypatch.setattr(
        diagnostics, "_read_failure_log_tail", lambda _: ["persisted runtime evidence"]
    )
    monkeypatch.setattr(
        metrics_streamer, "get_logs_for_experiment", AsyncMock(return_value=[])
    )
    yield
    await database.close_connection()


@pytest.mark.asyncio
async def test_failed_transition_captures_without_live_services_and_survives_restart(
    failure_db, monkeypatch
):
    live = AsyncMock(side_effect=RuntimeError("Redis unavailable"))
    monkeypatch.setattr(metrics_streamer, "get_logs_for_experiment", live)
    await database.create_experiment("failed-local", {"target": "local"})
    await database.update_experiment_status("failed-local", "failed")
    report = await database.get_failure_diagnostics("failed-local")
    assert report["logs"] == ["persisted runtime evidence"]
    assert report["capture"]["automatic"]
    live.assert_not_called()  # Core capture never depends on Redis or SSH.
    await database.close_connection()
    assert (await database.get_failure_diagnostics("failed-local")) == report
    assert (await database.get_experiment("failed-local"))["status"] == "failed"


@pytest.mark.asyncio
async def test_publish_captures_reason_before_redis_failure(failure_db, monkeypatch):
    await database.create_experiment("quota", {"target": "local"})
    await database.update_experiment_status("quota", "failed")
    redis = AsyncMock()
    redis.xadd.side_effect = RuntimeError("Redis offline")
    monkeypatch.setattr(metrics_streamer, "get_async_redis", lambda: redis)
    with pytest.raises(RuntimeError, match="Redis offline"):
        await metrics_streamer.publish_state(
            "quota",
            {
                "status": "failed",
                "reason": "OpenShift quota admission failed; 1300m CPU available; requires 1400m",
            },
        )
    report = await database.get_failure_diagnostics("quota")
    assert report["failure"]["code"] == "QUOTA_EXCEEDED"
    assert "1300m" in report["failure"]["evidence"][0]
    assert (await database.get_experiment("quota"))[
        "failure_reason"
    ] == "QUOTA_EXCEEDED"


@pytest.mark.asyncio
async def test_duplicate_failure_is_idempotent_and_completed_runs_are_untouched(
    failure_db,
):
    await database.create_experiment("run", {"target": "local"})
    await database.update_experiment_status("run", "failed")
    first = await diagnostics.capture_failure("run", "SLURM_TIMEOUT", include_live=True)
    second = await diagnostics.capture_failure(
        "run", "SLURM_TIMEOUT", include_live=True
    )
    assert first == second
    await database.update_experiment_status("run", "completed")
    assert (
        await diagnostics.capture_failure(
            "run", "SLURM_OUT_OF_MEMORY", include_live=True
        )
        is None
    )
    assert (await database.get_failure_diagnostics("run")) == first


@pytest.mark.asyncio
async def test_diagnostic_error_does_not_mask_failed_state(failure_db, monkeypatch):
    await database.create_experiment("run", {})
    monkeypatch.setattr(
        diagnostics,
        "capture_failure",
        AsyncMock(side_effect=RuntimeError("capture unavailable")),
    )
    assert await database.update_experiment_status("run", "failed")
    assert (await database.get_experiment("run"))["status"] == "failed"


@pytest.mark.asyncio
async def test_remote_log_capture_is_bounded_and_quoted(failure_db, monkeypatch):
    await database.create_experiment("remote", {"target": "remote"})
    await database.update_experiment_container_id("remote", "slurm:123")
    await database.update_experiment_status("remote", "failed")
    monkeypatch.setattr(
        queue_manager,
        "_build_remote_ssh",
        lambda _: {"ssh_prefix": ["ssh", "configured-target"]},
    )
    monkeypatch.setattr(
        queue_manager,
        "_build_remote_paths",
        lambda *args: {"remote_base": "/scratch/run 'quoted'; $(unsafe)"},
    )
    execute = AsyncMock(
        return_value=(0, "slurmstepd: Detected 1 oom_kill event\npassword=private", "")
    )
    monkeypatch.setattr(queue_manager, "_run_remote_cmd", execute)
    report = await diagnostics.capture_failure(
        "remote", "SLURM_FAILED", include_live=True
    )
    assert report["failure"]["code"] == "OUT_OF_MEMORY"
    assert report["capture"]["remote_logs"] == "captured"
    assert "private" not in json.dumps(report)
    args, kwargs = execute.call_args
    assert args[0][:2] == ["ssh", "configured-target"]
    shell = shlex.split(args[0][-1])
    assert shell[:2] == ["bash", "-lc"]
    assert 'tail -c 32768 -- "$f"' in shell[2]
    assert kwargs["timeout_sec"] == 8.0


@pytest.mark.asyncio
async def test_remote_connection_failure_preserves_scheduler_cause(
    failure_db, monkeypatch
):
    await database.create_experiment("remote", {"target": "remote"})
    await database.update_experiment_container_id("remote", "slurm:123")
    await database.update_experiment_status("remote", "failed")
    monkeypatch.setattr(
        diagnostics,
        "_remote_failure_tail",
        AsyncMock(side_effect=RuntimeError("SSH offline")),
    )
    report = await diagnostics.capture_failure(
        "remote", "SLURM_TIMEOUT", include_live=True
    )
    assert report["failure"]["code"] == "TIME_LIMIT"
    assert report["capture"]["remote_logs"] == "unavailable"


@pytest.mark.asyncio
async def test_deleting_run_removes_diagnostic_snapshot(failure_db):
    await database.create_experiment("deleted", {})
    await database.update_experiment_status("deleted", "failed")
    assert await database.get_failure_diagnostics("deleted")
    await database.delete_experiment("deleted")
    assert await database.get_failure_diagnostics("deleted") is None


def test_gui_api_returns_saved_diagnosis_without_log_service(monkeypatch):
    report = {
        "failure": diagnostics.diagnose_failure("SLURM_TIMEOUT", []),
        "collected_at": "2026-10-13T10:00:00Z",
        "capture": {"automatic": True, "live_attempted": True},
    }
    monkeypatch.setattr(
        database,
        "get_experiment",
        AsyncMock(return_value={"id": "failed", "status": "failed"}),
    )
    monkeypatch.setattr(
        database, "get_failure_diagnostics", AsyncMock(return_value=report)
    )
    collect = AsyncMock(side_effect=RuntimeError("should not recollect"))
    monkeypatch.setattr(diagnostics, "capture_failure_safely", collect)
    response = TestClient(main.app).get("/api/queue/failed/failure-diagnostics")
    assert response.status_code == 200
    assert response.json()["data"]["failure"]["code"] == "TIME_LIMIT"
    collect.assert_not_called()


def test_historical_failed_run_is_backfilled(monkeypatch):
    report = {
        "failure": diagnostics.diagnose_failure("ImagePullBackOff", []),
        "collected_at": "2026-10-13T10:00:00Z",
        "capture": {"automatic": True, "live_attempted": True},
    }
    monkeypatch.setattr(
        database,
        "get_experiment",
        AsyncMock(return_value={"id": "old", "status": "failed"}),
    )
    monkeypatch.setattr(
        database, "get_failure_diagnostics", AsyncMock(return_value=None)
    )
    capture = AsyncMock(return_value=report)
    monkeypatch.setattr(diagnostics, "capture_failure_safely", capture)
    response = TestClient(main.app).get("/api/queue/old/failure-diagnostics")
    assert response.json()["data"]["failure"]["code"] == "IMAGE_STARTUP"
    capture.assert_awaited_once_with("old", include_live=True)


@pytest.mark.asyncio
async def test_weaker_concurrent_capture_cannot_erase_confirmed_diagnosis(failure_db):
    await database.create_experiment("run", {})
    await database.update_experiment_status("run", "failed")
    confirmed = await diagnostics.capture_failure(
        "run", "SLURM_OUT_OF_MEMORY", include_live=True
    )
    weaker = diagnostics.build_report({"id": "run"}, [], {}, {})
    weaker["failure"] = diagnostics.diagnose_failure("EXIT_137", [])
    weaker["capture"] = {"reason": "EXIT_137"}
    await database.save_failure_diagnostics("run", weaker)
    final = await database.get_failure_diagnostics("run")
    assert final["failure"]["code"] == "OUT_OF_MEMORY"
    assert final["first_captured_at"] == confirmed["first_captured_at"]


@pytest.mark.parametrize(
    "raw, normalized",
    [
        ("OUT_OF_MEMORY+", "OUT_OF_MEMORY"),
        ("TIMEOUT", "TIMEOUT"),
        ("CANCELLED by 12345", "CANCELLED"),
        ("", ""),
    ],
)
def test_slurm_state_normalization_preserves_terminal_failure(raw, normalized):
    assert queue_manager.normalize_slurm_state(raw) == normalized


@pytest.mark.asyncio
async def test_bulk_failed_transition_captures_each_run(failure_db):
    await database.create_experiment("first", {})
    await database.create_experiment("second", {})
    assert await database.bulk_update_experiment_status("failed", ["queued"]) == 2
    assert await database.get_failure_diagnostics("first")
    assert await database.get_failure_diagnostics("second")


def test_negative_oom_record_is_not_confirmed_memory_exhaustion():
    result = diagnostics.diagnose_failure(
        "EXIT_137", ["Container inspect: OOMKilled=False"]
    )
    assert result["code"] == "FORCED_TERMINATION"
    assert result["certainty"] == "possible"


def test_unknown_failure_keeps_useful_error_excerpt():
    result = diagnostics.diagnose_failure(
        "EXIT_1",
        ["Custom runtime error: incompatible accelerator binary", "Cleanup finished"],
    )
    assert "Custom runtime error: incompatible accelerator binary" in result["evidence"]


@pytest.mark.asyncio
async def test_rq_crash_evidence_is_automatically_retained_and_redacted(
    failure_db, monkeypatch
):
    from services import task_queue

    await database.create_experiment("crashed", {})
    await database.update_experiment_status("crashed", "failed")
    monkeypatch.setattr(
        task_queue,
        "get_job_failure_details",
        lambda _: "RuntimeError: Connection refused\npassword=private",
    )
    report = await diagnostics.capture_failure(
        "crashed", "RQ_JOB_FAILED", include_live=True
    )
    assert report["failure"]["code"] == "SSH_CONNECTION"
    assert any("RuntimeError: Connection refused" in line for line in report["logs"])
    assert "private" not in json.dumps(report)


def test_run_page_snapshot_uses_durable_metadata_when_redis_is_offline(monkeypatch):
    monkeypatch.setattr(
        main.queue_manager,
        "get_experiment_status",
        AsyncMock(side_effect=RuntimeError("Redis offline")),
    )
    monkeypatch.setattr(
        database,
        "get_experiment",
        AsyncMock(return_value={"id": "failed", "status": "failed", "config": {}}),
    )
    monkeypatch.setattr(main, "_attach_queue_runtime_metadata", lambda _: None)
    monkeypatch.setattr(
        metrics_streamer,
        "get_logs_for_experiment",
        AsyncMock(side_effect=RuntimeError("Redis offline")),
    )
    monkeypatch.setattr(
        main, "_read_container_log_tail", lambda *args, **kwargs: ["persisted log"]
    )
    monkeypatch.setattr(
        main, "get_experiment_metrics", AsyncMock(return_value={"status": "not_found"})
    )
    monkeypatch.setattr(
        main,
        "get_experiment_profit",
        AsyncMock(return_value={"status": "success", "data": []}),
    )
    monkeypatch.setattr(main, "get_metrics_timeseries", AsyncMock(return_value=[]))
    response = TestClient(main.app).get("/api/queue/failed/snapshot")
    assert response.status_code == 200
    assert response.json()["meta"]["status"] == "failed"
    assert response.json()["logs"] == ["persisted log"]


@pytest.mark.asyncio
async def test_snapshot_merge_reserves_sqlite_write_lock_before_reading_previous_report(
    failure_db, monkeypatch
):
    import sqlite3

    await database.create_experiment("run", {})
    await database.update_experiment_status("run", "failed")
    report = await database.get_failure_diagnostics("run")
    original_read = database._execute_read_with_retry
    checked = False

    async def read_and_attempt_competing_write(conn, query, params=()):
        nonlocal checked
        if query.startswith("SELECT report FROM experiment_failure_diagnostics"):
            checked = True
            # A separate SQLite connection models another API/worker process.
            with sqlite3.connect(database.DB_PATH, timeout=0.01) as competing:
                with pytest.raises(sqlite3.OperationalError, match="locked"):
                    competing.execute(
                        "UPDATE experiment_failure_diagnostics SET report = '{}' WHERE experiment_id = 'run'"
                    )
        return await original_read(conn, query, params)

    monkeypatch.setattr(
        database, "_execute_read_with_retry", read_and_attempt_competing_write
    )
    assert await database.save_failure_diagnostics("run", report)
    assert checked


@pytest.mark.asyncio
async def test_scheduler_reason_saved_with_failed_status_without_redis(
    failure_db, monkeypatch
):
    monkeypatch.setattr(
        metrics_streamer,
        "get_logs_for_experiment",
        AsyncMock(side_effect=ConnectionError("offline")),
    )
    await database.create_experiment("scheduler-timeout", {"target": "remote"})
    await database.update_experiment_status(
        "scheduler-timeout", "failed", failure_reason="SLURM_TIMEOUT"
    )
    report = await database.get_failure_diagnostics("scheduler-timeout")
    assert report["failure"]["code"] == "TIME_LIMIT"
    assert report["failure"]["certainty"] == "confirmed"
    assert report["capture"]["automatic"] is True
    assert report["capture"]["reason"] == "SLURM_TIMEOUT"
    metrics_streamer.get_logs_for_experiment.assert_not_awaited()
