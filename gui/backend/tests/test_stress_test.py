"""
Tests for stress test functionality.
"""

import pytest
import json
from datetime import datetime

from services.stress_test_manager import (
    StressTestConfig,
    StressTestManager,
    LoadPattern,
    ExperimentMetrics,
    MetricsSummary,
    get_load_pattern_config,
)
from services.load_pattern_registry import clear_pattern_presets_cache


class TestLoadPattern:
    """Tests for LoadPattern enum and utilities."""

    def test_load_pattern_values(self):
        """Test that all load patterns are defined."""
        assert LoadPattern.STEADY.value == "steady"
        assert LoadPattern.RAMP_UP.value == "ramp_up"
        assert LoadPattern.BURST.value == "burst"
        assert LoadPattern.SUSTAINED_OVERLOAD.value == "sustained_overload"
        assert LoadPattern.PEAK_HOURS.value == "peak_hours"

    def test_get_load_pattern_config_steady(self):
        """Test steady load pattern configuration."""
        config = get_load_pattern_config(LoadPattern.STEADY, 60)
        assert config["type"] == "steady"
        assert "description" in config
        assert "task_rate_multiplier" in config
        assert "intervals" in config
        # Steady should have constant multiplier of 1.0
        assert all(m == 1.0 for m in config["task_rate_multiplier"])

    def test_get_load_pattern_config_ramp_up(self):
        """Test ramp_up load pattern configuration."""
        config = get_load_pattern_config(LoadPattern.RAMP_UP, 60)
        assert config["type"] == "ramp_up"
        multipliers = config["task_rate_multiplier"]
        # Ramp up should have increasing multipliers
        assert multipliers[0] < multipliers[-1]

    def test_get_load_pattern_config_burst(self):
        """Test burst load pattern configuration."""
        config = get_load_pattern_config(LoadPattern.BURST, 60)
        assert config["type"] == "burst"
        multipliers = config["task_rate_multiplier"]
        # Burst should have some values > 1.0
        assert any(m > 1.0 for m in multipliers)

    def test_get_load_pattern_config_peak_hours(self):
        """Test peak_hours load pattern configuration."""
        config = get_load_pattern_config(LoadPattern.PEAK_HOURS, 60)
        assert config["type"] == "peak_hours"
        multipliers = config["task_rate_multiplier"]
        intervals = config["intervals"]
        assert len(multipliers) == len(intervals)

    def test_sustained_overload_occupies_eighty_percent_of_run(self):
        config = get_load_pattern_config(LoadPattern.SUSTAINED_OVERLOAD, 60)
        assert config["task_rate_multiplier"] == [1.0, 3.0, 1.0]
        assert config["intervals"] == [360.0, 2880.0, 360.0]

    def test_load_pattern_config_is_file_driven(self, tmp_path, monkeypatch):
        """Load pattern presets should be configurable via JSON file override."""
        custom_file = tmp_path / "patterns.json"
        custom_file.write_text(
            json.dumps(
                {
                    "steady": {
                        "description": "custom steady",
                        "multipliers": [1.0]
                    },
                    "burst": {
                        "description": "custom burst",
                        "multipliers": [1.0, 9.0, 1.0]
                    }
                }
            ),
            encoding="utf-8",
        )

        monkeypatch.setenv("EISIM_LOAD_PATTERNS_FILE", str(custom_file))
        clear_pattern_presets_cache()
        try:
            config = get_load_pattern_config(LoadPattern.BURST, 10)
            assert config["description"] == "custom burst"
            assert config["task_rate_multiplier"] == [1.0, 9.0, 1.0]
            assert sum(config["intervals"]) == pytest.approx(600.0, rel=1e-6)
        finally:
            monkeypatch.delenv("EISIM_LOAD_PATTERNS_FILE", raising=False)
            clear_pattern_presets_cache()


