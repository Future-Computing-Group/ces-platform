"""
Integration tests for EISim API endpoints.

These tests verify that the backend API responds correctly.
Run these tests with the backend server running.

Usage:
    1. Start the backend: cd gui/backend && uvicorn main:app --reload
    2. Run tests: pytest tests/test_api_integration.py -v
"""

import asyncio
import os

import httpx
import pytest

BASE_URL: str = os.getenv("CES_BACKEND_URL", "http://localhost:8000").rstrip("/")
pytestmark = pytest.mark.integration


def test_server_running():
    """Test that the server is running and responding."""
    try:
        response = httpx.get(f"{BASE_URL}/", timeout=5.0)
        assert response.status_code == 200
        assert response.json()["status"] == "CES Backend is running"
    except httpx.ConnectError:
        pytest.skip("Backend server not running. Start it first: uvicorn main:app --reload")


class TestConfigEndpoints:
    """Test configuration-related endpoints."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        try:
            httpx.get(f"{BASE_URL}/", timeout=2.0)
        except httpx.ConnectError:
            pytest.skip("Backend server not running")

    def test_generate_xml_centralized(self):
        """Test JSON config generation for centralized topology (replaces legacy XML endpoint)."""
        response = httpx.post(f"{BASE_URL}/api/config/generate", json={
            "topology": "C",
            "server_count": 10,
            "heterogeneous": False,
            "seed": 42,
            "map_length": 1100,
            "map_width": 1100,
            "coverage_radius": 45,
            "link_strategy": "tree",
            "placement_strategy": "degree"
        }, timeout=30.0)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        # JSON-mode: check infrastructure contains nodes (replaces XML edge_datacenters check)
        assert "infrastructure" in data
        assert "nodes" in data["infrastructure"]
        assert len(data["infrastructure"]["nodes"]) > 0
        assert data["infrastructure"]["serverCount"] == 10

    def test_generate_xml_heterogeneous(self):
        """Test JSON config generation for heterogeneous servers (replaces legacy XML endpoint)."""
        response = httpx.post(f"{BASE_URL}/api/config/generate", json={
            "topology": "C",
            "server_count": 10,
            "heterogeneous": True,
            "seed": 42,
            "map_length": 1100,
            "map_width": 1100,
            "coverage_radius": 45,
            "link_strategy": "tree",
            "placement_strategy": "degree",
            "hetero_configs": {
                "A": {"cores": 20, "mips": 23809, "ram": 115663, "storage": 1893492,
                      "idleConsumption": 125, "maxConsumption": 220, "count": 4},
                "B": {"cores": 15, "mips": 19048, "ram": 77108, "storage": 1211834,
                      "idleConsumption": 105, "maxConsumption": 185, "count": 6}
            }
        }, timeout=30.0)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        # JSON-mode: check server classes (replaces XML serverClass check)
        assert "infrastructure" in data
        server_classes = data["infrastructure"].get("serverClasses", {})
        assert "A" in server_classes or "B" in server_classes

    def test_preview_topology(self):
        """Test topology preview endpoint."""
        response = httpx.post(f"{BASE_URL}/api/config/preview", json={
            "topology": "C",
            "server_count": 10,
            "heterogeneous": False,
            "map_length": 1100,
            "map_width": 1100,
            "coverage_radius": 45,
            "link_strategy": "tree",
            "placement_strategy": "degree"
        }, timeout=30.0)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"


class TestQueueEndpoints:
    """Test queue management endpoints."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        try:
            httpx.get(f"{BASE_URL}/", timeout=2.0)
        except httpx.ConnectError:
            pytest.skip("Backend server not running")

    def test_enqueue_experiment(self):
        """Test enqueueing an experiment."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False
        }, timeout=10.0)

        assert response.status_code == 200
        data = response.json()
        assert "exp_id" in data
        assert len(data["exp_id"]) == 36  # UUID format

    def test_list_experiments(self):
        """Test listing all experiments."""
        response = httpx.get(f"{BASE_URL}/api/queue", timeout=10.0)

        assert response.status_code == 200
        experiments = response.json()
        assert isinstance(experiments, list)

    def test_get_active_experiments(self):
        """Test getting active experiments."""
        response = httpx.get(f"{BASE_URL}/api/queue/active", timeout=10.0)
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert isinstance(data["data"], list)

    def test_get_experiment_logs(self):
        """Test getting logs for an experiment."""
        # First enqueue an experiment
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]

        # Get logs
        response = httpx.get(f"{BASE_URL}/api/queue/{exp_id}/logs", timeout=10.0)
        assert response.status_code == 200
        assert "logs" in response.json()

    def test_get_nonexistent_logs(self):
        """Test getting logs for non-existent experiment."""
        response = httpx.get(f"{BASE_URL}/api/queue/nonexistent-id/logs", timeout=10.0)
        assert response.status_code == 200
        assert response.json()["status"] == "not_found"


class TestMetricsEndpoints:
    """Test metrics-related endpoints."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        try:
            httpx.get(f"{BASE_URL}/", timeout=2.0)
        except httpx.ConnectError:
            pytest.skip("Backend server not running")

    def test_get_profit_endpoint(self):
        """Test profit endpoint exists."""
        # First enqueue an experiment
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]

        response = httpx.get(f"{BASE_URL}/api/queue/{exp_id}/profit", timeout=10.0)
        assert response.status_code == 200
        # Status could be pending, success, or error depending on experiment state
        assert "status" in response.json()

    def test_get_metrics_endpoint(self):
        """Test metrics endpoint exists."""
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]

        response = httpx.get(f"{BASE_URL}/api/queue/{exp_id}/metrics", timeout=10.0)
        assert response.status_code == 200

    def test_get_success_rate_endpoint(self):
        """Test success rate endpoint exists."""
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]

        response = httpx.get(f"{BASE_URL}/api/queue/{exp_id}/success-rate", timeout=10.0)
        assert response.status_code == 200

    def test_get_timeseries_endpoint(self):
        """Test timeseries endpoint exists."""
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]

        response = httpx.get(f"{BASE_URL}/api/queue/{exp_id}/timeseries", timeout=10.0)
        assert response.status_code == 200

    def test_get_completed_experiments(self):
        """Test completed experiments endpoint."""
        response = httpx.get(f"{BASE_URL}/api/experiments/completed", timeout=10.0)
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "data" in data


