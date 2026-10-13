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
