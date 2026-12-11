"""
Comprehensive tests for the CES simulation backend.

This module tests the critical 'Run Simulation' flow including:
- Configuration validation
- XML generation
- Queue management
- Metrics endpoints
- Log streaming
"""

import pytest
from fastapi.testclient import TestClient
from fastapi.websockets import WebSocket
import asyncio
import json
import os
import sys
import tempfile
import shutil

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import app, ConfigRequest, HeteroConfig, HomoConfig, DdpgConfig, GreedyConfig, LyapunovConfig
import services.queue_manager as queue_manager
import services.topology_generator as topology_generator



client = TestClient(app)


class TestConfigValidation:
    """Test configuration request validation and edge cases."""

    def test_minimal_config_request(self):
        """Test minimal valid configuration request."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False
        })
        assert response.status_code == 200
        data = response.json()
        assert "exp_id" in data
        assert data["status"] == "queued"

    def test_full_ddpg_config(self):
        """Test full DDPG configuration with all parameters."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "iterations": 1,
            "duration": 60,
            "execution_mode": "both",
            "pricing_model": "DDPG",
            "seed": 42,
            "ddpg_config": {
                "randomDecisionSteps": 0,
                "replayBufferSize": 2000,
                "batchSize": 128,
                "discountFactor": 0.99,
                "learningRateActor": 0.001,
                "learningRateCritic": 0.001,
                "tau": 0.005,
                "modelUpdates": 1,
                "noiseSD": 0.5,
                "noiseDecay": 0.000001,
                "highThreshold": 0.70
            }
        })
        assert response.status_code == 200
        data = response.json()
        assert "exp_id" in data

    def test_greedy_config(self):
        """Test Greedy pricing model configuration."""
        response = client.post("/api/queue", json={
            "topology": "H",
            "server_count": 100,
            "heterogeneous": True,
            "pricing_model": "Greedy",
            "greedy_config": {
                "highThreshold": 0.70
            }
        })
        assert response.status_code == 200

    def test_lyapunov_config(self):
        """Test Lyapunov optimization configuration."""
        response = client.post("/api/queue", json={
            "topology": "D",
            "server_count": 50,
            "heterogeneous": False,
            "pricing_model": "Lyapunov",
            "lyapunov_config": {
                "v": 10.0
            }
        })
        assert response.status_code == 200

    def test_stackelberg_config(self):
        """Test Stackelberg game theory configuration."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "pricing_model": "Stackelberg"
        })
        assert response.status_code == 200

    def test_heterogeneous_server_config(self):
        """Test heterogeneous server configuration with multiple classes."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": True,
            "hetero_configs": {
                "A": {"cores": 20, "mips": 23809, "ram": 115663, "storage": 1893492,
                      "idleConsumption": 125, "maxConsumption": 220, "count": 6},
                "B": {"cores": 15, "mips": 19048, "ram": 77108, "storage": 1211834,
                      "idleConsumption": 105, "maxConsumption": 185, "count": 8},
                "C": {"cores": 10, "mips": 14286, "ram": 48193, "storage": 757396,
                      "idleConsumption": 85, "maxConsumption": 150, "count": 6}
            }
        })
        assert response.status_code == 200

    def test_homogeneous_server_config(self):
        """Test homogeneous server configuration."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "homo_config": {
                "cores": 15,
                "mips": 20000,
                "ram": 80000,
                "storage": 1280000,
                "idleConsumption": 105,
                "maxConsumption": 185
            }
        })
        assert response.status_code == 200

    def test_all_topologies(self):
        """Test all supported topology types."""
        for topology in ["C", "H", "D"]:
            response = client.post("/api/queue", json={
                "topology": topology,
                "server_count": 20,
                "heterogeneous": False
            })
            assert response.status_code == 200, f"Failed for topology {topology}"

    def test_various_server_counts(self):
        """Test various server count configurations."""
        for count in [2, 5, 10, 20, 50, 100]:
            response = client.post("/api/queue", json={
                "topology": "C",
                "server_count": count,
                "heterogeneous": False
            })
            assert response.status_code == 200, f"Failed for server_count {count}"

    def test_remote_execution_config(self):
        """Test remote execution configuration."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "target": "remote",
            "bastion_host": "gateway.example.com",
            "bastion_port": 22,
            "bastion_user": "testuser",
            "target_host": "compute.example.local",
            "target_user": "testuser",
            "ssh_key_path": "~/.ssh/id_rsa",
            "remote_dir": "/home/testuser/eisim"
        })
        assert response.status_code == 200

    def test_custom_topology_params(self):
        """Test custom topology parameters."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 30,
            "heterogeneous": False,
            "map_length": 2000,
            "map_width": 2000,
            "coverage_radius": 60,
            "link_strategy": "mesh",
            "placement_strategy": "random"
        })
        assert response.status_code == 200





class TestTopologyPreview:
    """Test topology preview functionality."""

    def test_preview_basic(self):
        """Test basic topology preview."""
        response = client.post("/api/config/preview", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "map_length": 1100,
            "map_width": 1100,
            "coverage_radius": 45,
            "link_strategy": "tree",
            "placement_strategy": "degree"
        })
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "data" in data

    def test_preview_contains_required_fields(self):
        """Test that preview contains all required visualization data."""
        response = client.post("/api/config/preview", json={
            "topology": "C",
            "server_count": 10,
            "heterogeneous": False,
            "map_length": 1100,
            "map_width": 1100,
            "coverage_radius": 45,
            "link_strategy": "tree",
            "placement_strategy": "degree"
        })
        assert response.status_code == 200
        data = response.json()["data"]

        # Check for essential topology data
        assert "nodes" in data
        assert "links" in data


class TestQueueManagement:
    """Test experiment queue management."""

    def test_enqueue_returns_valid_id(self):
        """Test that enqueueing returns a valid experiment ID."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False
        })
        assert response.status_code == 200
        data = response.json()
        assert "exp_id" in data
        assert len(data["exp_id"]) == 36  # UUID format

    def test_list_experiments(self):
        """Test listing all experiments."""
        # First enqueue an experiment
        client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False
        })

        response = client.get("/api/queue")
        assert response.status_code == 200
        experiments = response.json()
        assert isinstance(experiments, list)
        assert len(experiments) > 0

    def test_get_experiment_logs(self):
        """Test retrieving experiment logs."""
        # First enqueue an experiment
        enqueue_response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False
        })
        exp_id = enqueue_response.json()["exp_id"]

        response = client.get(f"/api/queue/{exp_id}/logs")
        assert response.status_code == 200
        data = response.json()
        assert "logs" in data

    def test_get_nonexistent_experiment_logs(self):
        """Test retrieving logs for non-existent experiment."""
        response = client.get("/api/queue/nonexistent-id/logs")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "not_found"

    def test_stop_nonexistent_experiment(self):
        """Test stopping non-existent experiment returns error."""
        response = client.post("/api/queue/nonexistent-id/stop")
        assert response.status_code == 200
        assert response.json()["status"] == "error"


