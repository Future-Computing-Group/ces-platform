import pytest

from services.configuration_resolver import resolve_configuration


def _request() -> dict:
    return {
        "topology": "H",
        "server_count": 3,
        "heterogeneous": True,
        "seed": 91,
        "map_width": 800,
        "map_length": 700,
        "coverage_radius": 50,
        "hetero_configs": {
            "fast": {
                "count": 2, "cores": 8, "mips": 8000, "ram": 16000,
                "storage": 100000, "idleConsumption": 50, "maxConsumption": 150,
            },
            "efficient": {
                "count": 1, "cores": 4, "mips": 4000, "ram": 8000,
                "storage": 50000, "idleConsumption": 20, "maxConsumption": 70,
            },
        },
        "placement": {
            "coordinateSystem": "cartesian_meters",
            "devices": {"mode": "uniform", "zones": []},
            "edgeSites": [
                {
                    "id": "local", "name": "Local", "tier": "LOCAL_EDGE",
                    "x": 250, "y": 250, "serverCount": 2,
                    "accessLatency": 0.002, "accessBandwidth": 1000,
                },
                {
                    "id": "regional", "name": "Regional", "tier": "REGIONAL_EDGE",
                    "x": 600, "y": 500, "serverCount": 1,
                    "accessLatency": 0.01, "accessBandwidth": 500,
                },
            ],
            "cloudRegions": [],
        },
    }


def test_resolution_is_deterministic_and_preserves_named_sites() -> None:
    first = resolve_configuration(_request())
    second = resolve_configuration(_request())

    assert first.sha256 == second.sha256
    assert first.canonical_json == second.canonical_json
    servers = [
        node for node in first.java_config["infrastructure"]["nodes"]
        if node["type"] == "SERVER"
    ]
    assert [node["siteId"] for node in servers].count("local") == 2
    assert [node["siteId"] for node in servers].count("regional") == 1
    assert sorted(node["serverClass"] for node in servers) == ["efficient", "fast", "fast"]


def test_review_hash_changes_when_a_scientific_parameter_changes() -> None:
    baseline = resolve_configuration(_request())
    changed = _request()
    changed["seed"] = 92

    assert resolve_configuration(changed).sha256 != baseline.sha256


def _provider_request(*, cloud: bool = False) -> dict:
    request = {
        "topology": "C",
        "server_count": 4,
        "heterogeneous": True,
        "device_count": 100,
        "seed": 73,
        "map_width": 800,
        "map_length": 700,
        "coverage_radius": 50,
        "hetero_configs": {
            "fast": {
                "count": 2, "cores": 8, "mips": 8000, "ram": 16000,
                "storage": 100000, "idleConsumption": 50, "maxConsumption": 150,
            },
            "efficient": {
                "count": 2, "cores": 4, "mips": 4000, "ram": 8000,
                "storage": 50000, "idleConsumption": 20, "maxConsumption": 70,
            },
        },
        "providers": [
            {
                "id": "provider-a", "name": "Provider A", "serverCount": 2,
                "controlTopology": "CENTRALIZED",
                "pricing": {
                    "model": "FIXED", "fixed": {"price": 0.4},
                    "greedy": {"lowThreshold": 0.3, "highThreshold": 0.7},
                },
            },
            {
                "id": "provider-b", "name": "Provider B", "serverCount": 2,
                "controlTopology": "DECENTRALIZED",
                "pricing": {
                    "model": "LOAD_PROPORTIONAL", "fixed": {"price": 0.4},
                    "greedy": {"lowThreshold": 0.3, "highThreshold": 0.7},
                },
            },
        ],
        "broker_config": {
            "enabled": True,
            "tieBreaking": "SEEDED_UNIFORM",
            "requireSymmetricInfrastructure": True,
            "allowLocalExecution": False,
        },
        "workload_calibration": {
            "mode": "TARGET_EDGE_UTILIZATION",
            "targetEdgeUtilization": 0.65,
        },
        "applications": [{
            "name": "workload", "rate": 1.0, "usagePercentage": 100,
            "latency": 0.5, "requestSizeMin": 100, "requestSizeMax": 1000,
            "resultRatioMin": 0.2, "resultRatioMax": 0.8, "taskLength": 2000,
        }],
        "orchestration": "EDGE_ONLY",
    }
    if cloud:
        request.update({
            "orchestration": "EDGE_AND_CLOUD",
            "cloud_config": {
                "count": 2, "cores": 64, "mips": 50000, "ram": 262144,
                "storage": 10000000, "idleConsumption": 400,
                "maxConsumption": 900, "priceAction": 0.5,
            },
            "placement": {
                "coordinateSystem": "cartesian_meters",
                "devices": {"mode": "uniform", "zones": []},
                "edgeSites": [{
                    "id": "edge", "name": "Edge", "tier": "LOCAL_EDGE",
                    "x": 300, "y": 300, "serverCount": 4,
                    "accessLatency": 0.005, "accessBandwidth": 1000,
                }],
                "cloudRegions": [
                    {
                        "id": "cloud-a", "name": "Cloud A", "providerId": "provider-a",
                        "serverCount": 1, "accessLatency": 0.06,
                        "accessBandwidth": 20, "gatewaySiteId": "edge",
                        "carbonIntensityGco2PerKWh": 120, "priceAction": 0.5,
                    },
                    {
                        "id": "cloud-b", "name": "Cloud B", "providerId": "provider-b",
                        "serverCount": 1, "accessLatency": 0.06,
                        "accessBandwidth": 20, "gatewaySiteId": "edge",
                        "carbonIntensityGco2PerKWh": 120, "priceAction": 0.5,
                    },
                ],
            },
        })
    return request


