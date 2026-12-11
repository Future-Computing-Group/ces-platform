import pytest
import json
import os
import sys

# Add services to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.config_adapter import (
    ConfigAdapter,
    SimConfig,
    ServerSpec,
    ApplicationConfig,
    TopologyNode,
)
from services.validation import validate_server_configs


@pytest.mark.parametrize("enabled", [True, False])
def test_network_model_survives_resolved_configuration(enabled):
    config = ConfigAdapter.from_dict(
        {"version": "1.0", "simulation": {"realisticNetworkModel": enabled}}
    )
    assert (
        json.loads(ConfigAdapter.to_json_for_java(config))["simulation"][
            "realisticNetworkModel"
        ]
        is enabled
    )
    legacy = ConfigAdapter.from_dict({"realistic_network_model": enabled})
    assert legacy.simulation.realisticNetworkModel is enabled


@pytest.mark.parametrize("invalid", ["false", 0, 1, None])
def test_network_model_requires_boolean(invalid):
    with pytest.raises(ValueError, match="realisticNetworkModel"):
        ConfigAdapter.from_dict(
            {"version": "1.0", "simulation": {"realisticNetworkModel": invalid}}
        )


@pytest.mark.parametrize("infrastructure", [None, {"serverCount": 2}])
def test_json_topology_follows_the_declared_orchestration_algorithm(infrastructure):
    data = {
        "version": "1.0",
        "simulation": {},
        "orchestration": {"architectures": ["EDGE_ONLY"], "algorithms": ["HYBRID"]},
    }
    if infrastructure is not None:
        data["infrastructure"] = infrastructure
    config = ConfigAdapter.from_dict(data)
    java = json.loads(ConfigAdapter.to_json_for_java(config))
    assert java["infrastructure"]["topology"] == "H"
    assert java["orchestration"]["algorithms"] == ["HYBRID"]


def test_network_model_defaults_to_serialization():
    config = ConfigAdapter.from_dict({"version": "1.0", "simulation": {}})
    assert config.simulation.realisticNetworkModel is True


def test_network_step_survives_resolved_configuration():
    config = ConfigAdapter.from_dict(
        {"version": "1.0", "simulation": {"networkUpdateIntervalSeconds": 0.001}}
    )
    assert (
        json.loads(ConfigAdapter.to_json_for_java(config))["simulation"][
            "networkUpdateIntervalSeconds"
        ]
        == 0.001
    )


@pytest.mark.parametrize("invalid", [0, -1, float("nan"), float("inf")])
def test_invalid_network_step_fails_before_execution(invalid):
    with pytest.raises(ValueError, match="networkUpdateIntervalSeconds"):
        ConfigAdapter.from_dict(
            {"version": "1.0", "simulation": {"networkUpdateIntervalSeconds": invalid}}
        )


def test_task_drain_bound_survives_resolved_configuration():
    config = ConfigAdapter.from_dict(
        {"version": "1.0", "simulation": {"maxTaskDrainSeconds": 60.0}}
    )
    assert config.simulation.maxTaskDrainSeconds == 60.0
    assert (
        json.loads(ConfigAdapter.to_json_for_java(config))["simulation"][
            "maxTaskDrainSeconds"
        ]
        == 60.0
    )


@pytest.mark.parametrize("invalid", [-1, float("nan"), float("inf")])
def test_invalid_task_drain_bound_fails_before_execution(invalid):
    with pytest.raises(ValueError, match="maxTaskDrainSeconds"):
        ConfigAdapter.from_dict(
            {"version": "1.0", "simulation": {"maxTaskDrainSeconds": invalid}}
        )


def test_legacy_format_parsing():
    """Test parsing of legacy snake_case dictionary format."""
    legacy_data = {
        "topology": "C",
        "server_count": 25,
        "heterogeneous": True,
        "duration": 120,
        "seed": 123,
        "pricing_model": "DDPG",
        "action": "train",
        "map_length": 2000,
        "coverage_radius": 50,
        "hetero_configs": {
            "A": {"cores": 10, "mips": 1000, "ram": 1024, "storage": 10000, "count": 5}
        },
        "ddpg_config": {"learning_rate_actor": 0.005, "batch_size": 64},
    }

    config = ConfigAdapter.from_dict(legacy_data)

    assert config.infrastructure.topology == "C"
    assert config.infrastructure.serverCount == 25
    assert config.infrastructure.heterogeneous is True
    assert config.simulation.duration == 120
    assert config.simulation.seed == 123
    assert config.pricing.model == "DDPG"
    assert config.execution.mode == "train"
    assert config.map.length == 2000
    assert config.map.edgeDatacentersCoverage == 50
    assert "A" in config.infrastructure.serverClasses
    assert config.infrastructure.serverClasses["A"].cores == 10
    assert config.pricing.ddpg.learningRateActor == 0.005
    assert config.pricing.ddpg.batchSize == 64


