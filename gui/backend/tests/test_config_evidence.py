import pytest
import random

from fastapi.testclient import TestClient

from main import app
from services import topology_generator


client = TestClient(app)


def _payload(seed: int = 42) -> dict:
    return {
        "topology": "C",
        "server_count": 6,
        "heterogeneous": False,
        "seed": seed,
        "map_length": 1100,
        "map_width": 1100,
        "coverage_radius": 45,
        "link_strategy": "tree",
        "placement_strategy": "degree",
    }


def test_generated_config_returns_reproducibility_evidence() -> None:
    response = client.post("/api/config/generate", json=_payload())

    assert response.status_code == 200
    body = response.json()
    evidence = body["evidence"]

    assert evidence["schema_version"] == body["config"]["version"]
    assert evidence["canonicalization"] == "json-sort-keys-v1"
    assert evidence["node_count"] == len(body["config"]["infrastructure"]["nodes"])
    assert evidence["link_count"] == len(body["config"]["infrastructure"]["links"])
    assert evidence["server_count"] == 6
    assert len(evidence["config_sha256"]) == 64
    assert set(evidence["config_sha256"]) <= set("0123456789abcdef")


def test_generated_config_hash_is_stable_and_seed_sensitive() -> None:
    first = client.post("/api/config/generate", json=_payload(seed=42)).json()
    repeated = client.post("/api/config/generate", json=_payload(seed=42)).json()
    changed = client.post("/api/config/generate", json=_payload(seed=43)).json()

    assert first["evidence"]["config_sha256"] == repeated["evidence"]["config_sha256"]
    assert first["evidence"]["config_sha256"] != changed["evidence"]["config_sha256"]


def test_generated_config_preserves_frontend_scenario_sections() -> None:
    payload = _payload()
    payload.update(
        {
            "orchestration": "EDGE_AND_CLOUD",
            "network_config": {"wan": {"bandwidth": 321, "latency": 0.123}},
            "device_classes": {
                "sensor": {
                    "percentage": 100,
                    "cores": 2,
                    "mips": 1200,
                    "ram": 1024,
                    "storage": 8000,
                    "battery": True,
                    "batteryCapacity": 10,
                    "idleConsumption": 0.5,
                    "maxConsumption": 2.5,
                    "mobility": False,
                    "speed": 0,
                }
            },
            "applications": [
                {
                    "name": "SLO workload",
                    "rate": 2.5,
                    "usagePercentage": 100,
                    "latency": 0.25,
                    "requestSizeMin": 128,
                    "requestSizeMax": 512,
                    "resultRatioMin": 0.1,
                    "resultRatioMax": 0.4,
                    "taskLength": 4000,
                }
            ],
        }
    )

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 200
    config = response.json()["config"]
    assert config["network"]["wan"] == {"bandwidth": 321.0, "latency": 0.123}
    assert set(config["infrastructure"]["deviceClasses"]) == {"sensor"}
    assert config["infrastructure"]["deviceClasses"]["sensor"]["mips"] == 1200
    assert config["applications"][0]["name"] == "SLO workload"
    assert config["applications"][0]["taskLength"] == 4000
    assert config["orchestration"]["architectures"] == ["EDGE_AND_CLOUD"]


def test_invalid_device_mix_fails_before_topology_generation() -> None:
    payload = _payload()
    payload["device_classes"] = {
        "sensor": {
            "percentage": 90,
            "cores": 2,
            "mips": 1200,
            "ram": 1024,
            "storage": 8000,
            "battery": True,
            "batteryCapacity": 10,
            "idleConsumption": 0.5,
            "maxConsumption": 2.5,
            "mobility": False,
            "speed": 0,
        }
    }

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 422
    assert "device class percentages must sum to 100" in response.text


def test_fractional_device_mix_is_rejected_as_invalid_request() -> None:
    sensor = {
        "cores": 2,
        "mips": 1200,
        "ram": 1024,
        "storage": 8000,
        "battery": True,
        "batteryCapacity": 10,
        "idleConsumption": 0.5,
        "maxConsumption": 2.5,
        "mobility": False,
        "speed": 0,
    }
    payload = _payload()
    payload["device_classes"] = {
        "sensor": {**sensor, "percentage": 33.5},
        "phone": {**sensor, "percentage": 66.5},
    }

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 422
    assert "percentage" in response.text


def test_seeded_topology_does_not_mutate_global_random_state() -> None:
    random.seed(12345)
    expected_next = random.random()
    random.seed(12345)

    topology_generator.generate_topology(server_count=6, seed=42)

    assert random.random() == expected_next


def test_fractional_mips_survives_generate_endpoint() -> None:
    payload = _payload()
    payload.update({
        "server_count": 50,
        "homo_config": {
            "cores": 9,
            "mips": 13333.333333333334,
            "ram": 32000,
            "storage": 512000,
            "idleConsumption": 66,
            "maxConsumption": 129,
        },
    })

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 200
    baseline = response.json()["config"]["infrastructure"]["serverClasses"]["baseline"]
    assert baseline["mips"] == 13333.333333333334


def test_forced_tier_and_task_trace_reach_the_resolved_configuration() -> None:
    trace = {
        "schema": "ces-task-trace/v1",
        "traceId": "replay",
        "split": "pilot",
        "generatedAt": "2026-08-13T00:00:00Z",
        "seed": 1,
        "durationSeconds": 300.0,
        "deviceCount": 50,
        "tasksSha256": "a" * 64,
        "taskCount": 0,
        "generation": {},
        "tasks": [],
    }
    payload = _payload()
    payload.update({"forced_destination_tier": "CLOUD", "task_trace": trace})

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 200, response.text
    config = response.json()["config"]
    assert config["execution"]["forcedDestinationTier"] == "CLOUD"
    assert config["taskTrace"]["traceId"] == "replay"


def test_unknown_request_keys_are_rejected() -> None:
    payload = _payload()
    payload["forced_destinaton_tier"] = "CLOUD"

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 422
    assert "forced_destinaton_tier" in response.text


def test_invalid_forced_destination_tier_is_rejected() -> None:
    payload = _payload()
    payload["forced_destination_tier"] = "MOON"

    assert client.post("/api/config/generate", json=payload).status_code == 422


def test_unknown_load_pattern_request_is_rejected() -> None:
    payload = _payload()
    payload["load_pattern"] = "bursty"

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 422
    assert "bursty" in response.text


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("topology", "X"),
        ("execution_mode", "training"),
        ("link_strategy", "ring"),
        ("placement_strategy", "hub"),
    ],
)
def test_unknown_enumerated_request_values_are_rejected(field: str, value: str) -> None:
    payload = _payload()
    payload[field] = value

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 422
    assert field in response.text


def test_unresolvable_configuration_is_a_client_error() -> None:
    payload = _payload()
    payload["server_count"] = 900

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 400
    assert "access points" in response.json()["detail"]
