from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, patch

from main import ConfigRequest, TargetCheckRequest, app

client = TestClient(app)


def _trace(group: str, *, scale: float = 1.0) -> dict:
    return {
        "mode": "EMPIRICAL_TRACE",
        "updateIntervalSeconds": 30,
        "replayMode": "LOOP",
        "offsetStrategy": "SEEDED",
        "fixedOffset": 0,
        "correlationGroup": group,
        "latencySamplesSeconds": [value * scale for value in (0.001, 0.002, 0.004)],
        "bandwidthSamplesMbps": [value / scale for value in (1000, 800, 500)],
        "source": {
            "kind": "MEASURED",
            "label": f"{group} paired path measurements",
            "version": "2026-08-v1",
            "uri": "https://example.test/network.csv",
            "sha256": "a" * 64,
            "observationStart": "2026-08-01T00:00:00Z",
            "observationEnd": "2026-08-01T01:00:00Z",
            "method": "ICMP RTT/2 paired with iperf3 receiver throughput",
            "sourceLocation": "device-side probe",
            "targetLocation": "service endpoint",
        },
    }


def _payload() -> dict:
    return {
        "topology": "C",
        "server_count": 4,
        "heterogeneous": False,
        "orchestration": "EDGE_AND_CLOUD",
        "seed": 17,
        "map_length": 900,
        "map_width": 1200,
        "coverage_radius": 48,
        "cloud_config": {
            "count": 2,
            "cores": 64,
            "mips": 50000,
            "ram": 262144,
            "storage": 10000000,
            "idleConsumption": 400,
            "maxConsumption": 900,
            "priceAction": 0.5,
        },
        "decision_config": {"policy": "CARBON_FIRST"},
        "slo_config": {
            "enforceDeadline": True,
            "completionSafetyMargin": 1.15,
            "maxPaymentPerTask": 0.001,
            "maxCarbonPerTaskGco2": 0.05,
            "minSuccessRate": 0.99,
            "maxOperationalCarbonRateGco2PerHour": 250.0,
        },
        "carbon_config": {
            "enabled": True,
            "deviceIntensityGco2PerKWh": 120.0,
            "edgeIntensityGco2PerKWh": 80.0,
            "defaultCloudIntensityGco2PerKWh": 200.0,
            "sourceLabel": "Fixed 2025 location-based sensitivity case",
        },
        "placement": {
            "coordinateSystem": "cartesian_meters",
            "devices": {
                "mode": "weighted_zones",
                "zones": [
                    {
                        "id": "campus-devices",
                        "name": "Campus devices",
                        "x": 300,
                        "y": 300,
                        "radius": 120,
                        "weight": 1,
                    }
                ],
            },
            "edgeSites": [
                {
                    "id": "campus-edge",
                    "name": "Campus Edge",
                    "tier": "LOCAL_EDGE",
                    "x": 300,
                    "y": 300,
                    "serverCount": 3,
                    "accessLatency": 0.002,
                    "accessBandwidth": 1000,
                },
                {
                    "id": "metro-edge",
                    "name": "Metro Edge",
                    "tier": "REGIONAL_EDGE",
                    "x": 900,
                    "y": 600,
                    "serverCount": 1,
                    "accessLatency": 0.012,
                    "accessBandwidth": 500,
                },
            ],
            "cloudRegions": [
                {
                    "id": "eu-cloud",
                    "name": "EU Cloud",
                    "serverCount": 2,
                    "accessLatency": 0.04,
                    "accessBandwidth": 100,
                    "gatewaySiteId": "metro-edge",
                    "carbonIntensityGco2PerKWh": 42.0,
                    "priceAction": 0.25,
                }
            ],
        },
    }