class TestStressTestConfig:
    """Tests for StressTestConfig dataclass."""

    def test_default_config(self):
        """Test default configuration values."""
        config = StressTestConfig()
        assert config.pricing_models == ["DDPG", "Stackelberg", "Lyapunov", "Load-Proportional"]
        assert config.topologies == ["C"]
        assert config.server_configs == ["heterogeneous"]
        assert config.load_pattern == LoadPattern.STEADY
        assert config.seed == 42
        assert config.parallel_limit == 1

    def test_config_with_custom_values(self):
        """Test configuration with custom values."""
        config = StressTestConfig(
            name="Custom Test",
            pricing_models=["DDPG", "Stackelberg"],
            topologies=["C", "H", "D"],
            server_configs=["homogeneous", "heterogeneous"],
            server_counts=[50, 100],
            device_counts=[1000, 2000],
            durations=[30, 60],
            load_pattern=LoadPattern.BURST,
            seed=123,
            parallel_limit=2,
        )
        assert config.name == "Custom Test"
        assert len(config.pricing_models) == 2
        assert len(config.topologies) == 3
        assert config.load_pattern == LoadPattern.BURST
        assert config.seed == 123

    def test_generate_combinations(self):
        """Test experiment combination generation."""
        config = StressTestConfig(
            pricing_models=["DDPG", "Stackelberg"],
            topologies=["C", "H"],
            server_configs=["heterogeneous"],
            server_counts=[100],
            device_counts=[1000],
            durations=[60],
        )
        combinations = config.generate_combinations()
        # 2 pricing_models * 2 topologies * 1 server_config * 1 server_count * 1 device_count * 1 duration = 4
        assert len(combinations) == 4

        # Verify structure of each combination
        for combo in combinations:
            assert "pricing_model" in combo
            assert "topology" in combo
            assert "heterogeneous" in combo
            assert "server_count" in combo
            assert "device_count" in combo
            assert "duration" in combo
            assert "seed" in combo
            assert "_combination_key" in combo

    def test_get_total_experiments(self):
        """Test total experiment count calculation."""
        config = StressTestConfig(
            pricing_models=["DDPG", "Stackelberg", "Lyapunov"],
            topologies=["C", "H"],
            server_configs=["homogeneous", "heterogeneous"],
            server_counts=[20, 100],
            device_counts=[1000],
            durations=[60],
        )
        # 3 * 2 * 2 * 2 * 1 * 1 = 24
        assert config.get_total_experiments() == 24


class TestMetricsSummary:
    """Tests for MetricsSummary dataclass."""

    def test_from_values_empty(self):
        """Test creating summary from empty values."""
        summary = MetricsSummary.from_values([])
        assert summary.mean == 0.0
        assert summary.std == 0.0
        assert summary.min == 0.0
        assert summary.max == 0.0

    def test_from_values_single(self):
        """Test creating summary from single value."""
        summary = MetricsSummary.from_values([5.0])
        assert summary.mean == 5.0
        assert summary.std == 0.0
        assert summary.min == 5.0
        assert summary.max == 5.0

    def test_from_values_multiple(self):
        """Test creating summary from multiple values."""
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        summary = MetricsSummary.from_values(values)
        assert summary.mean == 3.0
        assert summary.min == 1.0
        assert summary.max == 5.0
        assert summary.std > 0


class TestExperimentMetrics:
    """Tests for ExperimentMetrics dataclass."""

    def test_default_metrics(self):
        """Test default metrics values."""
        metrics = ExperimentMetrics(experiment_id="test-1", config={})
        assert metrics.experiment_id == "test-1"
        assert metrics.success_rate == 0.0
        assert metrics.avg_execution_delay == 0.0
        assert metrics.energy_consumption == 0.0
        assert metrics.total_profit == 0.0

    def test_metrics_with_values(self):
        """Test metrics with custom values."""
        metrics = ExperimentMetrics(
            experiment_id="test-2",
            config={},
            success_rate=95.5,
            avg_execution_delay=0.125,
            energy_consumption=150.5,
            total_profit=12500.0,
            total_tasks=10000,
            avg_cpu_utilization=45.2,
            network_traffic_mb=1024.0,
        )
        assert metrics.success_rate == 95.5
        assert metrics.avg_execution_delay == 0.125
        assert metrics.total_profit == 12500.0
        assert metrics.total_tasks == 10000
        assert metrics.avg_cpu_utilization == 45.2