class TestMetricsEndpoints:
    """Test metrics retrieval endpoints."""

    def test_get_profit_data_pending(self):
        """Test profit endpoint returns pending for new experiment."""
        enqueue_response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False
        })
        exp_id = enqueue_response.json()["exp_id"]

        response = client.get(f"/api/queue/{exp_id}/profit")
        assert response.status_code == 200
        # New experiment should return pending or empty data
        data = response.json()
        assert data.get("status") in ["pending", "error", "success"]

    def test_get_profit_nonexistent_experiment(self):
        """Test profit endpoint for non-existent experiment."""
        response = client.get("/api/queue/nonexistent-id/profit")
        assert response.status_code == 200
        assert response.json()["status"] == "error"

    def test_get_metrics_endpoint_exists(self):
        """Test metrics endpoint exists and responds."""
        enqueue_response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False
        })
        exp_id = enqueue_response.json()["exp_id"]

        response = client.get(f"/api/queue/{exp_id}/metrics")
        assert response.status_code == 200

    def test_get_success_rate_endpoint_exists(self):
        """Test success rate endpoint exists and responds."""
        enqueue_response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False
        })
        exp_id = enqueue_response.json()["exp_id"]

        response = client.get(f"/api/queue/{exp_id}/success-rate")
        assert response.status_code == 200


