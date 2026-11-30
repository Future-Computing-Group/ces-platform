"""Exports must survive failed admission and exclude operational credentials."""

import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

import main
from services import openshift_runner, database
from services.diagnostics import build_report
from services.validation import ConfigRequestValidated


def test_public_run_defaults():
    for model in (
        main.ConfigRequest,
        main.ResourceEstimateRequest,
        ConfigRequestValidated,
    ):
        config = model(topology="C", server_count=20)
        assert (
            config.duration,
            config.iterations,
            config.device_count,
            config.pricing_model,
        ) == (5, 1, 50, "Fixed")


def test_report_redacts_credentials_and_limits_logs():
    experiment = {
        "id": "failed",
        "status": "failed",
        "config": {
            "duration": 5,
            "ssh_key_path": "/private/key",
            "password": "excluded",
            "container_image": "https://user:pass@registry/image",
        },
    }
    logs = ["old"] * 10001 + [
        "Authorization: Bearer private",
        'password="do not share"',
        "-----BEGIN OPENSSH PRIVATE KEY-----",
        "keybytes",
        "-----END OPENSSH PRIVATE KEY-----",
    ]
    report = build_report(
        experiment,
        logs,
        {"backend": {"token": "private"}, "remote_targets": ["private"]},
        {},
    )
    raw = json.dumps(report)
    for secret in (
        "keybytes",
        "do not share",
        "Bearer private",
        "user:pass",
        "/private/key",
        "excluded",
    ):
        assert secret not in raw
    assert report["limits"]["logs_may_be_truncated"]
    assert "remote_targets" not in raw
    assert report["configuration"]["duration"] == 5


@pytest.fixture
def export_dependencies(monkeypatch):
    monkeypatch.setattr(
        database, "get_failure_diagnostics", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        main.queue_manager,
        "get_experiment_status",
        AsyncMock(
            return_value={
                "id": "failed-run",
                "status": "failed",
                "config": {"pricing_model": "Fixed"},
            }
        ),
    )
    monkeypatch.setattr(main, "_attach_queue_runtime_metadata", lambda experiment: None)
    monkeypatch.setattr(
        main.metrics_streamer, "get_logs_for_experiment", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(
        main,
        "_read_container_log_tail",
        lambda *args, **kwargs: ["quota admission failed"],
    )
    monkeypatch.setattr(
        main,
        "get_runtime_status",
        AsyncMock(return_value={"backend": {"git_revision": "release"}}),
    )
    monkeypatch.setattr(openshift_runner, "enabled", lambda: True)
    monkeypatch.setattr(openshift_runner, "_namespace", lambda: "test")


def test_failed_run_export_survives_unavailable_cluster(
    monkeypatch, export_dependencies
):
    def unavailable(_namespace):
        raise openshift_runner.OpenShiftRunnerError("cluster offline")

    monkeypatch.setattr(openshift_runner, "_quota_statuses", unavailable)
    response = TestClient(main.app).get("/api/queue/failed-run/diagnostics")
    assert response.status_code == 200
    report = response.json()
    assert report["experiment"]["status"] == "failed"
    assert report["logs"] == ["quota admission failed"]
    assert report["quota_at_collection"]["status"] == "unavailable"
    assert report["runtime_at_collection"]["backend"]["git_revision"] == "release"
    assert response.headers["cache-control"] == "no-store"
    assert "attachment" in response.headers["content-disposition"]


def test_export_current_quota(monkeypatch, export_dependencies):
    monkeypatch.setattr(
        openshift_runner,
        "_quota_statuses",
        lambda _: [
            (
                "AppliedClusterResourceQuota/shared",
                {"hard": {"limits.cpu": "4"}, "used": {"limits.cpu": "2700m"}},
            )
        ],
    )
    report = TestClient(main.app).get("/api/queue/failed-run/diagnostics").json()
    assert report["quota_at_collection"]["quotas"][0]["used"]["limits.cpu"] == "2700m"


def test_unknown_run_returns_404(monkeypatch):
    monkeypatch.setattr(
        main.queue_manager, "get_experiment_status", AsyncMock(return_value=None)
    )
    assert TestClient(main.app).get("/api/queue/missing/diagnostics").status_code == 404


def test_invalid_id_rejected_before_files_are_read():
    assert TestClient(main.app).get("/api/queue/bad.id/diagnostics").status_code == 400


def test_rahti_small_run_fits_current_shared_cpu(monkeypatch):
    monkeypatch.setenv("CES_OPENSHIFT_NAMESPACE", "test")
    monkeypatch.setenv("CES_OPENSHIFT_JOB_MAX_CPU", "1.0")
    monkeypatch.setenv("CES_OPENSHIFT_JOB_MAX_MEMORY_MB", "8192")
    manifest = openshift_runner.build_job_manifest(
        experiment_id="default",
        config={
            "pricing_model": "Fixed",
            "duration": 5,
            "iterations": 1,
            "device_count": 50,
        },
        output_sub_path="output",
        model_sub_path="models",
    )
    monkeypatch.setattr(
        openshift_runner,
        "_quota_statuses",
        lambda _: [
            (
                "AppliedClusterResourceQuota/shared",
                {
                    "hard": {"limits.cpu": "4", "limits.memory": "16Gi"},
                    "used": {"limits.cpu": "2700m", "limits.memory": "8064Mi"},
                },
            )
        ],
    )
    lines = []
    openshift_runner._validate_job_quota("test", manifest, log=lines.append)
    snapshot = json.loads(lines[0].split(": ", 1)[1])
    assert snapshot["job_limits"]["cpu"] == "1"
    assert snapshot["quotas"][0]["used"]["limits.cpu"] == "2700m"
    # Preserve fail-fast admission if another workload consumes that headroom.
    monkeypatch.setattr(
        openshift_runner,
        "_quota_statuses",
        lambda _: [
            (
                "AppliedClusterResourceQuota/shared",
                {"hard": {"limits.cpu": "4"}, "used": {"limits.cpu": "3500m"}},
            )
        ],
    )
    with pytest.raises(
        openshift_runner.OpenShiftRunnerError, match="500m CPU available"
    ):
        openshift_runner._validate_job_quota("test", manifest)


def test_log_stream_failure_uses_persisted_tail(monkeypatch, export_dependencies):
    monkeypatch.setattr(
        main.metrics_streamer,
        "get_logs_for_experiment",
        AsyncMock(side_effect=RuntimeError("redis offline")),
    )
    monkeypatch.setattr(openshift_runner, "_quota_statuses", lambda _: [])
    response = TestClient(main.app).get("/api/queue/failed-run/diagnostics")
    assert response.status_code == 200
    assert response.json()["logs"] == ["quota admission failed"]