def test_experiment_identity_is_trimmed_bounded_and_optional() -> None:
    request = ConfigRequest(
        topology="C",
        server_count=4,
        experiment_name="  Figure   4 baseline  ",
        campaign_name="  camera-ready   study ",
    )

    assert request.experiment_name == "Figure 4 baseline"
    assert request.campaign_name == "camera-ready study"

    blank = ConfigRequest(topology="C", server_count=4, experiment_name="   ")
    assert blank.experiment_name is None

    too_long = _payload()
    too_long["experiment_name"] = "x" * 121
    response = client.post("/api/config/generate", json=too_long)
    assert response.status_code == 422
    assert "at most 120 characters" in response.text


def test_blank_optional_runtime_digests_are_treated_as_absent() -> None:
    payload = {
        "topology": "C",
        "server_count": 2,
        "container_digest": "",
        "apptainer_sif_sha256": "   ",
        "expected_config_sha256": "",
    }

    request = ConfigRequest(**payload)
    response = client.post("/api/config/generate", json=payload)
    target = TargetCheckRequest(
        container_digest="   ",
        apptainer_sif_sha256="",
    )

    assert request.container_digest is None
    assert request.apptainer_sif_sha256 is None
    assert request.expected_config_sha256 is None
    assert target.container_digest is None
    assert target.apptainer_sif_sha256 is None
    assert response.status_code == 200, response.text


def test_malformed_optional_runtime_digests_still_fail_closed() -> None:
    response = client.post(
        "/api/config/generate",
        json={
            "topology": "C",
            "server_count": 2,
            "container_digest": "sha256:not-a-digest",
        },
    )

    assert response.status_code == 422
    assert "container_digest" in response.text


def test_deployment_is_resolved_into_engine_nodes_and_links() -> None:
    response = client.post("/api/config/generate", json=_payload())

    assert response.status_code == 200
    config = response.json()["config"]
    nodes = config["infrastructure"]["nodes"]
    links = config["infrastructure"]["links"]

    campus = [node for node in nodes if node.get("siteId") == "campus-edge"]
    metro = [node for node in nodes if node.get("siteId") == "metro-edge"]
    cloud = [node for node in nodes if node.get("regionId") == "eu-cloud"]
    assert len(campus) == 3
    assert all(node["tier"] == "LOCAL_EDGE" and node["isPeripheral"] for node in campus)
    assert len(metro) == 1
    assert metro[0]["tier"] == "REGIONAL_EDGE"
    assert metro[0]["isPeripheral"] is False
    assert len(cloud) == 2
    assert all(node["type"] == "CLOUD" for node in cloud)
    assert all(node["carbonIntensityGco2PerKWh"] == 42.0 for node in cloud)
    assert all(node["priceAction"] == 0.25 for node in cloud)
    assert config["decision"]["policy"] == "CARBON_FIRST"
    assert config["slo"]["completionSafetyMargin"] == 1.15
    assert config["carbon"]["edgeIntensityGco2PerKWh"] == 80.0

    cloud_links = [link for link in links if link["type"] == "WAN"]
    assert len(cloud_links) == 2
    assert all(link["latency"] == 0.04 for link in cloud_links)
    assert all(link["bandwidth"] == 100 for link in cloud_links)
    metro_access = [link for link in links if link["source"] == metro[0]["id"]]
    assert any(
        link["type"] == "MAN" and link["latency"] == 0.012 and link["bandwidth"] == 500
        for link in metro_access
    )
    assert config["placement"] == _payload()["placement"]