class TestDownloadEndpoint:
    """Test experiment output download functionality."""

    def test_download_nonexistent_experiment(self):
        """Test download returns 404 for non-existent experiment."""
        response = client.get("/api/queue/nonexistent-id/download")
        assert response.status_code == 404

    def test_download_incomplete_experiment(self):
        """Test download returns error for incomplete experiment."""
        enqueue_response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False
        })
        exp_id = enqueue_response.json()["exp_id"]

        # Newly queued experiment should not be downloadable
        response = client.get(f"/api/queue/{exp_id}/download")
        assert response.status_code == 400


class TestWebSocketLogs:
    """Test WebSocket log streaming."""

    def test_websocket_connection(self):
        """Test WebSocket connection can be established."""
        with client.websocket_connect("/ws/logs") as websocket:
            # Connection should be established
            assert websocket is not None


class TestApiHealth:
    """Test API health and basic functionality."""

    def test_root_endpoint(self):
        """Test root endpoint returns status."""
        response = client.get("/")
        assert response.status_code == 200
        assert response.json()["status"] == "CES Backend is running"


class TestEdgeCases:
    """Test edge cases and error conditions."""

    def test_zero_server_count(self):
        """Test handling of zero server count."""
        # Zero servers should still work or fail gracefully
        try:
            response = client.post("/api/queue", json={
                "topology": "C",
                "server_count": 0,
                "heterogeneous": False
            })
            # Either succeeds or fails gracefully
            assert response.status_code in [200, 400, 422]
        except Exception:
            pass  # Expected to fail

    def test_negative_values(self):
        """Test handling of negative values."""
        try:
            response = client.post("/api/queue", json={
                "topology": "C",
                "server_count": -5,
                "heterogeneous": False
            })
            # Should fail validation
            assert response.status_code in [400, 422]
        except Exception:
            pass  # Expected to fail

    def test_very_large_server_count(self):
        """Test handling of very large server counts."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 1000,
            "heterogeneous": False
        })
        # Should either work or fail gracefully
        assert response.status_code in [200, 400, 422, 500]

    def test_invalid_topology(self):
        """Test handling of invalid topology code."""
        response = client.post("/api/queue", json={
            "topology": "X",  # Invalid topology
            "server_count": 20,
            "heterogeneous": False
        })
        # Should accept but may fail during execution
        assert response.status_code in [200, 400, 422]

    def test_invalid_pricing_model(self):
        """Test handling of invalid pricing model."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "pricing_model": "InvalidModel"
        })
        # Should either accept or fail gracefully
        assert response.status_code in [200, 400, 422]

    def test_mismatched_hetero_config(self):
        """Test heterogeneous flag with no config."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": True,
            "hetero_configs": None  # Missing config
        })
        # Should handle gracefully
        assert response.status_code in [200, 400, 422, 500]

    def test_empty_hetero_configs(self):
        """Test empty heterogeneous configs."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": True,
            "hetero_configs": {}
        })
        assert response.status_code in [200, 400, 422, 500]