def test_two_provider_resolution_is_physically_paired_and_capacity_normalized() -> None:
    resolved = resolve_configuration(_provider_request())
    config = resolved.java_config
    servers = [node for node in config["infrastructure"]["nodes"] if node["type"] == "SERVER"]
    groups = {
        provider["id"]: [node for node in servers if node["providerId"] == provider["id"]]
        for provider in config["providers"]
    }

    assert len(groups["provider-a"]) == len(groups["provider-b"]) == 2
    physical = lambda node: (
        node["x"], node["y"], node["serverClass"],
        node.get("carbonIntensityGco2PerKWh"),
    )
    assert list(map(physical, groups["provider-a"])) == list(map(physical, groups["provider-b"]))
    assert sum(node["isHead"] for node in groups["provider-a"]) == 1
    assert all(node["isHead"] for node in groups["provider-b"])
    assert len({node["cluster"] for node in groups["provider-a"]}) == 1
    assert len({node["cluster"] for node in groups["provider-b"]}) == 2

    calibration = config["workloadCalibration"]
    assert calibration["edgeCapacityMiPerSecond"] == 160_000
    assert calibration["baseOfferedUtilization"] == 0.65
    assert calibration["peakOfferedUtilization"] == 0.65
    assert config["applications"][0]["rate"] == 0.52
    assert config["broker"]["allowLocalExecution"] is False

    node_ids = {node["id"] for node in config["infrastructure"]["nodes"]}
    adjacency = {node_id: set() for node_id in node_ids}
    for link in config["infrastructure"]["links"]:
        adjacency[link["source"]].add(link["target"])
        adjacency[link["target"]].add(link["source"])
    visited = set()
    pending = [next(iter(node_ids))]
    while pending:
        node_id = pending.pop()
        if node_id in visited:
            continue
        visited.add(node_id)
        pending.extend(adjacency[node_id] - visited)
    assert visited == node_ids


def test_provider_cloud_wan_paths_terminate_at_same_provider_gateway() -> None:
    config = resolve_configuration(_provider_request(cloud=True)).java_config
    nodes = {node["id"]: node for node in config["infrastructure"]["nodes"]}
    for cloud in (node for node in nodes.values() if node["type"] == "CLOUD"):
        links = [
            link for link in config["infrastructure"]["links"]
            if link["type"] == "WAN" and cloud["id"] in {link["source"], link["target"]}
        ]
        assert len(links) == 1
        gateway_id = next(
            endpoint for endpoint in (links[0]["source"], links[0]["target"])
            if endpoint != cloud["id"]
        )
        assert nodes[gateway_id]["providerId"] == cloud["providerId"]


def test_label_crossing_changes_factors_but_not_physical_provider_signatures() -> None:
    baseline_request = _provider_request()
    crossed_request = _provider_request()
    left = crossed_request["providers"][0]
    right = crossed_request["providers"][1]
    left["controlTopology"], right["controlTopology"] = (
        right["controlTopology"], left["controlTopology"]
    )
    left["pricing"], right["pricing"] = right["pricing"], left["pricing"]

    baseline = resolve_configuration(baseline_request).java_config
    crossed = resolve_configuration(crossed_request).java_config
    signature = lambda config: sorted(
        (
            node["providerId"], node["x"], node["y"], node["serverClass"],
            node.get("mips"), node.get("cores"),
        )
        for node in config["infrastructure"]["nodes"] if node["type"] == "SERVER"
    )
    assert signature(baseline) == signature(crossed)
    assert baseline["providers"] != crossed["providers"]


