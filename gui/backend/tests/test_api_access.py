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
