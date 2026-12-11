"""
Parity test-suite for EISim's JSON configuration path.

These tests verify that the Python-side ConfigAdapter produces JSON that
exactly encodes the same topology details that the legacy XML settings
established — node counts, AP counts, link counts, cluster head assignment,
cluster ID assignment, isOrchestrator flag, server hardware specs, device
classes, network config, orchestration config, and application fallback.

Test coverage matrix
--------------------
  test_topology_c_centralized_cluster_assignment   – C topo: 1 head, all cluster 0
  test_topology_d_decentralized_cluster_assignment – D topo: all heads, unique cluster IDs
  test_topology_h_hybrid_cluster_assignment        – H topo: one head per group
  test_ap_node_creation                            – APs get correct fields
  test_server_node_fields_complete                 – all 7 hardware spec fields present
  test_link_parity                                 – link count matches connections
  test_application_fallback_default                – empty apps list → 1 default app in JSON
  test_application_explicit                        – explicit apps are serialized correctly
  test_application_all_fields                      – every ApplicationConfig field is present
  test_heterogeneous_server_classes                – hetero specs in JSON infrastructure
  test_homogeneous_baseline_class                  – single 'baseline' class for homo mode
  test_is_orchestrator_centralized                 – first server has isOrchestrator=True in C
  test_is_orchestrator_decentralized               – no server has isOrchestrator=True in D
  test_is_peripheral_servers                       – all servers have isPeripheral=True
  test_network_config_keys                         – wan/wifi/cellular always in JSON
  test_orchestration_config_serialized             – orchestration block present
  test_map_dimensions_serialized                   – map length/width round-trips correctly
  test_server_count_matches_json                   – serverCount field matches node list
  test_node_id_uniqueness                          – every node has a unique ID
  test_json_for_java_always_valid                  – to_json_for_java never raises
  test_from_topology_data_c_20servers              – full end-to-end 20-server C topology
  test_from_topology_data_d_20servers              – full end-to-end 20-server D topology
  test_from_topology_data_h_20servers_4clusters    – full end-to-end 20-server H topology
  test_from_topology_data_with_server_classes      – server class cycling through nodes
  test_worker_map_dimension_order                  – from_topology_data respects width/length
"""

import pytest
import os
import sys
import json
import math

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.config_adapter import (
    ConfigAdapter, SimConfig, TopologyNode, TopologyLink,
    ApplicationConfig, ServerSpec, DeviceSpec, NetworkConfig,
    InfrastructureConfig,
)
import services.topology_generator as topo_gen

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_topology(server_count=20, topology="C", coverage=48,
                   width=1100, length=1100, link_strategy="tree",
                   server_classes=None, cluster_count=None):
    """Generate topology data and build a SimConfig via ConfigAdapter."""
    coords, servers, connections = topo_gen.generate_topology(
        width=width, length=length, coverage=coverage,
        server_count=server_count,
        link_strategy=link_strategy, placement_strategy="degree",
    )
    config = SimConfig()
    config.infrastructure.topology = topology
    config.infrastructure.serverCount = server_count
    config.map.length = length
    config.map.width = width
    config.map.edgeDatacentersCoverage = coverage
    ConfigAdapter.from_topology_data(
        config, coords=coords, servers=servers, connections=connections,
        server_classes=server_classes, cluster_count=cluster_count,
    )
    return config, coords, servers, connections


def _server_nodes(config):
    return [n for n in config.infrastructure.nodes if n.type == "SERVER"]


def _ap_nodes(config):
    return [n for n in config.infrastructure.nodes if n.type == "AP"]


# ---------------------------------------------------------------------------
# Cluster / head assignment
# ---------------------------------------------------------------------------