class TestPricingModels:
    """Test different pricing model configurations."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        try:
            httpx.get(f"{BASE_URL}/", timeout=2.0)
        except httpx.ConnectError:
            pytest.skip("Backend server not running")

    def test_ddpg_config(self):
        """Test DDPG pricing model configuration."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False,
            "pricing_model": "DDPG",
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
                "noiseDecay": 0.000001
            }
        }, timeout=10.0)

        assert response.status_code == 200

    def test_stackelberg_config(self):
        """Test Stackelberg pricing model configuration."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False,
            "pricing_model": "Stackelberg"
        }, timeout=10.0)

        assert response.status_code == 200

    def test_greedy_config(self):
        """Test Greedy pricing model configuration."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False,
            "pricing_model": "Greedy",
            "greedy_config": {
                "highThreshold": 0.70
            }
        }, timeout=10.0)

        assert response.status_code == 200

    def test_lyapunov_config(self):
        """Test Lyapunov pricing model configuration."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False,
            "pricing_model": "Lyapunov",
            "lyapunov_config": {
                "v": 10.0
            }
        }, timeout=10.0)

        assert response.status_code == 200


class TestTopologyVariations:
    """Test different topology configurations."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        try:
            httpx.get(f"{BASE_URL}/", timeout=2.0)
        except httpx.ConnectError:
            pytest.skip("Backend server not running")

    def test_centralized_topology(self):
        """Test Centralized topology."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 10,
            "heterogeneous": False
        }, timeout=10.0)
        assert response.status_code == 200

    def test_hybrid_topology(self):
        """Test Hybrid topology."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "H",
            "server_count": 10,
            "heterogeneous": False
        }, timeout=10.0)
        assert response.status_code == 200

    def test_decentralized_topology(self):
        """Test Decentralized topology."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "D",
            "server_count": 10,
            "heterogeneous": False
        }, timeout=10.0)
        assert response.status_code == 200

    def test_mesh_link_strategy(self):
        """Test mesh link strategy."""
        response = httpx.post(f"{BASE_URL}/api/config/generate", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False,
            "seed": 42,
            "map_length": 1100,
            "map_width": 1100,
            "coverage_radius": 45,
            "link_strategy": "mesh",
            "placement_strategy": "degree"
        }, timeout=30.0)
        assert response.status_code == 200

    def test_random_placement_strategy(self):
        """Test random placement strategy."""
        response = httpx.post(f"{BASE_URL}/api/config/generate", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False,
            "seed": 42,
            "map_length": 1100,
            "map_width": 1100,
            "coverage_radius": 45,
            "link_strategy": "tree",
            "placement_strategy": "random"
        }, timeout=30.0)
        assert response.status_code == 200


class TestResourceSpecEndpoints:
    """Test resource specification endpoints and queue integration."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        try:
            httpx.get(f"{BASE_URL}/", timeout=2.0)
        except httpx.ConnectError:
            pytest.skip("Backend server not running")

    def test_enqueue_with_manual_resource_spec(self):
        """Test enqueueing experiment with manual resource specification."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "pricing_model": "DDPG",
            "device_count": 10000,
            "duration": 60,
            "iterations": 1,   # single job so response contains "exp_id" not "exp_ids"
            "resource_mode": "manual",
            "resource_spec": {
                "memory_mb": 9216,
                "cpu_cores": 12.0,
                "storage_mb": 9523,
            },
        }, timeout=10.0)

        assert response.status_code == 200
        data = response.json()
        assert "exp_id" in data
        exp_id = data["exp_id"]

        # Verify the stored config includes resource_spec
        detail_resp = httpx.get(f"{BASE_URL}/api/queue/{exp_id}", timeout=10.0)
        assert detail_resp.status_code == 200
        exp_data = detail_resp.json()

        # Config should include resource settings
        config = exp_data.get("config", {})
        assert config.get("resource_mode") == "manual"
        assert config.get("resource_spec") is not None
        assert config["resource_spec"]["memory_mb"] == 9216
        assert config["resource_spec"]["cpu_cores"] == 12.0
        assert config["resource_spec"]["storage_mb"] == 9523

    def test_enqueue_with_auto_resource_mode(self):
        """Test enqueueing experiment with auto resource mode."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "pricing_model": "DDPG",
            "device_count": 5000,
            "resource_mode": "auto",
        }, timeout=10.0)

        assert response.status_code == 200
        data = response.json()
        assert "exp_id" in data
        exp_id = data["exp_id"]

        # Verify the stored config
        detail_resp = httpx.get(f"{BASE_URL}/api/queue/{exp_id}", timeout=10.0)
        assert detail_resp.status_code == 200
        exp_data = detail_resp.json()

        config = exp_data.get("config", {})
        assert config.get("resource_mode") == "auto"

    def test_enqueue_default_resource_mode(self):
        """Test that default resource mode is auto when not specified."""
        response = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 20,
            "pricing_model": "Stackelberg",
            # No resource_mode specified
        }, timeout=10.0)

        assert response.status_code == 200
        data = response.json()
        exp_id = data["exp_id"]

        detail_resp = httpx.get(f"{BASE_URL}/api/queue/{exp_id}", timeout=10.0)
        assert detail_resp.status_code == 200
        exp_data = detail_resp.json()

        config = exp_data.get("config", {})
        # Should default to auto
        assert config.get("resource_mode") == "auto"

    def test_resource_estimate_endpoint(self):
        """Test the resource estimation endpoint."""
        response = httpx.post(f"{BASE_URL}/api/resources/estimate", json={
            "pricing_model": "DDPG",
            "device_count": 10000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }, timeout=10.0)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"

        estimated = data["data"]["estimated"]
        assert estimated["memory_mb"] >= 8192  # Minimum
        assert estimated["cpu_cores"] >= 1.0
        assert estimated["storage_mb"] >= 512

    def test_resource_estimate_ddpg_vs_stackelberg(self):
        """Test that DDPG estimates more resources than Stackelberg."""
        ddpg_resp = httpx.post(f"{BASE_URL}/api/resources/estimate", json={
            "pricing_model": "DDPG",
            "device_count": 5000,
            "server_count": 20,
        }, timeout=10.0)

        stackelberg_resp = httpx.post(f"{BASE_URL}/api/resources/estimate", json={
            "pricing_model": "Stackelberg",
            "device_count": 5000,
            "server_count": 20,
        }, timeout=10.0)

        assert ddpg_resp.status_code == 200
        assert stackelberg_resp.status_code == 200

        ddpg_mem = ddpg_resp.json()["data"]["estimated"]["memory_mb"]
        stackelberg_mem = stackelberg_resp.json()["data"]["estimated"]["memory_mb"]

        # DDPG should require more memory
        assert ddpg_mem > stackelberg_mem

    def test_host_resources_endpoint(self):
        """Test the host resources endpoint."""
        response = httpx.get(f"{BASE_URL}/api/resources/host?target=local", timeout=10.0)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"

        available = data["data"]["available"]
        assert available["total_memory_mb"] > 0
        assert available["total_cpu_cores"] > 0

    def test_resource_tiers_endpoint(self):
        """Test the resource tiers endpoint."""
        response = httpx.get(f"{BASE_URL}/api/resources/tiers", timeout=10.0)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"

        tiers = data["data"]["tiers"]
        assert "minimal" in tiers
        assert "standard" in tiers
        assert "training" in tiers
        assert "heavy" in tiers

    def test_batch_enqueue_with_resource_spec(self):
        """Test batch enqueueing with resource specification."""
        response = httpx.post(f"{BASE_URL}/api/queue/batch", json={
            "topology": "C",
            "server_count": 20,
            "pricing_models": ["DDPG", "Stackelberg"],
            "device_count": 5000,
            "resource_mode": "manual",
            "resource_spec": {
                "memory_mb": 8192,
                "cpu_cores": 8.0,
                "storage_mb": 4096,
            },
        }, timeout=10.0)

        assert response.status_code == 200
        data = response.json()
        assert "exp_ids" in data
        assert len(data["exp_ids"]) == 2

        # Verify both experiments have the resource spec
        for exp_id in data["exp_ids"]:
            detail_resp = httpx.get(f"{BASE_URL}/api/queue/{exp_id}", timeout=10.0)
            assert detail_resp.status_code == 200
            exp_data = detail_resp.json()

            config = exp_data.get("config", {})
            assert config.get("resource_mode") == "manual"
            assert config.get("resource_spec") is not None
            assert config["resource_spec"]["memory_mb"] == 8192


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