def test_symmetric_heterogeneity_rejects_unpaired_class_counts() -> None:
    request = _provider_request()
    request["hetero_configs"]["fast"]["count"] = 3
    request["hetero_configs"]["efficient"]["count"] = 1

    try:
        resolve_configuration(request)
    except ValueError as error:
        assert "even count" in str(error)
    else:
        raise AssertionError("Unpaired class counts must fail before simulation")


def _homogeneous_request(server_count: int) -> dict:
    return {
        "topology": "C",
        "server_count": server_count,
        "heterogeneous": False,
        "device_count": 100,
        "seed": 7,
    }


def test_homogeneous_request_without_homo_config_uses_reference_capacity() -> None:
    # Constant aggregate capacity: 20 x 15 x 20000 = 50 x 9 x 13333.3 MI/s.
    for server_count in (20, 50):
        config = resolve_configuration(_homogeneous_request(server_count)).java_config
        servers = [
            node for node in config["infrastructure"]["nodes"] if node["type"] == "SERVER"
        ]
        assert len(servers) == server_count
        assert {node["serverClass"] for node in servers} == {"baseline"}
        assert config["workloadCalibration"]["edgeCapacityMiPerSecond"] == pytest.approx(6e6)


def test_calibration_rejects_servers_without_capacity() -> None:
    from services.config_adapter import SimConfig, TopologyNode
    from services.configuration_resolver import _apply_workload_calibration

    config = SimConfig()
    config.infrastructure.nodes = [TopologyNode(id="server-0", x=0, y=0, type="SERVER")]
    with pytest.raises(ValueError, match="unresolved compute capacity"):
        _apply_workload_calibration(config)


def test_reference_heterogeneous_counts_match_the_resolved_servers() -> None:
    request = _homogeneous_request(50)
    request["heterogeneous"] = True
    config = resolve_configuration(request).java_config
    servers = [
        node["serverClass"] for node in config["infrastructure"]["nodes"]
        if node["type"] == "SERVER"
    ]
    classes = config["infrastructure"]["serverClasses"]
    assert len(servers) == 50
    assert {name: servers.count(name) for name in classes} == {
        name: spec["count"] for name, spec in classes.items()
    }


def test_heterogeneous_request_without_reference_specs_is_rejected() -> None:
    request = _homogeneous_request(30)
    request["heterogeneous"] = True
    with pytest.raises(ValueError, match="hetero_configs"):
        resolve_configuration(request)


def test_grid_coverage_defaults_to_edge_datacentre_coverage() -> None:
    from services.topology_generator import get_AP_locations_hex

    request = _homogeneous_request(5)
    request["edge_devices_range"] = 30
    nodes = resolve_configuration(request).java_config["infrastructure"]["nodes"]
    grid = [node for node in nodes if node["type"] in {"AP", "SERVER"}]
    assert len(grid) == len(get_AP_locations_hex(1100, 1100, 48))


@pytest.mark.parametrize(
    ("devices", "shares", "expected"),
    [
        (1000, {"a": 65.4, "b": 34.6}, {"a": 654, "b": 346}),
        # Quotas 501.5, 200.6 and 300.9: the two remaining devices go to c, then b.
        (1003, {"a": 50, "b": 20, "c": 30}, {"a": 501, "b": 201, "c": 301}),
    ],
)
def test_calibration_device_counts_use_the_simulators_largest_remainder(
    devices: int, shares: dict[str, float], expected: dict[str, int]
) -> None:
    # The task generator splits the devices between applications by their usage
    # percentages with the largest-remainder method.
    request = _homogeneous_request(5)
    request["device_count"] = devices
    request["applications"] = [
        {"name": name, "usagePercentage": share, "taskLength": 2000}
        for name, share in shares.items()
    ]
    calibration = resolve_configuration(request).java_config["workloadCalibration"]
    assert calibration["applicationDeviceCounts"] == expected


def test_json_format_heterogeneous_infrastructure_resolves_server_classes() -> None:
    request = {
        "version": "2.0",
        "simulation": {"duration": 10, "seed": 7},
        "infrastructure": {
            "topology": "C",
            "serverCount": 4,
            "heterogeneous": True,
            "deviceCount": 40,
            "serverClasses": {
                "fast": {"cores": 16, "mips": 40000, "ram": 64000, "storage": 500000, "count": 2},
                "small": {"cores": 8, "mips": 20000, "ram": 32000, "storage": 250000, "count": 2},
            },
        },
    }
    java = resolve_configuration(request).java_config
    servers = [n for n in java["infrastructure"]["nodes"] if n["type"] == "SERVER"]
    assert len(servers) == 4
    assert sorted(n["serverClass"] for n in servers) == ["fast", "fast", "small", "small"]