def test_empirical_link_profiles_are_seeded_materialized_and_inherited() -> None:
    payload = _payload()
    payload["network_config"] = {
        "wifi": {"latency": 0.0025, "bandwidth": 1300, "variability": _trace("access")},
        "man": {
            "latency": 0.005,
            "bandwidth": 1000,
            "variability": _trace("regional", scale=2),
        },
        "wan": {
            "latency": 0.06,
            "bandwidth": 20,
            "variability": _trace("cloud", scale=20),
        },
    }

    first = client.post("/api/config/generate", json=payload)
    second = client.post("/api/config/generate", json=payload)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert (
        first.json()["evidence"]["config_sha256"]
        == second.json()["evidence"]["config_sha256"]
    )
    config = first.json()["config"]
    assert config["network"]["wifi"]["latency"] == 0.002
    assert config["network"]["wifi"]["bandwidth"] == 800
    assert config["network"]["wifi"]["variability"]["realizedOffset"] in {0, 1, 2}

    regional_links = [
        link
        for link in config["infrastructure"]["links"]
        if link["type"] == "MAN" and link.get("variability")
    ]
    cloud_links = [
        link for link in config["infrastructure"]["links"] if link["type"] == "WAN"
    ]
    assert regional_links
    assert all(
        link["latency"] == 0.004 and link["bandwidth"] == 400 for link in regional_links
    )
    assert all(
        link["variability"]["correlationGroup"] == "regional" for link in regional_links
    )
    assert cloud_links
    assert all(
        link["latency"] == 0.04 and link["bandwidth"] == 40 for link in cloud_links
    )
    assert len({link["variability"]["realizedOffset"] for link in cloud_links}) == 1


def test_directional_network_profiles_survive_resolution() -> None:
    payload = _payload()
    forward = _trace("access-forward")
    reverse = _trace("access-reverse", scale=2)
    forward["source"]["direction"] = "FORWARD"
    reverse["source"]["direction"] = "REVERSE"
    payload["network_config"] = {
        "wifi": {
            "latency": 0.004,
            "bandwidth": 500,
            "upVariability": forward,
            "downVariability": reverse,
        },
    }

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 200, response.text
    wifi = response.json()["config"]["network"]["wifi"]
    assert wifi["upVariability"]["source"]["direction"] == "FORWARD"
    assert wifi["downVariability"]["source"]["direction"] == "REVERSE"
    assert wifi["upVariability"]["realizedOffset"] in {0, 1, 2}
    assert wifi["downVariability"]["realizedOffset"] in {0, 1, 2}


def test_empirical_link_profile_rejects_unpaired_or_unprovenanced_data() -> None:
    payload = _payload()
    invalid = _trace("cloud")
    invalid["bandwidthSamplesMbps"] = [100]
    invalid["source"]["sha256"] = ""
    payload["network_config"] = {
        "wan": {"latency": 0.06, "bandwidth": 20, "variability": invalid},
    }

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 422
    assert "equal length" in response.text or "sha256" in response.text


def test_reviewed_configuration_sha_is_required_to_stay_current_at_queue_time() -> None:
    payload = _payload()
    generated = client.post("/api/config/generate", json=payload)
    assert generated.status_code == 200
    reviewed_sha = generated.json()["evidence"]["config_sha256"]

    payload["expected_config_sha256"] = reviewed_sha
    with patch(
        "main.queue_manager.enqueue_experiment", new_callable=AsyncMock
    ) as enqueue:
        enqueue.return_value = "reviewed-run"
        response = client.post("/api/queue", json=payload)

    assert response.status_code == 200
    assert response.json()["exp_id"] == "reviewed-run"
    queued_payload = enqueue.await_args.args[0]
    assert queued_payload["expected_config_sha256"] == reviewed_sha
    assert queued_payload["reviewed_config_sha256"] == reviewed_sha


def test_queue_rejects_a_configuration_changed_after_review() -> None:
    payload = _payload()
    payload["expected_config_sha256"] = "0" * 64

    with patch(
        "main.queue_manager.enqueue_experiment", new_callable=AsyncMock
    ) as enqueue:
        response = client.post("/api/queue", json=payload)

    assert response.status_code == 409
    assert "changed after review" in response.json()["detail"]
    enqueue.assert_not_awaited()


def test_preview_uses_the_same_named_site_coordinates() -> None:
    response = client.post("/api/config/preview", json=_payload())

    assert response.status_code == 200
    preview = response.json()["data"]
    campus = [node for node in preview["nodes"] if node.get("siteId") == "campus-edge"]
    metro = [node for node in preview["nodes"] if node.get("siteId") == "metro-edge"]
    assert len(campus) == 3
    assert len(metro) == 1
    assert metro[0]["tier"] == "REGIONAL_EDGE"
    assert preview["deviceZones"][0]["name"] == "Campus devices"
    assert preview["remoteRegions"][0]["accessLatency"] == 0.04


