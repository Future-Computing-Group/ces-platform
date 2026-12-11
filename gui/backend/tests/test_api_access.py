"""Access-policy regression tests for the unauthenticated CES API."""

from fastapi.testclient import TestClient

from main import app


client = TestClient(app)


def test_mutation_request_reaches_route_layer_without_credentials():
    response = client.post("/api/not-a-real-route", json={})

    assert response.status_code == 404


def test_removed_local_token_endpoint_is_not_exposed():
    response = client.get("/api/auth/local-token")

    assert response.status_code == 404


def test_inline_registry_credentials_are_rejected_before_persistence():
    from unittest.mock import AsyncMock, patch

    payload = {
        "topology": "C",
        "server_count": 6,
        "apptainer_registry_username": "user",
        "apptainer_registry_password": "hunter2",
    }
    with patch("main.queue_manager.enqueue_experiment", new=AsyncMock(return_value="x")) as add:
        response = client.post("/api/queue", json=payload)

    assert response.status_code == 422
    assert "apptainer_authfile" in response.text
    add.assert_not_called()


def test_stored_secrets_are_redacted_from_experiment_responses():
    from unittest.mock import AsyncMock, patch

    experiment = {
        "id": "exp-secret",
        "status": "completed",
        "config": {
            "topology": "C",
            "apptainer_registry_password": "hunter2",
            "backend_target": {"name": "cluster", "apiToken": "tok-123"},
        },
    }
    with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=dict(experiment))), \
         patch("main.queue_manager.get_all_experiments", new=AsyncMock(return_value=[dict(experiment)])):
        single = client.get("/api/queue/exp-secret")
        listing = client.get("/api/queue")

    for response in (single, listing):
        assert response.status_code == 200
        assert "hunter2" not in response.text
        assert "tok-123" not in response.text
        assert '"topology":"C"' in response.text.replace(" ", "")


def test_direct_start_binds_to_localhost():
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    hosts = [
        keyword.value.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "run"
        for keyword in node.keywords
        if keyword.arg == "host"
    ]
    assert hosts == ["127.0.0.1"]


def test_unvalidated_batch_enqueue_endpoint_is_removed():
    from unittest.mock import AsyncMock, patch

    with patch("main.queue_manager.enqueue_experiment", new=AsyncMock(return_value="x")) as add:
        response = client.post(
            "/api/queue/batch",
            json={"topology": "C", "server_count": 20, "pricing_models": ["DDPG"]},
        )

    assert response.status_code in {404, 405}
    add.assert_not_called()


def test_inline_credentials_inside_backend_target_are_rejected():
    from unittest.mock import AsyncMock, patch

    payload = {
        "topology": "C",
        "server_count": 6,
        "backend_target": {
            "name": "cluster",
            "apptainerRegistryPassword": "secret-value",
        },
    }
    with patch("main.queue_manager.enqueue_experiment", new=AsyncMock(return_value="x")) as add:
        response = client.post("/api/queue", json=payload)

    assert response.status_code == 422
    assert "backend_target" in response.text
    add.assert_not_called()


def test_comparison_endpoint_redacts_stored_secrets():
    from unittest.mock import AsyncMock, patch

    experiment = {
        "id": "exp-secret",
        "status": "completed",
        "config": {
            "topology": "C",
            "apptainer_registry_password": "hunter2",
            "backend_target": {"name": "cluster", "apiToken": "tok-123"},
        },
    }
    with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=dict(experiment))), \
         patch("main.get_experiment_summary_metrics", new=AsyncMock(return_value={"data": {}})), \
         patch("main.get_experiment_profit", new=AsyncMock(return_value={"data": []})):
        response = client.get("/api/queue/exp-secret/comparison")

    assert response.status_code == 200
    assert "hunter2" not in response.text
    assert "tok-123" not in response.text


def test_resume_run_paths_are_accepted_and_empty_device_classes_rejected():
    from unittest.mock import AsyncMock, patch

    with patch("main.queue_manager.enqueue_experiment", new=AsyncMock(return_value="exp-1")):
        ok_resp = client.post(
            "/api/queue",
            json={
                "topology": "C",
                "server_count": 6,
                "resume_run_remote_path": "/remote/runs/run_001",
                "resume_run_local_path": "/local/runs/run_001",
            },
        )
        empty_dc_resp = client.post(
            "/api/queue",
            json={"topology": "C", "server_count": 6, "device_classes": {}},
        )
        inverted_lp_resp = client.post(
            "/api/queue",
            json={
                "topology": "C",
                "server_count": 6,
                "pricing_model": "Load-Proportional",
                "greedy_config": {"minimumPrice": 0.8, "maximumPrice": 0.2},
            },
        )

    assert ok_resp.status_code == 200
    assert empty_dc_resp.status_code == 422
    assert inverted_lp_resp.status_code == 422
    assert "minimumPrice" in inverted_lp_resp.text