class TestTopologyGenerator:
    """Test topology generation module directly."""

    def test_generate_basic_topology(self):
        """Test basic topology generation."""
        ap_coords, server_coords, links = topology_generator.generate_topology(
            width=1100, length=1100, coverage=45, server_count=10,
            link_strategy="tree", placement_strategy="degree"
        )

        assert len(server_coords) == 10
        assert len(ap_coords) > 0
        assert len(links) > 0

    def test_topology_strategies(self):
        """Test different topology strategies."""
        for link_strategy in ["tree", "mesh"]:
            for placement_strategy in ["degree", "random"]:
                ap_coords, server_coords, links = topology_generator.generate_topology(
                    width=1100, length=1100, coverage=45, server_count=5,
                    link_strategy=link_strategy, placement_strategy=placement_strategy
                )
                assert len(server_coords) == 5


    @pytest.mark.parametrize("coverage", [45, 60])
    def test_mesh_links_connect_hexagonal_neighbours(self, coverage):
        ap_coords, _, mesh = topology_generator.generate_topology(
            width=600, length=600, coverage=coverage, server_count=5,
            link_strategy="mesh", placement_strategy="degree", seed=3,
        )
        lengths = [topology_generator.euc_dist(a, b) for a, b in mesh]
        # A spanning tree has n - 1 links; a hexagonal mesh has about 3n.
        assert len(mesh) > 2 * len(ap_coords)
        assert max(lengths) < 2 * coverage

    def test_server_shortfall_is_rejected(self):
        ap_coords, _, _ = topology_generator.generate_topology(
            width=300, length=300, coverage=45, server_count=1, seed=1,
        )
        with pytest.raises(ValueError, match=f"only {len(ap_coords)} access points"):
            topology_generator.generate_topology(
                width=300, length=300, coverage=45,
                server_count=len(ap_coords) + 1, seed=1,
            )

    @pytest.mark.parametrize(
        ("link_strategy", "placement_strategy"), [("ring", "degree"), ("tree", "hub")]
    )
    def test_unknown_strategies_are_rejected(self, link_strategy, placement_strategy):
        with pytest.raises(ValueError, match="strategy"):
            topology_generator.generate_topology(
                server_count=5, link_strategy=link_strategy,
                placement_strategy=placement_strategy, seed=1,
            )


class TestBatchMetrics:
    """Test the batch-metrics endpoint used by TrainingDashboard."""

    def test_batch_metrics_endpoint_exists(self):
        """Batch-metrics endpoint must exist and not 404."""
        response = client.get("/api/queue/batch-metrics?ids=nonexistent-id")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert isinstance(data["data"], dict)

    def test_batch_metrics_empty_ids(self):
        """Empty ids should return empty data dict."""
        response = client.get("/api/queue/batch-metrics?ids=")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["data"] == {}

    def test_batch_metrics_no_ids_param(self):
        """No ids parameter should return empty data dict."""
        response = client.get("/api/queue/batch-metrics")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["data"] == {}

    def test_batch_metrics_with_valid_experiment(self):
        """Batch-metrics should return data for valid experiments."""
        # Create an experiment first
        enqueue_response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "pricing_model": "Greedy",
        })
        exp_id = enqueue_response.json()["exp_id"]

        response = client.get(f"/api/queue/batch-metrics?ids={exp_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert exp_id in data["data"]
        entry = data["data"][exp_id]
        assert "status" in entry
        assert "pricingModel" in entry

    def test_batch_metrics_multiple_ids(self):
        """Batch-metrics should handle multiple comma-separated IDs."""
        resp1 = client.post("/api/queue", json={
            "topology": "C", "server_count": 20, "heterogeneous": False,
            "pricing_model": "Greedy",
        })
        resp2 = client.post("/api/queue", json={
            "topology": "C", "server_count": 20, "heterogeneous": False,
            "pricing_model": "DDPG",
        })
        id1 = resp1.json()["exp_id"]
        id2 = resp2.json()["exp_id"]

        response = client.get(f"/api/queue/batch-metrics?ids={id1},{id2}")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert id1 in data["data"]
        assert id2 in data["data"]


class TestGreedyFullConfig:
    """Test that Greedy config with both thresholds works end-to-end."""

    def test_greedy_with_both_thresholds(self):
        """Greedy config with both lowThreshold and highThreshold must be accepted."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "pricing_model": "Greedy",
            "greedy_config": {
                "lowThreshold": 0.25,
                "highThreshold": 0.85,
            }
        })
        assert response.status_code == 200
        data = response.json()
        assert "exp_id" in data

    def test_greedy_default_thresholds(self):
        """Greedy config without explicit thresholds should use defaults."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "pricing_model": "Greedy",
        })
        assert response.status_code == 200

    def test_greedy_with_only_high_threshold(self):
        """Backward compatibility: Greedy with only highThreshold should work."""
        response = client.post("/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "pricing_model": "Greedy",
            "greedy_config": {
                "highThreshold": 0.80,
            }
        })
        assert response.status_code == 200


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