def test_site_server_count_mismatch_fails_before_resolution() -> None:
    payload = _payload()
    payload["placement"]["edgeSites"][0]["serverCount"] = 2

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 422
    assert "Edge site server counts must sum to server_count" in response.text


def test_zone_outside_map_fails_before_resolution() -> None:
    payload = _payload()
    payload["placement"]["devices"]["zones"][0]["x"] = 50

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 422
    assert "must fit inside the configured map" in response.text


def test_unknown_cloud_gateway_fails_before_resolution() -> None:
    payload = _payload()
    payload["placement"]["cloudRegions"][0]["gatewaySiteId"] = "missing-site"

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 422
    assert "references unknown gateway site" in response.text


def test_carbon_first_requires_enabled_carbon_accounting() -> None:
    payload = _payload()
    payload["carbon_config"]["enabled"] = False

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 422
    assert "CARBON_FIRST requires carbon accounting" in response.text


def test_invalid_cloud_region_carbon_or_price_is_rejected() -> None:
    payload = _payload()
    payload["placement"]["cloudRegions"][0]["priceAction"] = 1.1
    response = client.post("/api/config/generate", json=payload)
    assert response.status_code == 422

    payload = _payload()
    payload["placement"]["cloudRegions"][0]["carbonIntensityGco2PerKWh"] = -1
    response = client.post("/api/config/generate", json=payload)
    assert response.status_code == 422


def test_generated_placement_remains_supported_for_backward_compatibility() -> None:
    payload = _payload()
    payload["orchestration"] = "EDGE_ONLY"
    payload["placement"] = {
        "coordinateSystem": "cartesian_meters",
        "devices": {"mode": "uniform", "zones": []},
        "edgeSites": [],
        "cloudRegions": [],
    }

    response = client.post("/api/config/generate", json=payload)

    assert response.status_code == 200
    config = response.json()["config"]
    assert (
        sum(node["type"] == "SERVER" for node in config["infrastructure"]["nodes"]) == 4
    )
    assert config["placement"]["devices"]["mode"] == "uniform"
    assert all(link["latency"] == 0.005 for link in config["infrastructure"]["links"])
    assert all(link["bandwidth"] == 1000 for link in config["infrastructure"]["links"])


def test_live_api_schema_exposes_the_placement_contract() -> None:
    response = client.get("/api/config/schema")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert "placement" in body["schema"]["properties"]
    assert "--config" in body["resolved_config_note"]


def test_resolved_config_round_trips_through_conversion_without_location_loss() -> None:
    generated = client.post("/api/config/generate", json=_payload()).json()["config"]

    response = client.post("/api/config/convert", json={"config": generated})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert "cli_args" not in body
    assert body["config"]["placement"] == generated["placement"]
    assert body["legacy"]["placement"] == generated["placement"]


def test_unknown_pricing_model_is_rejected_with_422() -> None:
    for token in ("STANDARD_STACKELBERG", "LYAPUNOVV", "Stakelberg"):
        payload = {"topology": "C", "server_count": 2, "pricing_model": token}
        response = client.post("/api/config/generate", json=payload)
        assert response.status_code == 422, token
        assert "pricing model" in response.text, token


def test_accepted_pricing_models_are_canonicalized_in_config_request() -> None:
    for token, expected in (
        ("DDPG", "DDPG"),
        ("stackelberg", "Stackelberg"),
        ("Greedy", "Load-Proportional"),
        ("LYAPUNOV", "Lyapunov"),
        ("FIXED", "Fixed"),
    ):
        assert ConfigRequest(topology="C", server_count=2, pricing_model=token).pricing_model == expected