def test_JSON_format_parsing():
    """Test parsing of new camelCase JSON JSON format."""
    JSON_data = {
        "version": "1.0",
        "simulation": {"duration": 90, "seed": 456, "parallelSimulation": True},
        "infrastructure": {
            "topology": "D",
            "serverCount": 10,
            "heterogeneous": False,
            "nodes": [{"id": "node1", "x": 100.0, "y": 200.0, "type": "SERVER"}],
        },
        "pricing": {"model": "Greedy", "greedy": {"highThreshold": 0.85}},
        "applications": [{"name": "Stream1", "poissonRate": 2.5, "taskLength": 3000}],
    }

    config = ConfigAdapter.from_dict(JSON_data)

    assert config.version == "1.0"
    assert config.simulation.duration == 90
    assert config.simulation.seed == 456
    assert config.simulation.parallelSimulation is True
    assert config.infrastructure.topology == "D"
    assert len(config.infrastructure.nodes) == 1
    assert config.infrastructure.nodes[0].id == "node1"
    assert config.pricing.model == "Load-Proportional"
    assert config.pricing.greedy.highThreshold == 0.85
    assert len(config.applications) == 1
    assert config.applications[0].name == "Stream1"
    assert config.applications[0].rate == 2.5


def test_task_trace_is_preserved_in_java_configuration():
    trace = {
        "schema": "ces-task-trace/v1",
        "traceId": "trace",
        "split": "pilot",
        "generatedAt": "2026-08-13T00:00:00Z",
        "seed": 1,
        "durationSeconds": 60.0,
        "deviceCount": 1,
        "tasksSha256": "a" * 64,
        "taskCount": 1,
        "generation": {
            "arrivalMode": "FIXED",
            "aggregateRatePerSecond": 1,
            "workload": "scalar",
            "scale": 1,
        },
        "tasks": [
            {
                "taskId": 1,
                "applicationId": 0,
                "application": "App1",
                "workload": "scalar",
                "scale": 1,
                "originDeviceIndex": 0,
                "arrivalSeconds": 0.5,
                "workUnits": 1000,
                "requestBytes": 100,
                "resultBytes": 10,
                "containerBytes": 0,
                "deadlineSeconds": 1,
                "expectedChecksum": "b" * 64,
            }
        ],
    }
    config = ConfigAdapter.from_dict({"version": "1.0", "taskTrace": trace})
    java = json.loads(ConfigAdapter.to_json_for_java(config))

    assert java["taskTrace"] == trace