class TestStressTestManager:
    """Tests for StressTestManager class."""

    def test_create_stress_test(self):
        """Test creating a new stress test."""
        manager = StressTestManager()
        config = StressTestConfig(name="Test Run")
        test_id = manager.create_stress_test(config)

        assert test_id is not None
        assert len(test_id) > 0

        # Verify it's retrievable
        retrieved = manager.get_stress_test(test_id)
        assert retrieved is not None
        assert retrieved.name == "Test Run"

    def test_list_stress_tests(self):
        """Test listing stress tests."""
        manager = StressTestManager()

        # Create multiple tests
        for i in range(3):
            config = StressTestConfig(name=f"Test {i}")
            manager.create_stress_test(config)

        tests = manager.list_stress_tests()
        assert len(tests) == 3

    def test_update_experiment_status(self):
        """Test updating experiment status."""
        manager = StressTestManager()
        config = StressTestConfig(name="Status Test")
        test_id = manager.create_stress_test(config)

        # Update status
        manager.update_experiment_status(test_id, "exp-1", "running")
        manager.update_experiment_status(test_id, "exp-2", "completed")

        progress = manager.get_progress(test_id)
        assert progress["experiments"]["exp-1"] == "running"
        assert progress["experiments"]["exp-2"] == "completed"

    def test_get_progress(self):
        """Test getting progress information."""
        manager = StressTestManager()
        config = StressTestConfig(
            pricing_models=["DDPG"],
            topologies=["C"],
            server_configs=["heterogeneous"],
            server_counts=[100],
            device_counts=[1000],
            durations=[60],
        )
        test_id = manager.create_stress_test(config)

        progress = manager.get_progress(test_id)
        assert progress["total"] == 1
        assert progress["completed"] == 0
        assert progress["running"] == 0
        assert progress["failed"] == 0
        assert progress["queued"] == 1
        assert progress["progress_pct"] == 0

    def test_get_progress_not_found(self):
        """Test getting progress for non-existent test."""
        manager = StressTestManager()
        progress = manager.get_progress("non-existent-id")
        assert "error" in progress

    def test_add_experiment_metrics(self):
        """Test adding experiment metrics."""
        manager = StressTestManager()
        config = StressTestConfig(name="Metrics Test")
        test_id = manager.create_stress_test(config)

        metrics = ExperimentMetrics(
            experiment_id="exp-1",
            config={},
            success_rate=92.5,
            total_profit=10000.0,
        )
        manager.add_experiment_result(test_id, metrics)

        results = manager.get_results(test_id)
        assert "experiments" in results
        assert len(results["experiments"]) == 1

    def test_rank_experiments(self):
        """Test experiment ranking."""
        manager = StressTestManager()
        config = StressTestConfig(name="Ranking Test")
        test_id = manager.create_stress_test(config)

        # Add multiple experiments with different metrics
        metrics1 = ExperimentMetrics(
            experiment_id="exp-1",
            config={"pricing_model": "DDPG", "topology": "C", "heterogeneous": True, "server_count": 20, "device_count": 1000},
            success_rate=90.0,
            total_profit=10000.0,
            avg_execution_delay=0.2,
            energy_consumption=100.0,
        )
        metrics2 = ExperimentMetrics(
            experiment_id="exp-2",
            config={"pricing_model": "Load-Proportional", "topology": "C", "heterogeneous": True, "server_count": 20, "device_count": 1000},
            success_rate=95.0,
            total_profit=12000.0,
            avg_execution_delay=0.15,
            energy_consumption=110.0,
        )
        metrics3 = ExperimentMetrics(
            experiment_id="exp-3",
            config={"pricing_model": "Lyapunov", "topology": "C", "heterogeneous": True, "server_count": 20, "device_count": 1000},
            success_rate=88.0,
            total_profit=8000.0,
            avg_execution_delay=0.25,
            energy_consumption=90.0,
        )

        manager.add_experiment_result(test_id, metrics1)
        manager.add_experiment_result(test_id, metrics2)
        manager.add_experiment_result(test_id, metrics3)

        results = manager.get_results(test_id)
        rankings = results.get("rankings", [])
        assert len(rankings) == 3
        # exp-2 should rank highest due to best success rate and profit
        assert rankings[0]["experiment_id"] == "exp-2"


class TestStressTestAPI:
    """Tests for stress test API endpoints."""

    @pytest.fixture
    def client(self):
        """Create a FastAPI test client."""
        import sys, os
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from fastapi.testclient import TestClient
        from main import app
        return TestClient(app)

    def test_create_stress_test_endpoint(self, client):
        """Test POST /api/stress-test/create endpoint."""
        response = client.post(
            "/api/stress-test/create",
            json={
                "name": "API Test",
                "pricing_models": ["DDPG", "Stackelberg"],
                "topologies": ["C"],
                "server_configs": ["heterogeneous"],
                "server_counts": [100],
                "device_counts": [1000],
                "durations": [60],
                "load_pattern": "steady",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "test_id" in data["data"]
        assert data["data"]["total_experiments"] == 2

    def test_list_load_patterns_endpoint(self, client):
        """Test GET /api/stress-test/load-patterns/list endpoint."""
        response = client.get("/api/stress-test/load-patterns/list")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "patterns" in data["data"]
        assert len(data["data"]["patterns"]) >= 4

    def test_invalid_pricing_model(self, client):
        """Test validation of invalid pricing model."""
        response = client.post(
            "/api/stress-test/create",
            json={
                "pricing_models": ["InvalidModel"],
                "topologies": ["C"],
            },
        )
        assert response.status_code == 400

    def test_invalid_topology(self, client):
        """Test validation of invalid topology."""
        response = client.post(
            "/api/stress-test/create",
            json={
                "pricing_models": ["DDPG"],
                "topologies": ["X"],
            },
        )
        assert response.status_code == 400

    def test_unknown_load_pattern_is_rejected(self, client):
        response = client.post(
            "/api/stress-test/create",
            json={"pricing_models": ["DDPG"], "topologies": ["C"], "load_pattern": "bursty"},
        )
        assert response.status_code == 400
        assert "bursty" in response.text


def test_unknown_pattern_definition_is_rejected():
    from services.load_pattern_registry import get_pattern_definition

    with pytest.raises(ValueError, match="bursty"):
        get_pattern_definition("bursty")
