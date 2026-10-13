"""Runtime-status API tests."""

import asyncio

from fastapi.testclient import TestClient

from main import app
from services import runtime_status


def test_runtime_status_reports_backend_and_runtime_sections():
    client = TestClient(app)
    response = client.get("/api/runtime/status")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["backend"]["name"] == "CES Backend"
    assert data["backend"]["instance_id"].startswith("ces-")
    assert "auth" not in data
    assert "runtime" in data
    assert data["runtime"]["mode"] in {"docker", "openshift"}
    assert data["runtime"]["engine"] in {"Docker", "OpenShift"}
    assert "engine_status" in data["runtime"]
    assert "paths" in data
    assert "remote_targets" in data


def test_openshift_runtime_does_not_probe_local_docker(monkeypatch, tmp_path):
    token = tmp_path / "token"
    token.write_text("test", encoding="utf-8")
    monkeypatch.setenv("CES_LOCAL_RUNTIME", "openshift")
    monkeypatch.setenv("CES_OPENSHIFT_SIM_IMAGE", "registry.example/ces:sha")
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "kubernetes.default.svc")
    monkeypatch.setattr(runtime_status, "_service_account_token_path", lambda: token)

    status = asyncio.run(runtime_status._execution_runtime_status())

    assert status["mode"] == "openshift"
    assert status["engine"] == "OpenShift"
    assert status["engine_status"] == "healthy"
    assert status["docker"] == "not_applicable"
    assert status["default_image"] == "registry.example/ces:sha"