def test_external_task_trace_provenance_is_preserved_in_java_configuration():
    trace = {
        "schema": "ces-task-trace/v2",
        "traceId": "external",
        "split": "holdout",
        "generatedAt": "2026-08-14T00:00:00Z",
        "seed": 1,
        "durationSeconds": 60.0,
        "deviceCount": 1,
        "tasksSha256": "a" * 64,
        "taskCount": 1,
        "generation": {
            "mode": "EXTERNAL_REPLAY",
            "adapter": "azure-functions-invocations-2021",
        },
        "source": {
            "datasetId": "azure",
            "version": "v1",
            "uri": "https://example.test",
            "license": "CC-BY-4.0",
            "rawSha256": "b" * 64,
            "observationStartSeconds": 0,
            "observationEndSeconds": 60,
        },
        "derivation": {
            "adapter": "azure-functions-invocations-2021",
            "adapterVersion": "v1",
            "physicalReplayCompatible": False,
            "sourceRowsRead": 1,
            "selectedRows": 1,
            "selectedRecordsSha256": "c" * 64,
            "selection": {
                "app": "app-a",
                "function": "func-a",
                "windowStartSeconds": 0,
                "windowEndSeconds": 60,
                "timestampBasis": "start = end - duration",
                "mappingMode": "ARRIVAL_AND_DURATION",
            },
            "fieldMapping": {},
            "assumptions": ["simulator only"],
        },
        "tasks": [
            {
                "taskId": 1,
                "applicationId": 0,
                "application": "App1",
                "workload": "scalar",
                "scale": 1,
                "originDeviceIndex": 0,
                "arrivalSeconds": 0.5,
                "workUnits": 1000,
                "requestBytes": 100,
                "resultBytes": 10,
                "containerBytes": 0,
                "deadlineSeconds": 1,
                "expectedChecksum": "d" * 64,
            }
        ],
    }
    config = ConfigAdapter.from_dict({"version": "1.0", "taskTrace": trace})
    java = json.loads(ConfigAdapter.to_json_for_java(config))

    assert java["taskTrace"] == trace

    import hashlib

    trace["tasksSha256"] = hashlib.sha256(
        json.dumps(
            trace["tasks"],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()
    document = {
        "version": "1.0",
        "simulation": {"duration": 1},
        "infrastructure": {"deviceCount": 1, "serverCount": 1},
        "applications": [{"type": "App1"}],
        "taskTrace": trace,
    }
    valid, message = ConfigAdapter.validate(document)
    assert valid, message

    document["taskTrace"]["derivation"]["selectedRows"] = None
    valid, message = ConfigAdapter.validate(document)
    assert not valid
    assert "row counts must be integers" in message


def test_task_trace_validation_checks_digest_and_resolved_dimensions():
    import hashlib

    tasks = [
        {
            "taskId": 1,
            "applicationId": 0,
            "application": "App1",
            "workload": "scalar",
            "scale": 1,
            "originDeviceIndex": 0,
            "arrivalSeconds": 0.5,
            "workUnits": 1000,
            "requestBytes": 100,
            "resultBytes": 10,
            "containerBytes": 0,
            "deadlineSeconds": 1,
            "expectedChecksum": "b" * 64,
        }
    ]
    digest = hashlib.sha256(
        json.dumps(
            tasks,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()
    trace = {
        "schema": "ces-task-trace/v1",
        "traceId": "validated",
        "split": "pilot",
        "generatedAt": "2026-08-13T00:00:00Z",
        "seed": 1,
        "durationSeconds": 60,
        "deviceCount": 1,
        "tasksSha256": digest,
        "taskCount": 1,
        "generation": {},
        "tasks": tasks,
    }
    config = {
        "version": "1.0",
        "simulation": {"duration": 1},
        "infrastructure": {"deviceCount": 1, "serverCount": 1},
        "applications": [{"type": "App1"}],
        "taskTrace": trace,
    }

    valid, message = ConfigAdapter.validate(config)
    assert valid, message

    config["taskTrace"]["tasksSha256"] = "a" * 64
    valid, message = ConfigAdapter.validate(config)
    assert not valid
    assert "does not match" in message


def test_evaluation_seed_is_explicit_and_defaults_to_common_offset():
    default_config = ConfigAdapter.from_dict({"seed": 42})
    default_json = json.loads(ConfigAdapter.to_json_for_java(default_config))
    assert default_json["simulation"]["evaluationSeed"] == 142
    assert ConfigAdapter.to_legacy_dict(default_config)["evaluation_seed"] == 142

    explicit_config = ConfigAdapter.from_dict({"seed": 42, "evaluation_seed": 900})
    explicit_json = json.loads(ConfigAdapter.to_json_for_java(explicit_config))
    assert explicit_json["simulation"]["evaluationSeed"] == 900


@pytest.mark.parametrize(
    "request_fields,valid",
    [
        ({}, False),
        ({"evaluation_seed": 191}, False),
        ({"evaluation_seed": 192}, True),
        ({"execution_mode": "train"}, True),
        ({"execution_mode": "eval"}, True),
        ({"pricing_model": "Lyapunov"}, True),
        ({"iterations": 100}, True),
    ],
)
def test_ddpg_evaluation_seed_must_lie_outside_training_seeds(request_fields, valid):
    # 150 training rounds use seeds 42..191; the default evaluation seed is 142.
    request = {
        "seed": 42,
        "iterations": 150,
        "execution_mode": "both",
        "pricing_model": "DDPG",
        **request_fields,
    }
    ok, message = ConfigAdapter.validate(request)
    assert ok is valid, message
    if not valid:
        assert "training seeds" in message


def test_device_classes_parsing():
    """Test parsing of edge device classes in JSON format."""
    data = {
        "version": "1.0",
        "simulation": {},
        "infrastructure": {
            "deviceClasses": {
                "smartphone": {
                    "mips": 6000,
                    "cores": 6,
                    "ram": 8000,
                    "percentage": 50,
                    "mobility": True,
                },
                "tablet": {
                    "mips": 3000,
                    "cores": 4,
                    "ram": 4000,
                    "percentage": 50,
                    "mobility": True,
                },
            }
        },
    }
    config = ConfigAdapter.from_dict(data)
    assert "smartphone" in config.infrastructure.deviceClasses
    assert config.infrastructure.deviceClasses["smartphone"].mips == 6000
    assert config.infrastructure.deviceClasses["tablet"].percentage == 50
    assert config.infrastructure.deviceClasses["tablet"].mobility is True


_SENSOR_CLASS = {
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


def test_frontend_device_classes_replace_defaults_in_java_json():
    """A custom device mix replaces the four default classes instead of joining them."""
    from fastapi.testclient import TestClient
    from main import app

    response = TestClient(app).post(
        "/api/config/generate",
        json={
            "topology": "C",
            "server_count": 6,
            "seed": 42,
            "device_classes": {"sensor": dict(_SENSOR_CLASS)},
        },
    )

    assert response.status_code == 200, response.text
    device_classes = response.json()["config"]["infrastructure"]["deviceClasses"]
    assert set(device_classes) == {"sensor"}
    assert device_classes["sensor"]["percentage"] == 100
    assert device_classes["sensor"]["mips"] == 1200


@pytest.mark.parametrize("key", ["device_classes", "deviceClasses"])
def test_legacy_device_classes_replace_defaults(key):
    config = ConfigAdapter.from_dict({key: {"sensor": dict(_SENSOR_CLASS)}})
    java = json.loads(ConfigAdapter.to_json_for_java(config))
    assert set(java["infrastructure"]["deviceClasses"]) == {"sensor"}


def test_json_device_classes_replace_defaults():
    config = ConfigAdapter.from_dict(
        {
            "version": "1.0",
            "simulation": {},
            "infrastructure": {"deviceClasses": {"sensor": dict(_SENSOR_CLASS)}},
        }
    )
    java = json.loads(ConfigAdapter.to_json_for_java(config))
    assert set(java["infrastructure"]["deviceClasses"]) == {"sensor"}


@pytest.mark.parametrize(
    "percentages",
    [[50, 40], [33.5, 66.5], [True, 99]],
    ids=["sum-not-100", "fractional", "boolean"],
)
@pytest.mark.parametrize("json_format", [False, True])
def test_device_class_percentages_must_be_integers_summing_to_100(
    percentages, json_format
):
    classes = {
        f"class{i}": {**_SENSOR_CLASS, "percentage": pct}
        for i, pct in enumerate(percentages)
    }
    data = (
        {"version": "1.0", "simulation": {}, "infrastructure": {"deviceClasses": classes}}
        if json_format
        else {"device_classes": classes}
    )
    with pytest.raises(ValueError, match="device class percentage"):
        ConfigAdapter.from_dict(data)


def test_integral_float_device_class_percentages_are_emitted_as_integers():
    classes = {
        "a": {**_SENSOR_CLASS, "percentage": 30.0},
        "b": {**_SENSOR_CLASS, "percentage": 70.0},
    }
    java = json.loads(
        ConfigAdapter.to_json_for_java(ConfigAdapter.from_dict({"device_classes": classes}))
    )
    assert [c["percentage"] for c in java["infrastructure"]["deviceClasses"].values()] == [30, 70]
    assert all(
        type(c["percentage"]) is int
        for c in java["infrastructure"]["deviceClasses"].values()
    )


@pytest.mark.parametrize("heterogeneous", [False, True])
def test_50_server_reference_profile_has_exact_six_million_mips(heterogeneous):
    config = ConfigAdapter.from_dict(
        {
            "server_count": 50,
            "heterogeneous": heterogeneous,
        }
    )

    total_mips = sum(
        spec.count * spec.cores * spec.mips
        for spec in config.infrastructure.serverClasses.values()
    )
    assert total_mips == pytest.approx(6_000_000.0, abs=1e-6)


def test_fractional_mips_survives_custom_server_validation_and_serialization():
    homogeneous = {
        "cores": 9,
        "mips": 13333.333333333334,
        "ram": 32000,
        "storage": 512000,
        "idleConsumption": 66,
        "maxConsumption": 129,
    }
    valid, error = validate_server_configs(
        server_count=50,
        heterogeneous=False,
        homo_config=homogeneous,
    )
    assert valid, error

    config = ConfigAdapter.from_dict(
        {
            "server_count": 50,
            "heterogeneous": False,
            "homo_config": homogeneous,
        }
    )
    java_json = json.loads(ConfigAdapter.to_json_for_java(config))
    assert java_json["infrastructure"]["serverClasses"]["baseline"][
        "mips"
    ] == pytest.approx(13333.333333333334)


def test_resolved_json_drops_legacy_settings_paths():
    config = ConfigAdapter.from_dict(
        {
            "version": "1.0",
            "simulation": {},
            "infrastructure": {},
            "paths": {
                "settingsFolder": "/legacy/settings/",
                "baseProperties": "/legacy/simulation_parameters.properties",
                "outputFolder": "/run/output/",
                "modelFolder": "/run/models/",
            },
        }
    )

    assert json.loads(ConfigAdapter.to_json_for_java(config))["paths"] == {
        "outputFolder": "/run/output/",
        "modelFolder": "/run/models/",
    }


def test_java_json_generation():
    """Test generation of JSON for Java engine."""
    config = SimConfig()
    config.infrastructure.serverCount = 15
    config.infrastructure.nodes = [TopologyNode(id="s1", x=10, y=20, type="SERVER")]

    json_str = ConfigAdapter.to_json_for_java(config)

    data = json.loads(json_str)

    assert data["infrastructure"]["serverCount"] == 15
    assert len(data["infrastructure"]["nodes"]) == 1
    assert data["infrastructure"]["nodes"][0]["id"] == "s1"


def test_decision_slo_and_carbon_round_trip_to_java_and_legacy_contracts():
    config = ConfigAdapter.from_dict(
        {
            "topology": "C",
            "server_count": 4,
            "decision_config": {"policy": "ENERGY_FIRST"},
            "slo_config": {
                "completionSafetyMargin": 1.2,
                "minSuccessRate": 0.98,
                "maxPaymentPerTask": 0.01,
            },
            "carbon_config": {
                "enabled": True,
                "deviceIntensityGco2PerKWh": 100,
                "edgeIntensityGco2PerKWh": 75,
                "defaultCloudIntensityGco2PerKWh": 150,
                "sourceLabel": "fixed test fixture",
            },
        }
    )

    java = json.loads(ConfigAdapter.to_json_for_java(config))
    legacy = ConfigAdapter.to_legacy_dict(config)
    assert java["decision"]["policy"] == "ENERGY_FIRST"
    assert java["slo"]["completionSafetyMargin"] == 1.2
    assert java["carbon"]["edgeIntensityGco2PerKWh"] == 75
    assert legacy["decision_config"] == java["decision"]
    assert legacy["slo_config"] == java["slo"]
    assert legacy["carbon_config"] == java["carbon"]


def test_fixed_pricing_round_trip_and_cli():
    config = ConfigAdapter.from_dict(
        {
            "topology": "C",
            "server_count": 20,
            "device_count": 100,
            "duration": 10,
            "pricing_model": "fixed-price",
            "fixed_price": 0.37,
        }
    )

    assert config.pricing.model == "Fixed"
    assert config.pricing.fixed.price == 0.37
    java_config = json.loads(ConfigAdapter.to_json_for_java(config))
    assert java_config["pricing"]["model"] == "Fixed"
    assert java_config["pricing"]["fixed"]["price"] == 0.37


def test_fixed_pricing_validation_rejects_out_of_range_price():
    valid, message = ConfigAdapter.validate(
        {
            "topology": "C",
            "server_count": 20,
            "device_count": 100,
            "duration": 10,
            "pricing_model": "Fixed",
            "fixed_price": 1.1,
        }
    )
    assert valid is False
    assert "[0, 1]" in message


def test_continuum_architecture_materializes_cloud_and_algorithm():
    config = ConfigAdapter.from_dict(
        {
            "topology": "H",
            "server_count": 20,
            "device_count": 100,
            "duration": 10,
            "orchestration": "CLOUD_EDGE",
        }
    )

    assert config.orchestration["architectures"] == ["EDGE_AND_CLOUD"]
    assert config.orchestration["algorithms"] == ["HYBRID"]
    assert config.orchestration["enabled"] is True
    assert config.orchestration["deployment"] == "EDGE"
    assert config.infrastructure.cloud.count == 1
    java_config = json.loads(ConfigAdapter.to_json_for_java(config))
    assert java_config["infrastructure"]["cloud"]["count"] == 1
    assert java_config["orchestration"]["architectures"] == ["EDGE_AND_CLOUD"]


def test_cloud_validation_rejects_invalid_power_range():
    valid, message = ConfigAdapter.validate(
        {
            "topology": "C",
            "server_count": 20,
            "device_count": 100,
            "duration": 10,
            "orchestration": "EDGE_AND_CLOUD",
            "cloud_config": {
                "count": 1,
                "idleConsumption": 900.0,
                "maxConsumption": 400.0,
            },
        }
    )

    assert valid is False
    assert "maxConsumption" in message


def test_cloud_validation_rejects_out_of_range_price():
    valid, message = ConfigAdapter.validate(
        {
            "topology": "C",
            "server_count": 20,
            "device_count": 100,
            "duration": 10,
            "orchestration": "EDGE_AND_CLOUD",
            "cloud_config": {"count": 1, "priceAction": 1.1},
        }
    )

    assert valid is False
    assert "priceAction" in message


def test_cloud_validation_rejects_obsolete_price_per_mi_name():
    valid, message = ConfigAdapter.validate(
        {
            "topology": "C",
            "server_count": 20,
            "device_count": 100,
            "duration": 10,
            "orchestration": "EDGE_AND_CLOUD",
            "cloud_config": {"count": 1, "pricePerMi": 0.5},
        }
    )

    assert valid is False
    assert "pricePerMi" in message


def test_economics_round_trip_to_java_config():
    config = ConfigAdapter.from_dict(
        {
            "topology": "C",
            "server_count": 20,
            "device_count": 100,
            "duration": 10,
            "economics_config": {
                "currencyCode": "EUR",
                "electricityPricePerKWh": 0.31,
                "powerUsageEffectiveness": 1.15,
                "maxTariffPerGi": 0.000008,
                "referencePriceAction": 0.4,
                "ingressCostPerGb": 0.002,
                "egressCostPerGb": 0.02,
                "slaPenaltyFraction": 0.25,
                "edgeInfrastructureCostPerServerHour": 0.04,
                "cloudInfrastructureCostPerServerHour": 1.5,
                "pricingIntervalSeconds": 10.0,
            },
        }
    )

    java_config = json.loads(ConfigAdapter.to_json_for_java(config))
    assert java_config["economics"]["currencyCode"] == "EUR"
    assert java_config["economics"]["electricityPricePerKWh"] == pytest.approx(0.31)
    assert java_config["economics"]["pricingIntervalSeconds"] == pytest.approx(10.0)


@pytest.mark.parametrize(
    ("overrides", "expected_message"),
    [
        ({"powerUsageEffectiveness": 0.99}, "powerUsageEffectiveness"),
        ({"maxTariffPerGi": 0.0}, "maxTariffPerGi"),
        ({"slaPenaltyFraction": 1.1}, "slaPenaltyFraction"),
        ({"pricingIntervalSeconds": 0.0}, "pricingIntervalSeconds"),
    ],
)
def test_economics_validation_rejects_invalid_parameters(overrides, expected_message):
    valid, message = ConfigAdapter.validate(
        {
            "topology": "C",
            "server_count": 20,
            "device_count": 100,
            "duration": 10,
            "economics_config": overrides,
        }
    )

    assert valid is False
    assert expected_message in message


def test_economics_validation_rejects_unknown_parameter_name():
    valid, message = ConfigAdapter.validate(
        {
            "topology": "C",
            "server_count": 20,
            "device_count": 100,
            "duration": 10,
            "economics_config": {"electricityPricePerKW": 0.2},
        }
    )

    assert valid is False
    assert "electricityPricePerKW" in message


def test_validation_logic():
    """Test configuration validation rules."""
    # Valid config
    valid_data = {
        "topology": "C",
        "server_count": 10,
        "device_count": 500,
        "duration": 60,
        "pricing_model": "DDPG",
    }
    is_valid, msg = ConfigAdapter.validate(valid_data)
    assert is_valid is True

    # Invalid duration
    invalid_duration = {**valid_data, "duration": 0}
    is_valid, msg = ConfigAdapter.validate(invalid_duration)
    assert is_valid is False
    assert "Duration" in msg

    # Invalid server count
    invalid_servers = {**valid_data, "server_count": -1}
    is_valid, msg = ConfigAdapter.validate(invalid_servers)
    assert is_valid is False
    assert "Server count" in msg

    # Invalid pricing model
    invalid_pricing = {**valid_data, "pricing_model": "MAGIC_COINS"}
    is_valid, msg = ConfigAdapter.validate(invalid_pricing)
    assert is_valid is False
    assert "pricing model" in msg

    # Standard Stackelberg has no agent of its own and is not a valid model
    no_agent_pricing = {**valid_data, "pricing_model": "STANDARD_STACKELBERG"}
    is_valid, msg = ConfigAdapter.validate(no_agent_pricing)
    assert is_valid is False
    assert "pricing model" in msg


def test_ddpg_validation_defaults_match_java_baseline():
    """Validation defaults should not drift from the Java/config-adapter DDPG baseline."""
    from services.validation import DdpgConfigValidated

    cfg = DdpgConfigValidated()

    assert cfg.randomDecisionSteps == 0
    assert cfg.replayBufferSize == 2000
    assert cfg.batchSize == 128
    assert cfg.discountFactor == 0.99
    assert cfg.learningRateActor == 0.001
    assert cfg.learningRateCritic == 0.001
    assert cfg.tau == 0.005
    assert cfg.modelUpdates == 1
    assert cfg.noiseSD == 0.5
    assert cfg.noiseDecay == 0.000001


def test_to_legacy_dict():
    """Test conversion back to legacy dict format."""
    config = SimConfig()
    config.infrastructure.topology = "C"
    config.simulation.duration = 45
    config.pricing.greedy.lowThreshold = 0.25

    legacy = ConfigAdapter.to_legacy_dict(config)

    assert legacy["topology"] == "C"
    assert legacy["duration"] == 45
    assert legacy["greedy_config"]["lowThreshold"] == 0.25


def test_legacy_load_pattern_is_materialized_for_java():
    """Named load patterns should produce concrete multipliers/intervals."""
    data = {
        "topology": "C",
        "server_count": 20,
        "duration": 60,
        "load_pattern": "burst",
    }
    config = ConfigAdapter.from_dict(data)
    assert config.loadPattern.pattern == "burst"
    assert len(config.loadPattern.multipliers) == len(config.loadPattern.intervals)
    assert len(config.loadPattern.multipliers) > 0
    assert any(m > 1.0 for m in config.loadPattern.multipliers)


@pytest.mark.parametrize(
    "pattern,expect_spike",
    [
        ("steady", False),
        ("ramp_up", False),
        ("burst", True),
    ],
)
def test_legacy_named_patterns_materialize_to_explicit_series(pattern, expect_spike):
    """Legacy named patterns must be materialized before Java config generation."""
    data = {
        "topology": "C",
        "server_count": 20,
        "duration": 60,
        "load_pattern": pattern,
    }
    config = ConfigAdapter.from_dict(data)
    java_json = json.loads(ConfigAdapter.to_json_for_java(config))

    assert "loadPattern" in java_json
    lp = java_json["loadPattern"]
    assert lp["pattern"] == pattern
    assert len(lp["multipliers"]) == len(lp["intervals"])
    assert len(lp["multipliers"]) > 0
    assert sum(lp["intervals"]) == pytest.approx(60 * 60, rel=1e-6)
    if expect_spike:
        assert any(float(m) > 1.0 for m in lp["multipliers"])
    else:
        assert all(float(m) <= 1.0 for m in lp["multipliers"])


def test_legacy_iterations_default_is_one():
    """Missing iterations should default to one run."""
    data = {
        "topology": "C",
        "server_count": 20,
    }
    config = ConfigAdapter.from_dict(data)
    assert config.execution.iterations == 1


def test_legacy_runtime_and_extended_network_parsing():
    """Legacy payload should preserve runtime controls and all network link types."""
    data = {
        "topology": "C",
        "server_count": 20,
        "duration": 30,
        "parallel_simulation": True,
        "update_interval": 2.5,
        "sim_batch_size": 256,
        "wait_for_all_tasks": False,
        "network_config": {
            "wan": {"bandwidth": 22, "latency": 0.07},
            "man": {"bandwidth": 900, "latency": 0.009},
            "wifi": {"bandwidth": 1400, "latency": 0.003},
            "cellular": {"bandwidth": 120, "latency": 0.04},
            "ethernet": {"bandwidth": 1100, "latency": 0.004},
        },
    }
    config = ConfigAdapter.from_dict(data)

    assert config.simulation.parallelSimulation is True
    assert config.simulation.updateInterval == 2.5
    assert config.simulation.batchSize == 256
    assert config.simulation.waitForAllTasks is False

    assert set(config.network.keys()) == {"wan", "man", "wifi", "cellular", "ethernet"}
    assert config.network["man"].bandwidth == 900
    assert config.network["ethernet"].latency == 0.004


def test_legacy_network_partial_override_preserves_defaults():
    """Partial network_config payloads should only override provided link types."""
    data = {
        "topology": "C",
        "server_count": 20,
        "network_config": {
            "wan": {"bandwidth": 30, "latency": 0.05},
        },
    }
    config = ConfigAdapter.from_dict(data)
    assert set(config.network.keys()) == {"wan", "man", "wifi", "cellular", "ethernet"}
    assert config.network["wan"].bandwidth == 30
    assert config.network["man"].bandwidth == 1000
    assert config.network["ethernet"].bandwidth == 1000


class TestPricingModelPreservation:
    """
    Tests that pricing model is correctly preserved through the full
    JSON generation pipeline (from_dict -> to_json_for_java).

    These tests directly address the root cause of the simulation freeze:
    the pricing model being silently overwritten to DDPG.
    """

    def test_greedy_model_in_java_json(self):
        """Load-Proportional must be serialized as legacy Greedy for Java compatibility."""
        data = {
            "topology": "C",
            "server_count": 20,
            "pricing_model": "Greedy",
            "greedy_config": {"highThreshold": 0.8, "lowThreshold": 0.2},
        }
        config = ConfigAdapter.from_dict(data)
        assert config.pricing.model == "Load-Proportional"

        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        assert (
            java_json["pricing"]["model"] == "Greedy"
        ), f"CRITICAL: Java compatibility token was changed to {java_json['pricing']['model']}!"
        assert java_json["pricing"]["greedy"]["highThreshold"] == 0.8
        assert java_json["pricing"]["greedy"]["lowThreshold"] == 0.2

    def test_greedy_price_bounds_reach_java_json(self) -> None:
        """The Load-Proportional price range is configurable; the minimum defaults to 0.30."""
        data = {
            "topology": "C",
            "server_count": 20,
            "pricing_model": "Greedy",
            "greedy_config": {"minimumPrice": 0.0, "maximumPrice": 0.9},
        }
        java_json = json.loads(ConfigAdapter.to_json_for_java(ConfigAdapter.from_dict(data)))
        assert java_json["pricing"]["greedy"]["minimumPrice"] == 0.0
        assert java_json["pricing"]["greedy"]["maximumPrice"] == 0.9

        data["greedy_config"] = {"lowThreshold": 0.2}
        java_json = json.loads(ConfigAdapter.to_json_for_java(ConfigAdapter.from_dict(data)))
        assert java_json["pricing"]["greedy"]["minimumPrice"] == 0.30
        assert java_json["pricing"]["greedy"]["maximumPrice"] == 1.0

        nested = ConfigAdapter.from_dict(
            {"version": "1.0", "simulation": {}, "pricing": {"model": "Greedy", "greedy": {"minimumPrice": 0.1}}}
        )
        assert nested.pricing.greedy.minimumPrice == 0.1
        assert ConfigAdapter.to_legacy_dict(nested)["greedy_config"]["minimumPrice"] == 0.1

    def test_lyapunov_model_in_java_json(self):
        """Lyapunov pricing model must appear in Java JSON output."""
        data = {
            "topology": "C",
            "server_count": 20,
            "pricing_model": "Lyapunov",
            "lyapunov_config": {"v": 25.0},
        }
        config = ConfigAdapter.from_dict(data)
        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        assert java_json["pricing"]["model"] == "Lyapunov"
        assert java_json["pricing"]["lyapunov"]["v"] == 25.0

    def test_stackelberg_model_in_java_json(self):
        """Stackelberg pricing model must appear in Java JSON output."""
        data = {
            "topology": "C",
            "server_count": 20,
            "pricing_model": "Stackelberg",
            "stackelberg_config": {"gamma": 2.5},
        }
        config = ConfigAdapter.from_dict(data)
        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        assert java_json["pricing"]["model"] == "Stackelberg"
        assert java_json["pricing"]["stackelberg"]["gamma"] == 2.5

    def test_stackelberg_default_gamma_is_explicit_in_java_json(self):
        """Default Stackelberg gamma must be explicit so runs are reproducible."""
        data = {
            "topology": "C",
            "server_count": 20,
            "pricing_model": "Stackelberg",
        }
        config = ConfigAdapter.from_dict(data)
        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        assert java_json["pricing"]["stackelberg"]["gamma"] == 1.0

    def test_ddpg_model_in_java_json(self):
        """DDPG pricing model must appear in Java JSON output."""
        data = {
            "topology": "C",
            "server_count": 20,
            "pricing_model": "DDPG",
            "ddpg_config": {"learningRateActor": 0.005},
        }
        config = ConfigAdapter.from_dict(data)
        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        assert java_json["pricing"]["model"] == "DDPG"
        assert java_json["pricing"]["ddpg"]["learningRateActor"] == 0.005

    def test_json_format_greedy_roundtrip(self):
        """Load-Proportional config in JSON format must survive round-trip."""
        data = {
            "version": "1.0",
            "simulation": {"duration": 60, "seed": 42},
            "infrastructure": {"topology": "C", "serverCount": 20},
            "pricing": {
                "model": "Load-Proportional",
                "greedy": {"lowThreshold": 0.25, "highThreshold": 0.85},
            },
        }
        config = ConfigAdapter.from_dict(data)
        assert config.pricing.model == "Load-Proportional"
        assert config.pricing.greedy.lowThreshold == 0.25
        assert config.pricing.greedy.highThreshold == 0.85

        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        assert java_json["pricing"]["model"] == "Greedy"
        assert java_json["pricing"]["greedy"]["lowThreshold"] == 0.25
        assert java_json["pricing"]["greedy"]["highThreshold"] == 0.85


class TestLoadProportionalConfigCompleteness:
    """Tests ensuring Load-Proportional config always has both thresholds."""

    def test_greedy_defaults_have_both_thresholds(self):
        """Default LoadProportionalConfig must have both low and high thresholds."""
        from services.config_adapter import GreedyConfig

        gc = GreedyConfig()
        assert hasattr(gc, "lowThreshold")
        assert hasattr(gc, "highThreshold")
        assert 0 < gc.lowThreshold < gc.highThreshold <= 1.0

    def test_java_json_always_has_greedy_thresholds(self):
        """Java JSON output must always include both greedy thresholds."""
        config = SimConfig()
        config.pricing.model = "Load-Proportional"
        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        greedy = java_json["pricing"]["greedy"]
        assert "lowThreshold" in greedy
        assert "highThreshold" in greedy

    def test_legacy_greedy_config_parsing(self):
        """Legacy format with greedy_config must parse both thresholds."""
        data = {
            "pricing_model": "Greedy",
            "greedy_config": {"highThreshold": 0.9, "lowThreshold": 0.1},
        }
        config = ConfigAdapter.from_dict(data)
        assert config.pricing.greedy.highThreshold == 0.9
        assert config.pricing.greedy.lowThreshold == 0.1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_resource_profile_and_v3_trace_survive_adapter():
    from pathlib import Path
    source = json.loads((Path(__file__).parent / "fixtures" / "resource_trace_config.json").read_text())
    trace = source["taskTrace"]
    source['infrastructure']['serverClasses']['edge']['cpuSharing'] = {'workers':2,'cpuCapacity':1}
    config = ConfigAdapter.from_dict(source)
    result = json.loads(ConfigAdapter.to_json_for_java(config))
    assert result["taskTrace"] == trace
    assert result["infrastructure"]["serverClasses"]["edge"]["cpuSharing"] == {
        "workers": 2,
        "cpuCapacity": 1,
    }


@pytest.mark.parametrize(
    "profile",
    [
        {"workers": True, "cpuCapacity": 1},
        {"workers": 0, "cpuCapacity": 1},
        {"workers": 2, "cpuCapacity": 0},
        {"workers": 2, "cpuCapacity": float("nan")},
        {"workers": 2, "cpuCapacity": 3},
    ],
)
def test_invalid_cpu_profile_rejected(profile):
    with pytest.raises(ValueError):
        ServerSpec(cores=2, cpuSharing=profile)


NETWORK_ENERGY_KEYS = (
    "wanWhPerBit", "manWhPerBit", "ethernetWhPerBit",
    "wifiDeviceTransmissionWhPerBit", "wifiDeviceReceptionWhPerBit",
    "wifiAccessPointTransmissionWhPerBit", "wifiAccessPointReceptionWhPerBit",
    "cellularDeviceTransmissionWhPerBit", "cellularDeviceReceptionWhPerBit",
    "cellularBaseStationUplinkWhPerBit", "cellularBaseStationDownlinkWhPerBit",
)


def test_network_energy_is_recorded_as_explicit_zero_by_default():
    config = ConfigAdapter.from_dict({"version": "1.0", "simulation": {}})
    energy = json.loads(ConfigAdapter.to_json_for_java(config))["network"]["energy"]
    assert energy == {key: 0.0 for key in NETWORK_ENERGY_KEYS}


def test_network_energy_survives_resolved_configuration():
    config = ConfigAdapter.from_dict(
        {"version": "1.0", "simulation": {}, "network": {"energy": {"wanWhPerBit": 2e-9}}}
    )
    energy = json.loads(ConfigAdapter.to_json_for_java(config))["network"]["energy"]
    assert energy["wanWhPerBit"] == 2e-9
    assert all(energy[key] == 0.0 for key in NETWORK_ENERGY_KEYS if key != "wanWhPerBit")


@pytest.mark.parametrize(
    "energy",
    [{"wanWhPerBit": -1e-9}, {"wanWhPerBit": float("inf")}, {"wanWhPerBit": "high"}, {"wan": 1e-9}],
)
def test_invalid_network_energy_fails_before_execution(energy):
    with pytest.raises(ValueError, match="network.energy"):
        ConfigAdapter.from_dict(
            {"version": "1.0", "simulation": {}, "network": {"energy": energy}}
        )


def test_topology_server_classes_must_cover_every_server_exactly():
    config = SimConfig()
    servers = [(0.0, 0.0), (10.0, 0.0)]
    with pytest.raises(ValueError, match="2 servers"):
        ConfigAdapter.from_topology_data(
            config, coords=servers, servers=servers, connections=[],
            server_classes=["A", "B", "C"],
        )


def test_forced_destination_tier_reaches_java_configuration():
    config = ConfigAdapter.from_dict({"forced_destination_tier": "CLOUD"})
    java = json.loads(ConfigAdapter.to_json_for_java(config))
    assert java["execution"]["forcedDestinationTier"] == "CLOUD"

    resolved = ConfigAdapter.from_dict(java)
    assert resolved.execution.forcedDestinationTier == "CLOUD"


def test_unknown_load_pattern_is_rejected():
    with pytest.raises(ValueError, match="bursty"):
        ConfigAdapter.from_dict({"load_pattern": "bursty"})


def test_named_load_pattern_is_materialised():
    config = ConfigAdapter.from_dict({"load_pattern": "Burst", "duration": 10})
    java = json.loads(ConfigAdapter.to_json_for_java(config))
    assert java["loadPattern"]["pattern"] == "burst"
    assert len(java["loadPattern"]["multipliers"]) == len(java["loadPattern"]["intervals"]) > 1
    assert sum(java["loadPattern"]["intervals"]) == pytest.approx(600)


def test_json_format_null_device_classes_keeps_defaults():
    config = ConfigAdapter.from_dict(
        {"version": "1.0", "simulation": {}, "infrastructure": {"deviceClasses": None}}
    )
    assert config.infrastructure.deviceClasses


def test_load_proportional_inverted_price_range_is_rejected():
    ok, message = ConfigAdapter.validate(
        {
            "pricing_model": "Load-Proportional",
            "greedy_config": {"minimumPrice": 0.8, "maximumPrice": 0.2},
        }
    )
    assert ok is False
    assert "minimumPrice" in message