class TestClusterAssignment:

    def test_topology_c_centralized_cluster_assignment(self):
        """
        CENTRALIZED topology: ALL servers must share cluster 0.
        Exactly ONE server must be the cluster head.
        """
        config, _, _, _ = _make_topology(server_count=20, topology="C")
        servers = _server_nodes(config)

        assert len(servers) == 20, "Expected 20 SERVER nodes"

        heads = [s for s in servers if s.isHead]
        assert len(heads) == 1, (
            f"CENTRALIZED must have exactly 1 cluster head, got {len(heads)}"
        )

        cluster_ids = {s.cluster for s in servers}
        assert cluster_ids == {0}, (
            f"All servers in CENTRALIZED must have cluster=0, got {cluster_ids}"
        )

    def test_topology_d_decentralized_cluster_assignment(self):
        """
        DECENTRALIZED topology: EVERY server is its own cluster head.
        Cluster IDs must be unique (0,1,2,...,N-1).
        """
        n = 10
        config, _, _, _ = _make_topology(server_count=n, topology="D")
        servers = _server_nodes(config)

        assert len(servers) == n

        heads = [s for s in servers if s.isHead]
        assert len(heads) == n, (
            f"DECENTRALIZED: every server must be a head, got {len(heads)}/{n}"
        )

        cluster_ids = sorted(s.cluster for s in servers)
        assert cluster_ids == list(range(n)), (
            f"DECENTRALIZED: cluster IDs must be 0..{n-1}, got {cluster_ids}"
        )

    def test_topology_h_hybrid_cluster_assignment(self):
        """
        HYBRID topology: servers are divided into groups, one head per group.
        Number of heads == cluster_count.
        """
        n = 20
        k = 4  # 4 clusters → 5 servers each → 4 heads
        config, _, _, _ = _make_topology(server_count=n, topology="H",
                                         cluster_count=k)
        servers = _server_nodes(config)

        assert len(servers) == n

        heads = [s for s in servers if s.isHead]
        assert len(heads) == k, (
            f"HYBRID with {k} clusters must have {k} heads, got {len(heads)}"
        )

        # Each cluster ID in [0, k-1]
        cluster_ids = {s.cluster for s in servers}
        assert cluster_ids == set(range(k)), (
            f"HYBRID cluster IDs must be {{0..{k-1}}}, got {cluster_ids}"
        )

    def test_topology_h_default_cluster_count(self):
        """HYBRID without explicit cluster_count defaults to max(1, n//5)."""
        n = 20
        config, _, _, _ = _make_topology(server_count=n, topology="H")
        servers = _server_nodes(config)

        expected_k = max(1, n // 5)  # == 4
        heads = [s for s in servers if s.isHead]
        assert len(heads) == expected_k

    def test_topology_h_uneven_groups_have_exactly_one_head(self):
        """A remainder server must not create a second head in the final group."""
        config, _, _, _ = _make_topology(server_count=11, topology="H", cluster_count=2)
        servers = _server_nodes(config)

        for cluster_id in {server.cluster for server in servers}:
            members = [server for server in servers if server.cluster == cluster_id]
            assert sum(server.isHead for server in members) == 1


# ---------------------------------------------------------------------------
# isOrchestrator flag
# ---------------------------------------------------------------------------

class TestIsOrchestrator:

    def test_is_orchestrator_centralized(self):
        """The single cluster head in CENTRALIZED must also be isOrchestrator=True."""
        config, _, _, _ = _make_topology(server_count=20, topology="C")
        servers = _server_nodes(config)

        orchestrators = [s for s in servers if s.isOrchestrator]
        assert len(orchestrators) == 1, (
            f"CENTRALIZED must have exactly 1 orchestrator, got {len(orchestrators)}"
        )
        # That orchestrator must be the head
        assert orchestrators[0].isHead is True

    def test_is_orchestrator_decentralized(self):
        """DECENTRALIZED must have no orchestrator (each server runs its own agent)."""
        config, _, _, _ = _make_topology(server_count=10, topology="D")
        servers = _server_nodes(config)

        orchestrators = [s for s in servers if s.isOrchestrator]
        assert len(orchestrators) == 0, (
            f"DECENTRALIZED must have 0 orchestrators, got {len(orchestrators)}"
        )

    def test_is_orchestrator_serialized_in_json(self):
        """isOrchestrator must appear in the Java JSON node objects."""
        config, _, _, _ = _make_topology(server_count=5, topology="C")
        java_json = json.loads(ConfigAdapter.to_json_for_java(config))

        nodes = java_json["infrastructure"]["nodes"]
        server_nodes = [n for n in nodes if n["type"] == "SERVER"]
        # At least one node must carry isOrchestrator
        orch_flags = [n.get("isOrchestrator", False) for n in server_nodes]
        assert any(orch_flags), "No server node carries isOrchestrator=True in JSON"


# ---------------------------------------------------------------------------
# isPeripheral flag
# ---------------------------------------------------------------------------

class TestIsPeripheral:

    def test_is_peripheral_all_servers(self):
        """All SERVER nodes must have isPeripheral=True."""
        config, _, _, _ = _make_topology(server_count=20, topology="D")
        for s in _server_nodes(config):
            assert s.isPeripheral is True, (
                f"Server {s.id} has isPeripheral={s.isPeripheral}, expected True"
            )

    def test_is_peripheral_all_aps(self):
        """All AP nodes must have isPeripheral=True."""
        config, _, _, _ = _make_topology(server_count=10, topology="C")
        for ap in _ap_nodes(config):
            assert ap.isPeripheral is True, (
                f"AP {ap.id} has isPeripheral={ap.isPeripheral}, expected True"
            )


# ---------------------------------------------------------------------------
# AP node creation
# ---------------------------------------------------------------------------

class TestAPNodes:

    def test_ap_node_creation(self):
        """AP nodes must be created with correct type and no cluster head assignment."""
        config, coords, servers, _ = _make_topology(server_count=10, topology="C")
        aps = _ap_nodes(config)

        expected_ap_count = len(coords) - len(servers)
        assert len(aps) == expected_ap_count, (
            f"Expected {expected_ap_count} AP nodes, got {len(aps)}"
        )
        for ap in aps:
            assert ap.type == "AP"
            assert ap.isHead is False
            assert ap.isOrchestrator is False
            assert ap.cluster == -1

    def test_ap_coverage_generates_correct_grid_size(self):
        """For a 1100x1100 map with 48m coverage the AP grid should be >= 50 nodes."""
        config, coords, servers, _ = _make_topology(
            server_count=20, topology="C", coverage=48, width=1100, length=1100
        )
        expected_ap_count = len(coords) - len(servers)
        aps = _ap_nodes(config)
        assert len(aps) == expected_ap_count, (
            f"AP count {len(aps)} must equal total coords minus servers {expected_ap_count}"
        )
        assert len(aps) >= 50, (
            f"Hexagonal AP grid on 1100×1100 with 48m coverage should yield >= 50 APs, got {len(aps)}"
        )


# ---------------------------------------------------------------------------
# Server hardware spec fields
# ---------------------------------------------------------------------------

class TestServerNodeFields:

    def test_server_node_fields_complete(self):
        """
        Every SERVER node in the JSON for Java must carry all 7 hardware fields
        that the legacy XML defined: mips, cores, ram, storage, idleConsumption,
        maxConsumption, and serverClass (when hetero).
        """
        config = SimConfig()
        config.infrastructure.topology = "C"
        config.infrastructure.serverCount = 3
        config.infrastructure.heterogeneous = True
        config.infrastructure.serverClasses["A"] = ServerSpec(
            cores=20, mips=23809, ram=115663, storage=1893492,
            idleConsumption=125, maxConsumption=220,
        )
        config.infrastructure.nodes = [
            TopologyNode(id=f"server-{i}", x=100*i, y=200, type="SERVER",
                         serverClass="A", cluster=0,
                         isHead=(i == 0), isOrchestrator=(i == 0))
            for i in range(3)
        ]

        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        cls_a = java_json["infrastructure"]["serverClasses"]["A"]

        required_fields = ["mips", "cores", "ram", "storage",
                           "idleConsumption", "maxConsumption"]
        for f in required_fields:
            assert f in cls_a, f"Field '{f}' missing from serverClass A in Java JSON"


# ---------------------------------------------------------------------------
# Link parity
# ---------------------------------------------------------------------------

class TestLinkParity:

    def test_link_count_matches_connections(self):
        """Number of links in config must equal number of topology connections."""
        config, _, _, connections = _make_topology(server_count=20, topology="C")
        assert len(config.infrastructure.links) == len(connections), (
            f"Link count mismatch: config has {len(config.infrastructure.links)}, "
            f"topology has {len(connections)}"
        )

    def test_link_source_target_exist_as_node_ids(self):
        """Every link source and target must reference a valid node ID."""
        config, _, _, _ = _make_topology(server_count=15, topology="D")
        node_ids = {n.id for n in config.infrastructure.nodes}
        for link in config.infrastructure.links:
            assert link.source in node_ids, (
                f"Link source '{link.source}' is not a known node ID"
            )
            assert link.target in node_ids, (
                f"Link target '{link.target}' is not a known node ID"
            )


# ---------------------------------------------------------------------------
# Application config
# ---------------------------------------------------------------------------

class TestApplicationConfig:

    def test_application_fallback_default(self):
        """
        When applications list is empty, to_json_for_java must inject a default
        application so Java's applicationList.get(size()-1) never throws.
        """
        config = SimConfig()
        # Explicitly leave applications empty
        config.applications = []

        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        apps = java_json.get("applications", [])
        assert len(apps) >= 1, (
            "to_json_for_java must include >= 1 application even when list is empty"
        )
        default_app = apps[0]
        assert "name" in default_app
        assert "type" in default_app
        assert "rate" in default_app
        assert "taskLength" in default_app

    def test_application_explicit(self):
        """Explicitly added applications must be serialised correctly."""
        config = SimConfig()
        config.applications = [ApplicationConfig(
            name="VideoStreaming", type="VideoStreaming",
            rate=2.5, latency=0.1,
            requestSizeMin=500.0, requestSizeMax=2000.0,
            taskLength=5000,
        )]

        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        apps = java_json["applications"]
        assert len(apps) == 1
        app = apps[0]
        assert app["name"] == "VideoStreaming"
        assert app["rate"] == 2.5
        assert app["requestSizeMin"] == 500.0
        assert app["requestSizeMax"] == 2000.0
        assert app["taskLength"] == 5000

    def test_application_all_fields_present(self):
        """All ApplicationConfig fields must appear in the serialised JSON."""
        config = SimConfig()
        config.applications = [ApplicationConfig(
            name="App1", type="App1", rate=1.0,
            usagePercentage=80.0, latency=0.3,
            containerSizeMin=10.0, containerSizeMax=20.0,
            requestSizeMin=100.0, requestSizeMax=500.0,
            resultRatioMin=0.1, resultRatioMax=0.9,
            taskLength=3000,
        )]

        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        app = java_json["applications"][0]

        expected_fields = [
            "name", "type", "rate", "usagePercentage", "latency",
            "containerSizeMin", "containerSizeMax",
            "requestSizeMin", "requestSizeMax",
            "resultRatioMin", "resultRatioMax",
            "taskLength",
        ]
        for f in expected_fields:
            assert f in app, f"Field '{f}' missing from serialised application"

    def test_parse_json_format_adds_default_app(self):
        """Parsing a JSON config with no applications key still produces one app."""
        raw = {
            "version": "1.0",
            "simulation": {"duration": 30},
        }
        config = ConfigAdapter.from_dict(raw)
        assert len(config.applications) >= 1, (
            "_parse_json_format must ensure at least 1 application"
        )

    def test_parse_legacy_format_adds_default_app(self):
        """Parsing a legacy dict with no applications key still produces one app."""
        raw = {"server_count": 5, "topology": "C"}
        config = ConfigAdapter.from_dict(raw)
        assert len(config.applications) >= 1


# ---------------------------------------------------------------------------
# Heterogeneous server classes
# ---------------------------------------------------------------------------

class TestHeterogeneousServerClasses:

    def test_hetero_server_classes_in_json(self):
        """Three server classes A/B/C must all appear in the Java JSON."""
        config = SimConfig()
        config.infrastructure.heterogeneous = True
        config.infrastructure.serverClasses = {
            "A": ServerSpec(cores=20, mips=23809, ram=115663, storage=1893492,
                            idleConsumption=125, maxConsumption=220),
            "B": ServerSpec(cores=15, mips=19048, ram=115663, storage=1893492,
                            idleConsumption=100, maxConsumption=190),
            "C": ServerSpec(cores=10, mips=14286, ram=115663, storage=1893492,
                            idleConsumption=80, maxConsumption=160),
        }

        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        sc = java_json["infrastructure"]["serverClasses"]

        for cls in ("A", "B", "C"):
            assert cls in sc, f"Server class '{cls}' missing from Java JSON"

        assert sc["A"]["cores"] == 20
        assert sc["B"]["mips"] == 19048
        assert sc["C"]["idleConsumption"] == 80

    def test_server_class_sequence_assigned_in_server_order(self):
        """
        from_topology_data assigns one class per server, in server order;
        a sequence of another length is rejected instead of wrapping.
        """
        coords, servers, connections = topo_gen.generate_topology(
            width=1100, length=1100, coverage=48,
            server_count=6, link_strategy="tree", placement_strategy="degree",
        )
        config = SimConfig()
        config.infrastructure.topology = "D"
        config.infrastructure.serverCount = 6
        config.infrastructure.serverClasses = {
            "A": ServerSpec(cores=20, mips=23809),
            "B": ServerSpec(cores=15, mips=19048),
            "C": ServerSpec(cores=10, mips=14286),
        }
        sequence = ["A", "A", "B", "B", "B", "C"]
        ConfigAdapter.from_topology_data(
            config, coords=coords, servers=servers, connections=connections,
            server_classes=sequence,
        )

        assert [n.serverClass for n in _server_nodes(config)] == sequence
        with pytest.raises(ValueError, match="3 entries for 6 servers"):
            ConfigAdapter.from_topology_data(
                config, coords=coords, servers=servers, connections=connections,
                server_classes=["A", "B", "C"],
            )

    def test_homogeneous_baseline_class(self):
        """Homogeneous configs create a single 'baseline' class for all servers."""
        raw = {
            "server_count": 5, "topology": "C",
            "heterogeneous": False,
            "homo_config": {
                "cores": 20, "mips": 23809, "ram": 115663,
                "storage": 1893492, "idleConsumption": 125, "maxConsumption": 220,
            },
        }
        config = ConfigAdapter.from_dict(raw)
        assert "baseline" in config.infrastructure.serverClasses, (
            "Homogeneous mode must create a 'baseline' server class"
        )
        baseline = config.infrastructure.serverClasses["baseline"]
        assert baseline.cores == 20
        assert baseline.mips == 23809


# ---------------------------------------------------------------------------
# Network config
# ---------------------------------------------------------------------------

class TestNetworkConfig:

    def test_network_config_keys_present(self):
        """wan, wifi, and cellular must always be in the serialised network block."""
        config = SimConfig()
        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        net = java_json["network"]

        for key in ("wan", "wifi", "cellular"):
            assert key in net, f"Network key '{key}' missing from Java JSON"

    def test_network_bandwidth_latency(self):
        """wan bandwidth/latency defaults must round-trip correctly."""
        config = SimConfig()
        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        wan = java_json["network"]["wan"]

        assert wan["bandwidth"] == 20
        assert wan["latency"] == 0.06


# ---------------------------------------------------------------------------
# Orchestration config
# ---------------------------------------------------------------------------

class TestOrchestrationConfig:

    def test_orchestration_config_serialized(self):
        """The orchestration block must be present in the Java JSON."""
        config = SimConfig()
        config.orchestration = {
            "architectures": ["EDGE_ONLY"],
            "algorithms": ["CENTRALIZED"],
        }
        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        orch = java_json.get("orchestration")
        assert orch is not None, "orchestration block missing from Java JSON"
        assert "architectures" in orch
        assert "algorithms" in orch


# ---------------------------------------------------------------------------
# Map / simulation dimensions
# ---------------------------------------------------------------------------

class TestMapDimensions:

    def test_map_dimensions_serialized(self):
        """map.length and map.width must round-trip through to_json_for_java."""
        config = SimConfig()
        config.map.length = 2000
        config.map.width = 1500

        java_json = json.loads(ConfigAdapter.to_json_for_java(config))
        m = java_json["map"]

        assert m["length"] == 2000
        assert m["width"] == 1500

    def test_from_topology_data_respects_map_width_length(self):
        """
        Nodes generated from a non-square map must have coordinates that fit within
        the declared width and length.
        """
        width, length = 800, 1200
        coords, servers, connections = topo_gen.generate_topology(
            width=width, length=length, coverage=48,
            server_count=5, link_strategy="tree", placement_strategy="degree",
        )
        config = SimConfig()
        config.map.width = width
        config.map.length = length
        config.infrastructure.topology = "C"
        ConfigAdapter.from_topology_data(
            config, coords=coords, servers=servers, connections=connections
        )

        for node in config.infrastructure.nodes:
            assert 0 <= node.x <= width, (
                f"Node {node.id} x={node.x} exceeds map width {width}"
            )
            assert 0 <= node.y <= length, (
                f"Node {node.id} y={node.y} exceeds map length {length}"
            )


# ---------------------------------------------------------------------------
# General JSON validity
# ---------------------------------------------------------------------------

class TestJSONValidity:

    def test_json_for_java_always_valid(self):
        """to_json_for_java must never raise and always produce valid JSON."""
        for topo in ("C", "D", "H"):
            config, _, _, _ = _make_topology(server_count=5, topology=topo)
            json_str = ConfigAdapter.to_json_for_java(config)
            parsed = json.loads(json_str)  # must not raise
            assert isinstance(parsed, dict)

    def test_node_id_uniqueness(self):
        """Every node generated by from_topology_data must have a unique ID."""
        config, _, _, _ = _make_topology(server_count=20, topology="C")
        ids = [n.id for n in config.infrastructure.nodes]
        assert len(ids) == len(set(ids)), (
            f"Duplicate node IDs found: {[i for i in ids if ids.count(i) > 1]}"
        )

    def test_server_count_matches_node_list(self):
        """serverCount must equal the number of SERVER nodes in the node list."""
        n = 15
        config, _, _, _ = _make_topology(server_count=n, topology="C")
        actual_servers = len(_server_nodes(config))
        assert actual_servers == n, (
            f"serverCount={n} but node list has {actual_servers} SERVER nodes"
        )


# ---------------------------------------------------------------------------
# Full end-to-end topology parity
# ---------------------------------------------------------------------------

class TestEndToEndTopologyParity:

    def test_from_topology_data_c_20servers(self):
        """
        End-to-end: 20-server CENTRALIZED topology matches the structural
        invariants inferred from the canonical XML settings.
        """
        config, coords, servers, connections = _make_topology(
            server_count=20, topology="C", coverage=48,
            width=1100, length=1100,
        )
        srv = _server_nodes(config)
        aps = _ap_nodes(config)

        # Server count
        assert len(srv) == 20

        # AP count: hex grid on 1100×1100 with 48m coverage.
        # The exact count depends on packing; we verify it matches
        # len(all coords) - len(server coords) precisely.
        expected_ap_count = len(coords) - len(servers)
        assert len(aps) == expected_ap_count, (
            f"AP count {len(aps)} does not match expected {expected_ap_count}"
        )
        # Sanity: the grid must produce more APs than servers
        assert len(aps) > 20, (
            f"Expected substantially more APs than servers, got {len(aps)}"
        )

        # Single cluster head, all cluster 0
        heads = [s for s in srv if s.isHead]
        assert len(heads) == 1
        assert all(s.cluster == 0 for s in srv)

        # One orchestrator == the head
        orch = [s for s in srv if s.isOrchestrator]
        assert len(orch) == 1
        assert orch[0].id == heads[0].id

        # Links match connections
        assert len(config.infrastructure.links) == len(connections)

        # All node IDs unique
        ids = [n.id for n in config.infrastructure.nodes]
        assert len(ids) == len(set(ids))

    def test_from_topology_data_d_20servers(self):
        """End-to-end: 20-server DECENTRALIZED topology invariants."""
        config, _, servers, connections = _make_topology(
            server_count=20, topology="D"
        )
        srv = _server_nodes(config)

        assert len(srv) == 20
        # All are heads, all cluster IDs unique
        assert all(s.isHead for s in srv)
        cluster_ids = sorted(s.cluster for s in srv)
        assert cluster_ids == list(range(20))
        # No orchestrator
        assert not any(s.isOrchestrator for s in srv)

    def test_from_topology_data_h_20servers_4clusters(self):
        """End-to-end: 20-server HYBRID topology with 4 clusters."""
        k = 4
        config, _, servers, connections = _make_topology(
            server_count=20, topology="H", cluster_count=k,
        )
        srv = _server_nodes(config)

        assert len(srv) == 20
        heads = [s for s in srv if s.isHead]
        assert len(heads) == k

        cluster_ids = {s.cluster for s in srv}
        assert cluster_ids == set(range(k))

    def test_java_json_c_topology_structure(self):
        """The final Java JSON for a C-topology sim has the expected top-level keys."""
        config, _, _, _ = _make_topology(server_count=5, topology="C")
        java_json = json.loads(ConfigAdapter.to_json_for_java(config))

        required_keys = [
            "version", "simulation", "map", "network",
            "infrastructure", "pricing", "execution", "paths",
            "orchestration", "applications",
        ]
        for k in required_keys:
            assert k in java_json, f"Top-level key '{k}' missing from Java JSON"

    def test_device_classes_parity(self):
        """Default device classes must match the legacy XML defaults."""
        config = SimConfig()
        dc = config.infrastructure.deviceClasses

        # Four default classes from the legacy setup
        assert {name: spec.percentage for name, spec in dc.items()} == {
            "smartphone_high": 30,
            "smartphone_low": 40,
            "tablet": 20,
            "laptop": 10,
        }

        # Key legacy specs
        assert dc["smartphone_high"].mips == 6000
        assert dc["smartphone_high"].cores == 6
        assert dc["laptop"].idleConsumption == 1.7
        assert dc["laptop"].mobility is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
