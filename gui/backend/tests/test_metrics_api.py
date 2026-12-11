"""
API integration tests for the metrics system.

These tests verify that:
1. API endpoints return in-memory data for running experiments
2. Success rate doesn't drop to 0% when querying during simulation
3. Finalized experiments read from disk correctly
"""

import asyncio
import os
import sys
import tempfile
import shutil
import pytest
from unittest.mock import patch, MagicMock, AsyncMock, mock_open
from fastapi.testclient import TestClient

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import app, LIVE_METRICS
from services.metrics_manager import metrics_manager, MetricsManager


@pytest.fixture
def client():
    """Create a test client."""
    return TestClient(app)


@pytest.fixture
def temp_output_dir():
    """Create a temporary output directory."""
    temp_dir = tempfile.mkdtemp()
    yield temp_dir
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def mock_experiment_running(temp_output_dir):
    """Mock a running experiment."""
    exp_id = "test-running-exp"

    experiment_data = {
        "id": exp_id,
        "status": "running",
        "config": {"duration": 60},
        "output_dirs": [temp_output_dir, temp_output_dir],
    }

    return exp_id, experiment_data


@pytest.fixture
def mock_experiment_completed(temp_output_dir):
    """Mock a completed experiment."""
    exp_id = "test-completed-exp"

    experiment_data = {
        "id": exp_id,
        "status": "completed",
        "config": {"duration": 60},
        "output_dirs": [temp_output_dir, temp_output_dir],
    }

    return exp_id, experiment_data


class TestLiveMetricsEndpoint:
    """Tests for the POST /api/experiments/{exp_id}/metrics endpoint."""

    def test_post_metrics_updates_manager(self, client):
        """Test that posting metrics updates the metrics manager."""
        exp_id = "test-post-metrics"

        # Clear any existing data
        metrics_manager.remove_experiment(exp_id)
        LIVE_METRICS.pop(exp_id, None)

        metrics_data = {
            "metrics": [
                {"SimTime": 100, "TotalTasks": 50, "FailedDelayTasks": 5, "OffloadedTasks": 10, "TotalExecutionDelay": 25.0, "EnergyWh": 1.0, "marginal_profit": 10.5},
                {"SimTime": 200, "TotalTasks": 110, "FailedDelayTasks": 11, "OffloadedTasks": 22, "TotalExecutionDelay": 55.0, "EnergyWh": 2.5, "marginal_profit": 15.0},
            ]
        }

        response = client.post(f"/api/experiments/{exp_id}/metrics", json=metrics_data)
        assert response.status_code == 200
        assert response.json()["status"] == "success"

        # Verify metrics manager was updated
        assert metrics_manager.has_experiment(exp_id)
        summary = metrics_manager.get_summary(exp_id)
        assert summary["totalTasks"] == 110
        assert summary["tasksFailedDelay"] == 11
        assert summary["tasksSuccessful"] == 99  # 110 - 11
        assert summary["marginalProfit"] == 15.0  # Last point's marginal
        assert summary["cumulativeNetProfit"] == 25.5  # 10.5 + 15.0

        # Verify legacy LIVE_METRICS was also updated
        assert exp_id in LIVE_METRICS
        assert len(LIVE_METRICS[exp_id]) == 2

        # Cleanup
        metrics_manager.remove_experiment(exp_id)
        LIVE_METRICS.pop(exp_id, None)

    def test_post_metrics_calculates_success_rate(self, client):
        """Test that success rate is calculated correctly from posted metrics."""
        exp_id = "test-success-rate"

        # Clear any existing data
        metrics_manager.remove_experiment(exp_id)
        LIVE_METRICS.pop(exp_id, None)

        metrics_data = {
            "metrics": [
                {"SimTime": 100, "TotalTasks": 100, "FailedDelayTasks": 10, "OffloadedTasks": 0, "TotalExecutionDelay": 50.0, "EnergyWh": 1.0},
            ]
        }

        response = client.post(f"/api/experiments/{exp_id}/metrics", json=metrics_data)
        assert response.status_code == 200

        # Verify success rate calculation
        summary = metrics_manager.get_summary(exp_id)
        assert summary["successRate"] == 90.0  # 90/100

        # Cleanup
        metrics_manager.remove_experiment(exp_id)
        LIVE_METRICS.pop(exp_id, None)


class TestObjectiveMetricsEndpoint:
    """Tests for GET /api/experiments/{exp_id}/objectives endpoint."""

    def test_objectives_timeseries_success(self, client):
        """Objective metrics endpoint should return mapped DB timeseries."""
        from main import get_metrics_timeseries as real_get_metrics_timeseries

        exp_id = "objective-exp"
        sample_points = [
            {"sim_time": 10.0, "edge_profit": 100.0, "user_utility": 0.8},
            {"sim_time": 20.0, "edge_profit": 150.0, "user_utility": 0.9},
        ]

        async def fake_get_metrics_timeseries(eid: str):
            assert eid == exp_id
            return sample_points

        with patch("main.get_metrics_timeseries", new=AsyncMock(side_effect=fake_get_metrics_timeseries)):
            response = client.get(f"/api/experiments/{exp_id}/objectives")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert len(payload["data"]) == 2
        first = payload["data"][0]
        assert first["time"] == 10.0
        assert first["profit"] == 100.0
        assert first["avgUserUtility"] == 0.8

    def test_objectives_timeseries_pending_when_empty(self, client):
        """Objective metrics endpoint should return pending when no points exist."""
        exp_id = "objective-empty"

        async def fake_get_metrics_timeseries(_: str):
            return []

        with patch("main.get_metrics_timeseries", new=AsyncMock(side_effect=fake_get_metrics_timeseries)):
            response = client.get(f"/api/experiments/{exp_id}/objectives")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "pending"
        assert payload["data"] == []


class TestTimeseriesEndpoint:
    """Tests for GET /api/queue/{exp_id}/timeseries endpoint."""

    def test_timeseries_from_memory_for_running_experiment(self, client, mock_experiment_running, temp_output_dir):
        """Test that timeseries is fetched from memory for running experiments."""
        exp_id, experiment_data = mock_experiment_running

        # Set up in-memory metrics
        metrics_manager.create_experiment(exp_id, output_dir=temp_output_dir)
        metrics_data = [
            {"SimTime": 100, "TotalTasks": 50, "FailedDelayTasks": 5, "OffloadedTasks": 10, "TotalExecutionDelay": 25.0, "EnergyWh": 1.0},
            {"SimTime": 200, "TotalTasks": 60, "FailedDelayTasks": 6, "OffloadedTasks": 12, "TotalExecutionDelay": 30.0, "EnergyWh": 1.5},
        ]
        metrics_manager.update_metrics(exp_id, metrics_data)

        # Mock the experiment status
        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = experiment_data

            response = client.get(f"/api/queue/{exp_id}/timeseries")

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "success"
            assert len(data["data"]) == 2

            # Verify success rate is calculated correctly
            # First point: 50 tasks, 5 failed = 90% success
            assert data["data"][0]["successRate"] == 90.0
            # Second point: cumulative 110 tasks, 11 failed = 90% success
            assert data["data"][1]["successRate"] == 90.0

        # Cleanup
        metrics_manager.remove_experiment(exp_id)

    def test_timeseries_success_rate_never_zero(self, client, mock_experiment_running, temp_output_dir):
        """Test that timeseries success rate is never 0% when tasks exist."""
        exp_id, experiment_data = mock_experiment_running

        # Set up in-memory metrics with varying failure rates
        metrics_manager.create_experiment(exp_id, output_dir=temp_output_dir)
        metrics_data = [
            {"SimTime": 100, "TotalTasks": 100, "FailedDelayTasks": 5, "OffloadedTasks": 0, "TotalExecutionDelay": 50.0, "EnergyWh": 1.0},
            {"SimTime": 200, "TotalTasks": 100, "FailedDelayTasks": 20, "OffloadedTasks": 0, "TotalExecutionDelay": 50.0, "EnergyWh": 1.0},
            {"SimTime": 300, "TotalTasks": 100, "FailedDelayTasks": 50, "OffloadedTasks": 0, "TotalExecutionDelay": 50.0, "EnergyWh": 1.0},
        ]
        metrics_manager.update_metrics(exp_id, metrics_data)

        # Mock the experiment status
        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = experiment_data

            response = client.get(f"/api/queue/{exp_id}/timeseries")

            assert response.status_code == 200
            data = response.json()

            # Verify success rate is NEVER 0 when we have tasks
            for point in data["data"]:
                if point["totalTasks"] > 0:
                    assert point["successRate"] > 0, f"Success rate was 0 at time {point['time']}"

        # Cleanup
        metrics_manager.remove_experiment(exp_id)


class TestMetricsEndpoint:
    """Tests for GET /api/queue/{exp_id}/metrics endpoint."""

    def test_metrics_from_memory_for_running_experiment(self, client, mock_experiment_running, temp_output_dir):
        """Test that metrics are fetched from memory for running experiments."""
        exp_id, experiment_data = mock_experiment_running

        # Set up in-memory metrics
        metrics_manager.create_experiment(exp_id, output_dir=temp_output_dir)
        metrics_data = [
            {"SimTime": 100, "TotalTasks": 50, "FailedDelayTasks": 5, "OffloadedTasks": 10, "TotalExecutionDelay": 25.0, "EnergyWh": 1.0},
        ]
        metrics_manager.update_metrics(exp_id, metrics_data)

        # Mock the experiment status
        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = experiment_data

            response = client.get(f"/api/queue/{exp_id}/metrics")

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "success"
            assert data["data"]["totalTasks"] == 50
            assert data["data"]["tasksSuccessful"] == 45
            assert data["data"]["successRate"] == 90.0

        # Cleanup
        metrics_manager.remove_experiment(exp_id)

    def test_metrics_completed_resolves_eval_dir_when_index_one_is_models(self, client, temp_output_dir):
        """Completed metrics should still load when output_dirs[1] points to model dir."""
        exp_id = "test-completed-dir-resolution"
        eval_root = os.path.join(temp_output_dir, "eval_root")
        model_root = os.path.join(temp_output_dir, "models_root")
        run_dir = os.path.join(eval_root, "run_1")
        os.makedirs(run_dir, exist_ok=True)
        os.makedirs(model_root, exist_ok=True)

        csv_path = os.path.join(run_dir, "Parallel_simulation_sample.csv")
        with open(csv_path, "w", encoding="utf-8") as f:
            f.write(
                "Number of generated tasks,Tasks successfully executed,Tasks failed (delay),"
                "Total tasks execution delay (s),Average execution delay (s),Total tasks waiting time (s),"
                "Average waiting time (s),Energy consumption of computing nodes (Wh)\n"
            )
            f.write("100,80,20,40,0.5,10,0.125,1000\n")

        experiment_data = {
            "id": exp_id,
            "status": "completed",
            "config": {"duration": 60},
            # Intentionally malformed ordering to emulate local worker override bug.
            "output_dirs": [eval_root, model_root],
        }

        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = experiment_data
            response = client.get(f"/api/queue/{exp_id}/metrics")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["data"]["totalTasks"] == 100
        assert payload["data"]["tasksSuccessful"] == 80

    def test_metrics_completed_parses_sequential_summary_csv(self, client, temp_output_dir):
        """Completed metrics should parse Sequential_simulation.csv outputs."""
        exp_id = "test-completed-sequential"
        eval_root = os.path.join(temp_output_dir, "eval_root")
        run_dir = os.path.join(eval_root, "run_1")
        os.makedirs(run_dir, exist_ok=True)

        csv_path = os.path.join(run_dir, "Sequential_simulation.csv")
        with open(csv_path, "w", encoding="utf-8") as f:
            f.write(
                "Orchestration architecture,Orchestration algorithm,Edge devices count,"
                "Total tasks execution delay (s),Average execution delay (s),Total tasks waiting time (s),"
                "Average waiting time (s),Number of generated tasks,Tasks successfully executed,"
                "Task not executed (No resources available or long waiting time),Tasks failed (delay),"
                "Average CPU usage (%),Average CPU usage (Edge) (%),Energy consumption of computing nodes (Wh),"
                "Average energy consumption (Wh/Computing node),Edge energy consumption (Wh),"
                "Network usage (s), Total network traffic (MBytes),Average bandwidth per task (Mbps),Total Profit\n"
            )
            f.write("EDGE_ONLY,CENTRALIZED,1000,40,0.5,10,0.125,100,80,20,20,12.5,22.5,1500,7.5,500,200,1234.5,33.3,9999\n")

        experiment_data = {
            "id": exp_id,
            "status": "completed",
            "config": {"duration": 60},
            "output_dirs": [eval_root, eval_root],
        }

        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = experiment_data
            response = client.get(f"/api/queue/{exp_id}/metrics")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["data"]["totalTasks"] == 100
        assert payload["data"]["tasksSuccessful"] == 80
        assert payload["data"]["avgCpuUsage"] == 12.5
        assert payload["data"]["totalNetworkTraffic"] == 1234.5

    def test_metrics_completed_prefers_nested_eval_final_run(self, client, temp_output_dir):
        """Completed metrics should read the eval_final timestamp leaf, not a newer train round stage."""
        exp_id = "test-completed-nested-eval-final"
        output_root = os.path.join(temp_output_dir, "output")
        train_run_dir = os.path.join(output_root, "train_round_001", "2026-06-05_10-00-00")
        eval_run_dir = os.path.join(output_root, "eval_final", "2026-06-05_10-30-00")
        os.makedirs(train_run_dir, exist_ok=True)
        os.makedirs(eval_run_dir, exist_ok=True)

        with open(os.path.join(train_run_dir, "Sequential_simulation.csv"), "w", encoding="utf-8") as f:
            f.write(
                "Orchestration architecture,Orchestration algorithm,Edge devices count,"
                "Total tasks execution delay (s),Average execution delay (s),Total tasks waiting time (s),"
                "Average waiting time (s),Number of generated tasks,Tasks successfully executed,"
                "Task not executed (No resources available or long waiting time),Tasks failed (delay),"
                "Average CPU usage (%),Average CPU usage (Edge) (%),Energy consumption of computing nodes (Wh),"
                "Average energy consumption (Wh/Computing node),Edge energy consumption (Wh),"
                "Network usage (s), Total network traffic (MBytes),Average bandwidth per task (Mbps),Total Profit\n"
            )
            f.write("EDGE_ONLY,CENTRALIZED,1000,10,0.2,5,0.1,50,40,10,10,11.0,21.0,500,5.0,200,100,1000.0,22.0,111\n")

        with open(os.path.join(eval_run_dir, "Sequential_simulation.csv"), "w", encoding="utf-8") as f:
            f.write(
                "Orchestration architecture,Orchestration algorithm,Edge devices count,"
                "Total tasks execution delay (s),Average execution delay (s),Total tasks waiting time (s),"
                "Average waiting time (s),Number of generated tasks,Tasks successfully executed,"
                "Task not executed (No resources available or long waiting time),Tasks failed (delay),"
                "Average CPU usage (%),Average CPU usage (Edge) (%),Energy consumption of computing nodes (Wh),"
                "Average energy consumption (Wh/Computing node),Edge energy consumption (Wh),"
                "Network usage (s), Total network traffic (MBytes),Average bandwidth per task (Mbps),Total Profit\n"
            )
            f.write("EDGE_ONLY,CENTRALIZED,1000,40,0.5,10,0.125,100,80,20,20,12.5,22.5,1500,7.5,500,200,1234.5,33.3,9999\n")

        # Make the train stage appear newer than eval_final. The resolver must still prefer eval_final.
        newer = os.path.getmtime(eval_run_dir) + 60
        os.utime(os.path.join(output_root, "train_round_001"), (newer, newer))

        experiment_data = {
            "id": exp_id,
            "status": "completed",
            "config": {"duration": 60},
            "output_dirs": [output_root, output_root],
        }

        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = experiment_data
            response = client.get(f"/api/queue/{exp_id}/metrics")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["data"]["totalTasks"] == 100
        assert payload["data"]["tasksSuccessful"] == 80
        assert payload["data"]["avgCpuUsage"] == 12.5

    def test_timeseries_completed_reads_nested_eval_final_stress_csv(self, client, temp_output_dir):
        """Completed timeseries should read stress CSVs from eval_final timestamp leaves."""
        exp_id = "test-timeseries-nested-eval-final"
        output_root = os.path.join(temp_output_dir, "output")
        eval_run_dir = os.path.join(output_root, "eval_final", "2026-06-05_11-00-00")
        os.makedirs(eval_run_dir, exist_ok=True)

        with open(os.path.join(eval_run_dir, "Sequential_simulation.csv"), "w", encoding="utf-8") as f:
            f.write("ok\n")

        with open(os.path.join(eval_run_dir, "stress_test_metrics_fake.csv"), "w", encoding="utf-8") as f:
            f.write("BinIndex,SimTime,TotalTasks,FailedDelayTasks,OffloadedTasks,TotalExecutionDelay,TotalWaitingTime,EnergyWh\n")
            f.write("0,300,50,5,10,25.0,10.0,1.0\n")
            f.write("1,600,100,10,20,50.0,20.0,2.0\n")

        experiment_data = {
            "id": exp_id,
            "status": "completed",
            "config": {"duration": 60},
            "output_dirs": [output_root, output_root],
        }

        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = experiment_data
            response = client.get(f"/api/queue/{exp_id}/timeseries")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert len(payload["data"]) == 2
        assert payload["data"][-1]["totalTasks"] == 150
        assert payload["data"][-1]["successfulTasks"] == 135

    def test_running_metrics_do_not_read_disk(self, client, mock_experiment_running, temp_output_dir):
        """Running experiments should not read incomplete metrics from disk."""
        exp_id, experiment_data = mock_experiment_running

        # Create a fake run directory with stress metrics
        run_dir = os.path.join(temp_output_dir, "run_1")
        os.makedirs(run_dir, exist_ok=True)
        stress_file = os.path.join(run_dir, "stress_test_metrics_fake.csv")
        with open(stress_file, "w") as f:
            f.write("BinIndex,SimTime,TotalTasks,FailedDelayTasks,OffloadedTasks,TotalExecutionDelay,TotalWaitingTime,EnergyWh\n")
            f.write("0,300,50,5,10,25.0,10.0,1.0\n")

        # Ensure no in-memory metrics
        metrics_manager.remove_experiment(exp_id)
        LIVE_METRICS.pop(exp_id, None)

        # Mock the experiment status
        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status, \
             patch('services.metrics_streamer.get_metrics_history', new_callable=AsyncMock) as mock_stream:
            mock_get_status.return_value = experiment_data
            mock_stream.return_value = []
            response = client.get(f"/api/queue/{exp_id}/metrics")
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "pending"
            assert data["data"] is None

    def test_completed_metrics_falls_back_to_stream_summary_when_csv_missing(self, client, temp_output_dir):
        """Completed metrics endpoint should recover KPI data from Redis stream frames."""
        exp_id = "test-completed-stream-fallback"
        experiment_data = {
            "id": exp_id,
            "status": "completed",
            "config": {"duration": 60},
            # Intentionally no usable run directory / summary CSV.
            "output_dirs": [os.path.join(temp_output_dir, "missing_eval"), os.path.join(temp_output_dir, "missing_eval")],
        }

        stream_frames = [
            {
                "type": "metrics",
                "sim_time": 300.0,
                "tasks_sent": 1000,
                "tasks_failed": 200,
                "offloaded_tasks": 150,
                "execution_delay": 500.0,
                "waiting_time": 120.0,
                "energy_wh": 42.5,
                "avg_cpu_usage": 16.01,
                "avg_cpu_usage_edge": 5.00,
                "cumulative_net_profit": 12345.6,
                "marginal_profit": 78.9,
                "user_utility": 0.456,
                "active_ues": 1000,
            }
        ]

        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status, \
             patch('services.metrics_streamer.get_metrics_history', new_callable=AsyncMock) as mock_stream:
            mock_get_status.return_value = experiment_data
            mock_stream.return_value = stream_frames

            response = client.get(f"/api/queue/{exp_id}/metrics")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["data"]["totalTasks"] == 1000
        assert payload["data"]["tasksSuccessful"] == 800
        assert payload["data"]["tasksFailedDelay"] == 200
        assert payload["data"]["energyConsumption"] == 42.5
        assert payload["data"]["avgCpuUsage"] == 16.01
        assert payload["data"]["avgCpuUsageEdge"] == 5.0
        assert payload["data"]["cumulativeNetProfit"] == 12345.6


class TestExperimentDebugArtifactsEndpoints:
    """Tests for host-side debug path endpoints."""

    def test_get_experiment_exposes_host_debug_paths(self, client):
        exp_id = "exp-debug-paths"
        fake_experiment = {"id": exp_id, "status": "running", "config": {}, "output_dirs": []}

        with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=fake_experiment)):
            response = client.get(f"/api/queue/{exp_id}")

        assert response.status_code == 200
        payload = response.json()
        assert payload["id"] == exp_id
        assert payload["container_log_file"].endswith(f"/data/container_logs/{exp_id}.log")
        assert payload["artifacts_dir"].endswith(f"/data/simulations/{exp_id}")
        assert payload["artifacts_index_file"].endswith(f"/data/simulations/{exp_id}/artifacts.json")

    def test_artifacts_endpoint_returns_host_folder_index(self, client):
        exp_id = "exp-artifacts-index"
        fake_experiment = {
            "id": exp_id,
            "status": "completed",
            "config": {},
            "output_dirs": ["/tmp/eval_a", "/tmp/eval_b"],
        }

        with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=fake_experiment)), \
             patch("main.os.path.isdir", return_value=True), \
             patch("main.os.listdir", return_value=["artifacts.json", "container.log", "output"]):
            response = client.get(f"/api/queue/{exp_id}/artifacts")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        data = payload["data"]
        assert data["exists"] is True
        assert data["entries"] == ["artifacts.json", "container.log", "output"]
        assert data["path"].endswith(f"/data/simulations/{exp_id}")
        assert data["container_log_file"].endswith(f"/data/container_logs/{exp_id}.log")
        assert data["output_dirs"] == ["/tmp/eval_a", "/tmp/eval_b"]

    def test_queue_summary_endpoint_returns_overload_evidence(self, client):
        exp_id = "exp-queue-evidence"
        fake_experiment = {"id": exp_id, "status": "completed", "config": {}, "output_dirs": []}
        rows = [{"scope_type": "system", "scope_id": "all", "average_queue_mi": 400.5}]

        with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=fake_experiment)), \
             patch("main.get_queue_summaries", new=AsyncMock(return_value=rows)):
            response = client.get(f"/api/queue/{exp_id}/queue-summary")

        assert response.status_code == 200
        payload = response.json()["data"]
        assert payload["primary_measure"] == "queued_mi"
        assert payload["persistence_window"] == "configured peak-load interval only"
        assert payload["summaries"] == rows

    def test_container_log_file_endpoint_returns_tail(self, client):
        exp_id = "exp-log-tail"
        content = "".join(f"line-{i}\n" for i in range(250))

        with patch("main.os.path.exists", return_value=True), \
             patch("builtins.open", mock_open(read_data=content)):
            response = client.get(f"/api/queue/{exp_id}/container-log-file")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        data = payload["data"]
        assert data["exists"] is True
        assert data["path"].endswith(f"/data/container_logs/{exp_id}.log")
        assert len(data["tail"]) == 200
        assert data["tail"][0] == "line-50"
        assert data["tail"][-1] == "line-249"


class TestExperimentLogFallbackEndpoints:
    """Tests for Redis->host-file log fallback behavior."""

    def test_snapshot_falls_back_to_container_log_file(self, client):
        exp_id = "exp-snapshot-log-fallback"
        fake_experiment = {"id": exp_id, "status": "completed", "config": {}, "output_dirs": []}
        content = "bridge-ready\nscheduler-attached\nsim-finished\n"

        with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=fake_experiment)), \
             patch("main.metrics_streamer.get_logs_for_experiment", new=AsyncMock(return_value=[])), \
             patch("main.get_metrics_timeseries", new=AsyncMock(return_value=[])), \
             patch("main.get_experiment_metrics", new=AsyncMock(return_value={"status": "pending"})), \
             patch("main.get_experiment_profit", new=AsyncMock(return_value={"status": "pending", "data": []})), \
             patch("main.os.path.exists", return_value=True), \
             patch("builtins.open", mock_open(read_data=content)):
            response = client.get(f"/api/queue/{exp_id}/snapshot")

        assert response.status_code == 200
        payload = response.json()
        assert payload["logs"] == ["bridge-ready", "scheduler-attached", "sim-finished"]
        assert payload["meta"]["container_log_file"].endswith(f"/data/container_logs/{exp_id}.log")

    def test_logs_endpoint_falls_back_to_container_log_file(self, client):
        exp_id = "exp-logs-log-fallback"
        fake_experiment = {"id": exp_id, "status": "completed", "config": {}, "output_dirs": []}
        content = "line-a\nline-b\nline-c\n"

        with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=fake_experiment)), \
             patch("main.metrics_streamer.get_logs_for_experiment", new=AsyncMock(return_value=[])), \
             patch("main.os.path.exists", return_value=True), \
             patch("builtins.open", mock_open(read_data=content)):
            response = client.get(f"/api/queue/{exp_id}/logs")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["logs"] == ["line-a", "line-b", "line-c"]

    def test_logs_endpoint_uses_redis_when_available(self, client):
        exp_id = "exp-logs-redis"
        fake_experiment = {"id": exp_id, "status": "running", "config": {}, "output_dirs": []}
        redis_logs = ["stream-1", "stream-2"]

        with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=fake_experiment)), \
             patch("main.metrics_streamer.get_logs_for_experiment", new=AsyncMock(return_value=redis_logs)), \
             patch("main._read_container_log_tail", return_value=["file-log"]):
            response = client.get(f"/api/queue/{exp_id}/logs")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["logs"] == redis_logs


class TestSuccessRateStabilityAPI:
    """
    API tests specifically for success rate stability.

    Key requirement: Success rate should NEVER drop to 0% during simulation
    when there are tasks being processed.
    """

    def test_success_rate_stable_across_updates(self, client, mock_experiment_running, temp_output_dir):
        """Test that success rate remains stable across multiple metric updates."""
        exp_id, experiment_data = mock_experiment_running

        # Set up metrics manager
        metrics_manager.create_experiment(exp_id, output_dir=temp_output_dir)

        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = experiment_data

            all_metrics = []

            # Simulate metrics being sent over time
            for i in range(5):
                batch = {
                    "SimTime": (i + 1) * 100,
                    "TotalTasks": 20,
                    "FailedDelayTasks": 2,
                    "OffloadedTasks": 5,
                    "TotalExecutionDelay": 10.0,
                    "EnergyWh": 0.5
                }
                all_metrics.append(batch)

                # Post metrics
                response = client.post(f"/api/experiments/{exp_id}/metrics", json={"metrics": all_metrics})
                assert response.status_code == 200

                # Query timeseries
                ts_response = client.get(f"/api/queue/{exp_id}/timeseries")
                assert ts_response.status_code == 200

                ts_data = ts_response.json()
                if ts_data["status"] == "success" and ts_data["data"]:
                    for point in ts_data["data"]:
                        # Success rate should NEVER be 0 when we have tasks
                        if point["totalTasks"] > 0:
                            assert point["successRate"] > 0, \
                                f"Success rate dropped to 0 at iteration {i}, time {point['time']}"
                            # With 10% failure rate per batch, cumulative should be ~90%
                            assert point["successRate"] >= 85.0, \
                                f"Success rate dropped unexpectedly to {point['successRate']}%"

        # Cleanup
        metrics_manager.remove_experiment(exp_id)
        LIVE_METRICS.pop(exp_id, None)

    def test_success_rate_never_resets_on_new_data(self, client, mock_experiment_running, temp_output_dir):
        """Test that success rate doesn't reset to 0% when new data arrives."""
        exp_id, experiment_data = mock_experiment_running

        metrics_manager.create_experiment(exp_id, output_dir=temp_output_dir)

        with patch('services.queue_manager.get_experiment_status', new_callable=AsyncMock) as mock_get_status:
            mock_get_status.return_value = experiment_data

            # First batch with high success
            batch1 = [
                {"SimTime": 100, "TotalTasks": 100, "FailedDelayTasks": 5, "OffloadedTasks": 0, "TotalExecutionDelay": 50.0, "EnergyWh": 1.0},
            ]
            client.post(f"/api/experiments/{exp_id}/metrics", json={"metrics": batch1})

            # Verify success rate
            response1 = client.get(f"/api/queue/{exp_id}/metrics")
            assert response1.json()["data"]["successRate"] == 95.0

            # Add more data
            batch2 = batch1 + [
                {"SimTime": 200, "TotalTasks": 100, "FailedDelayTasks": 10, "OffloadedTasks": 0, "TotalExecutionDelay": 50.0, "EnergyWh": 1.0},
            ]
            client.post(f"/api/experiments/{exp_id}/metrics", json={"metrics": batch2})

            # Success rate should be cumulative, not reset
            response2 = client.get(f"/api/queue/{exp_id}/metrics")
            data2 = response2.json()["data"]

            # Cumulative: 200 total, 185 successful = 92.5%
            assert data2["successRate"] > 0, "Success rate dropped to 0"
            assert data2["successRate"] == 92.5, f"Expected 92.5%, got {data2['successRate']}%"

        # Cleanup
        metrics_manager.remove_experiment(exp_id)
        LIVE_METRICS.pop(exp_id, None)


class TestBatchMetricsEndpoint:
    """Tests for GET /api/queue/batch-metrics endpoint."""

    def test_batch_metrics_returns_all_experiments(self, client, temp_output_dir):
        """Test that batch metrics endpoint returns data for all requested experiments."""
        exp_ids = ["batch-test-1", "batch-test-2", "batch-test-3"]

        # Set up metrics for each experiment
        for i, exp_id in enumerate(exp_ids):
            metrics_manager.create_experiment(exp_id, output_dir=temp_output_dir)
            metrics_data = [
                {"SimTime": 100, "TotalTasks": (i + 1) * 50, "FailedDelayTasks": (i + 1) * 5, "OffloadedTasks": 0, "TotalExecutionDelay": 25.0, "EnergyWh": 1.0},
            ]
            metrics_manager.update_metrics(exp_id, metrics_data)

        # Mock experiment statuses
        async def mock_get_status(exp_id):
            return {
                "id": exp_id,
                "status": "running",
                "config": {"duration": 60},
                "output_dirs": [temp_output_dir, temp_output_dir],
            }

        with patch('services.queue_manager.get_experiment_status', side_effect=mock_get_status):
            response = client.get(f"/api/queue/batch-metrics?ids={','.join(exp_ids)}")

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "success"

            # Verify each experiment has data
            for exp_id in exp_ids:
                assert exp_id in data["data"]

        # Cleanup
        for exp_id in exp_ids:
            metrics_manager.remove_experiment(exp_id)


class TestHistoryEndpoint:
    """Tests for GET /api/experiments/history endpoint."""

    def test_history_returns_all_experiments(self, client):
        """History endpoint should return all experiments."""
        fake_experiments = [
            {
                "id": f"hist-{i}",
                "status": "completed",
                "config": {"topology": "C", "server_count": 20, "pricing_model": "DDPG",
                           "duration": 60, "device_count": 1000,
                           "experiment_name": f"baseline-{i}", "campaign_name": "figure-4"},
                "created_at": "2025-01-01T00:00:00",
            }
            for i in range(5)
        ]

        async def fake_db_get_all(limit=500):
            return fake_experiments

        async def fake_highlights(ids):
            return {}

        with patch("main.db_get_all_experiments", new=AsyncMock(side_effect=fake_db_get_all)), \
             patch("main.get_experiment_highlights", new=AsyncMock(side_effect=fake_highlights)):
            response = client.get("/api/experiments/history")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert len(payload["data"]) == 5
        assert payload["data"][0]["experimentName"] == "baseline-0"
        assert payload["data"][0]["campaignName"] == "figure-4"

    def test_history_includes_metrics_highlights(self, client):
        """History should include maxProfit/avgUtility when available."""
        fake_experiments = [
            {"id": "hl-1", "status": "completed",
             "config": {"topology": "C", "server_count": 10, "pricing_model": "Stackelberg",
                        "duration": 30, "device_count": 500},
             "created_at": "2025-06-01T12:00:00"},
        ]

        async def fake_db_get_all(limit=500):
            return fake_experiments

        async def fake_highlights(ids):
            return {"hl-1": {"maxProfit": 123.45, "avgUtility": 0.87, "dataPoints": 42}}

        with patch("main.db_get_all_experiments", new=AsyncMock(side_effect=fake_db_get_all)), \
             patch("main.get_experiment_highlights", new=AsyncMock(side_effect=fake_highlights)):
            response = client.get("/api/experiments/history")

        assert response.status_code == 200
        item = response.json()["data"][0]
        assert item["maxProfit"] == 123.45
        assert item["avgUtility"] == 0.87
        assert item["dataPoints"] == 42

    def test_history_handles_empty_database(self, client):
        """History should return empty list for empty DB."""
        async def fake_db_get_all(limit=500):
            return []

        with patch("main.db_get_all_experiments", new=AsyncMock(side_effect=fake_db_get_all)):
            response = client.get("/api/experiments/history")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["data"] == []

    def test_history_does_not_hang_with_many_experiments(self, client):
        """History should return quickly even with 500 experiments."""
        import time

        fake_experiments = [
            {"id": f"perf-{i}", "status": "completed",
             "config": {"topology": "C", "server_count": 20, "pricing_model": "DDPG"},
             "created_at": "2025-01-01T00:00:00"}
            for i in range(500)
        ]

        async def fake_db_get_all(limit=500):
            return fake_experiments

        async def fake_highlights(ids):
            return {}

        with patch("main.db_get_all_experiments", new=AsyncMock(side_effect=fake_db_get_all)), \
             patch("main.get_experiment_highlights", new=AsyncMock(side_effect=fake_highlights)):
            start = time.time()
            response = client.get("/api/experiments/history")
            elapsed = time.time() - start

        assert response.status_code == 200
        assert elapsed < 5.0, f"History endpoint took {elapsed:.2f}s, expected < 5s"
        assert len(response.json()["data"]) == 500

    def test_history_includes_duration_and_device_count(self, client):
        """History response should propagate duration and deviceCount from config."""
        fake_experiments = [
            {"id": "cfg-1", "status": "completed",
             "config": {"topology": "C", "server_count": 20, "pricing_model": "DDPG",
                        "duration": 120, "device_count": 2000},
             "created_at": "2025-01-01T00:00:00"},
        ]

        async def fake_db_get_all(limit=500):
            return fake_experiments

        async def fake_highlights(ids):
            return {}

        with patch("main.db_get_all_experiments", new=AsyncMock(side_effect=fake_db_get_all)), \
             patch("main.get_experiment_highlights", new=AsyncMock(side_effect=fake_highlights)):
            response = client.get("/api/experiments/history")

        item = response.json()["data"][0]
        assert item["duration"] == 120
        assert item["deviceCount"] == 2000

    def test_history_includes_backend_target_metadata(self, client):
        """History should include backend target metadata from config."""
        fake_experiments = [
            {"id": "target-1", "status": "completed",
             "config": {
                 "topology": "C",
                 "server_count": 20,
                 "pricing_model": "DDPG",
                 "target": "remote",
                 "target_name": "GPU Node A",
                 "target_access_method": "ssh",
                 "target_host": "gpu-a.local",
                 "target_user": "alice",
                 "bastion_host": "jump.local",
             },
             "created_at": "2025-01-01T00:00:00"},
        ]

        async def fake_db_get_all(limit=500):
            return fake_experiments

        async def fake_highlights(ids):
            return {}

        with patch("main.db_get_all_experiments", new=AsyncMock(side_effect=fake_db_get_all)), \
             patch("main.get_experiment_highlights", new=AsyncMock(side_effect=fake_highlights)):
            response = client.get("/api/experiments/history")

        item = response.json()["data"][0]
        assert item["backendTarget"]["name"] == "GPU Node A"
        assert item["backendTarget"]["mode"] == "remote"
        assert item["backendTarget"]["accessMethod"] == "ssh"
        assert item["backendTarget"]["host"] == "gpu-a.local"

    def test_history_backend_target_from_backend_target_dict(self, client):
        """History should read backend target from backend_target dict (snake_case)."""
        fake_experiments = [
            {"id": "bt-1", "status": "completed",
             "config": {
                 "topology": "C",
                 "server_count": 20,
                 "pricing_model": "DDPG",
                 "backend_target": {
                     "id": "remote-gpu-1",
                     "name": "GPU Cluster B",
                     "mode": "remote",
                     "access_method": "ssh",
                     "target_host": "gpu-b.cluster.local",
                     "target_user": "bob",
                     "bastion_host": "jump.cluster.local",
                     "remote_dir": "/home/bob/eisim",
                 },
             },
             "created_at": "2025-01-01T00:00:00"},
        ]

        async def fake_db_get_all(limit=500):
            return fake_experiments

        async def fake_highlights(ids):
            return {}

        with patch("main.db_get_all_experiments", new=AsyncMock(side_effect=fake_db_get_all)), \
             patch("main.get_experiment_highlights", new=AsyncMock(side_effect=fake_highlights)):
            response = client.get("/api/experiments/history")

        item = response.json()["data"][0]
        bt = item["backendTarget"]
        assert bt["id"] == "remote-gpu-1"
        assert bt["name"] == "GPU Cluster B"
        assert bt["mode"] == "remote"
        assert bt["accessMethod"] == "ssh"
        assert bt["host"] == "gpu-b.cluster.local"
        assert bt["user"] == "bob"
        assert bt["bastionHost"] == "jump.cluster.local"
        assert bt["remoteDir"] == "/home/bob/eisim"

    def test_history_backend_target_camel_case_fallback(self, client):
        """History should accept backend_target with camelCase keys (legacy)."""
        fake_experiments = [
            {"id": "camel-1", "status": "completed",
             "config": {
                 "topology": "C",
                 "backend_target": {
                     "name": "Legacy Target",
                     "mode": "remote",
                     "targetHost": "legacy.host",
                     "targetUser": "alice",
                 },
             },
             "created_at": "2025-01-01T00:00:00"},
        ]

        async def fake_db_get_all(limit=500):
            return fake_experiments

        async def fake_highlights(ids):
            return {}

        with patch("main.db_get_all_experiments", new=AsyncMock(side_effect=fake_db_get_all)), \
             patch("main.get_experiment_highlights", new=AsyncMock(side_effect=fake_highlights)):
            response = client.get("/api/experiments/history")

        item = response.json()["data"][0]
        bt = item["backendTarget"]
        assert bt["name"] == "Legacy Target"
        assert bt["mode"] == "remote"
        assert bt["host"] == "legacy.host"
        assert bt["user"] == "alice"

    def test_history_gracefully_handles_highlights_error(self, client):
        """History should still return data even if highlights query fails."""
        fake_experiments = [
            {"id": "err-1", "status": "completed",
             "config": {"topology": "C", "server_count": 10, "pricing_model": "DDPG"},
             "created_at": "2025-01-01T00:00:00"},
        ]

        async def fake_db_get_all(limit=500):
            return fake_experiments

        async def fake_highlights(ids):
            raise Exception("DB error")

        with patch("main.db_get_all_experiments", new=AsyncMock(side_effect=fake_db_get_all)), \
             patch("main.get_experiment_highlights", new=AsyncMock(side_effect=fake_highlights)):
            response = client.get("/api/experiments/history")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert len(payload["data"]) == 1
        assert payload["data"][0]["maxProfit"] is None


class TestActiveStatusEndpoint:
    """Tests for GET /api/queue/active-status endpoint."""

    def test_active_status_returns_running_experiments(self, client):
        """Active-status should return running/queued experiments."""
        fake_experiments = [
            {"id": "run-1", "status": "running",
             "config": {"pricing_model": "DDPG", "duration": 60},
             "created_at": "2025-01-01T12:00:00"},
            {"id": "q-1", "status": "queued",
             "config": {"pricing_model": "Stackelberg", "duration": 30},
             "created_at": "2025-01-01T12:01:00"},
        ]

        async def fake_by_statuses(statuses, limit=50):
            return fake_experiments

        with patch("main.get_experiments_by_statuses", new=AsyncMock(side_effect=fake_by_statuses)):
            response = client.get("/api/queue/active-status")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert len(payload["data"]) == 2
        assert payload["data"][0]["id"] == "run-1"
        assert payload["data"][0]["pricingModel"] == "DDPG"

    def test_active_status_returns_empty_when_none_running(self, client):
        """Active-status should return empty list when no running experiments."""
        async def fake_by_statuses(statuses, limit=50):
            return []

        with patch("main.get_experiments_by_statuses", new=AsyncMock(side_effect=fake_by_statuses)):
            response = client.get("/api/queue/active-status")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["data"] == []

    def test_active_status_includes_pricing_model(self, client):
        """Active-status should include the pricing model for each experiment."""
        fake_experiments = [
            {"id": "pm-1", "status": "running",
             "config": {"pricing_model": "Lyapunov", "duration": 45},
             "created_at": "2025-01-01T00:00:00"},
        ]

        async def fake_by_statuses(statuses, limit=50):
            return fake_experiments

        with patch("main.get_experiments_by_statuses", new=AsyncMock(side_effect=fake_by_statuses)):
            response = client.get("/api/queue/active-status")

        assert response.status_code == 200
        item = response.json()["data"][0]
        assert item["pricingModel"] == "Lyapunov"
        assert item["status"] == "running"

    def test_active_status_handles_db_error(self, client):
        """Active-status should gracefully handle DB errors."""
        async def fake_by_statuses(statuses, limit=50):
            raise Exception("DB connection failed")

        with patch("main.get_experiments_by_statuses", new=AsyncMock(side_effect=fake_by_statuses)):
            response = client.get("/api/queue/active-status")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["data"] == []


class TestActiveEndpoint:
    """Tests for GET /api/queue/active endpoint."""

    def test_active_returns_running_and_queued_ids_from_db(self, client):
        fake_experiments = [
            {"id": "run-1", "status": "running"},
            {"id": "q-1", "status": "queued"},
        ]

        async def fake_by_statuses(statuses, limit=200):
            return fake_experiments

        with patch("main.get_experiments_by_statuses", new=AsyncMock(side_effect=fake_by_statuses)):
            response = client.get("/api/queue/active")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["data"] == ["run-1", "q-1"]

    def test_active_returns_empty_on_db_error(self, client):
        async def fake_by_statuses(statuses, limit=200):
            raise Exception("DB error")

        with patch("main.get_experiments_by_statuses", new=AsyncMock(side_effect=fake_by_statuses)):
            response = client.get("/api/queue/active")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert payload["data"] == []


class TestQueueEnqueueBehavior:
    """Regression tests for POST /api/queue behavior."""

    def test_queue_enqueues_single_job_even_with_multiple_iterations(self, client):
        payload = {
            "topology": "C",
            "server_count": 20,
            "heterogeneous": False,
            "iterations": 10,
            "duration": 60,
            "pricing_model": "Lyapunov",
            "execution_mode": "both",
        }

        enqueue_mock = AsyncMock(return_value="exp-single")
        with patch("main.queue_manager.enqueue_experiment", new=enqueue_mock):
            response = client.post("/api/queue", json=payload)

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "queued"
        assert body["exp_id"] == "exp-single"
        assert enqueue_mock.await_count == 1
        sent_payload = enqueue_mock.await_args.args[0]
        assert sent_payload["iterations"] == 10


class TestStreamFallbackMetrics:
    """Tests stream-based fallback for running experiment metrics."""

    def test_metrics_endpoint_uses_stream_fallback_for_running_experiment(self, client):
        exp_id = "stream-live-1"
        fake_experiment = {"id": exp_id, "status": "running", "config": {"duration": 60}, "output_dirs": []}
        fake_frames = [
            {
                "type": "metrics",
                "sim_time": 120,
                "tasks_sent": 1000,
                "tasks_failed": 200,
                "offloaded_tasks": 300,
                "execution_delay": 500.0,
                "waiting_time": 120.0,
                "energy_wh": 250.0,
                "avg_cpu_usage": 14.2,
                "avg_cpu_usage_edge": 4.6,
                "marginal_profit": 10.0,
                "cumulative_net_profit": 1000.0,
                "user_utility": 0.55,
                "active_ues": 420,
            }
        ]

        with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=fake_experiment)), \
             patch("main.metrics_manager.has_experiment", return_value=False), \
             patch("main.metrics_streamer.get_metrics_history", new=AsyncMock(return_value=fake_frames)):
            response = client.get(f"/api/queue/{exp_id}/metrics")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        data = payload["data"]
        assert data["totalTasks"] == 1000
        assert data["tasksSuccessful"] == 800
        assert data["successRate"] == 80.0
        assert data["energyConsumption"] == 250.0
        assert data["avgCpuUsage"] == 14.2
        assert data["avgCpuUsageEdge"] == 4.6
        assert data["cumulativeNetProfit"] == 1000.0

    def test_timeseries_endpoint_uses_stream_fallback_for_running_experiment(self, client):
        exp_id = "stream-live-2"
        fake_experiment = {"id": exp_id, "status": "running", "config": {"duration": 60}, "output_dirs": []}
        fake_frames = [
            {"type": "metrics", "sim_time": 10, "tasks_sent": 100, "tasks_failed": 20, "execution_delay": 30.0, "offloaded_tasks": 40, "energy_wh": 10.0, "avg_cpu_usage": 9.5, "avg_cpu_usage_edge": 3.2, "cumulative_net_profit": 100.0},
            {"type": "metrics", "sim_time": 20, "tasks_sent": 250, "tasks_failed": 30, "execution_delay": 60.0, "offloaded_tasks": 90, "energy_wh": 20.0, "avg_cpu_usage": 12.4, "avg_cpu_usage_edge": 4.1, "cumulative_net_profit": 220.0},
        ]

        with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=fake_experiment)), \
             patch("main.metrics_manager.has_experiment", return_value=False), \
             patch("main.metrics_streamer.get_metrics_history", new=AsyncMock(return_value=fake_frames)):
            response = client.get(f"/api/queue/{exp_id}/timeseries")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        data = payload["data"]
        assert len(data) == 2
        assert data[-1]["totalTasks"] == 250
        assert data[-1]["successfulTasks"] == 220
        assert data[-1]["avgCpuUsage"] == 12.4
        assert data[-1]["avgCpuUsageEdge"] == 4.1
        assert data[-1]["cumulativeNetProfit"] == 220.0


class TestObjectiveMetricsExtended:
    """Extended tests for objective metrics endpoint."""

    def test_objectives_handles_missing_experiment(self, client):
        """Objectives should return pending for non-existent experiment."""
        async def fake_get_metrics_timeseries(eid: str):
            return []

        with patch("main.get_metrics_timeseries", new=AsyncMock(side_effect=fake_get_metrics_timeseries)):
            response = client.get("/api/experiments/nonexistent-exp/objectives")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "pending"
        assert payload["data"] == []

    def test_objectives_handles_db_error(self, client):
        """Objectives should return error status on DB exception."""
        async def fake_get_metrics_timeseries(eid: str):
            raise Exception("Database locked")

        with patch("main.get_metrics_timeseries", new=AsyncMock(side_effect=fake_get_metrics_timeseries)):
            response = client.get("/api/experiments/broken-exp/objectives")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "error"
        assert "Database locked" in payload["message"]

    def test_objectives_with_partial_data(self, client):
        """Objectives should handle points where some fields are None."""
        sample_points = [
            {"sim_time": 10.0, "edge_profit": 50.0, "user_utility": None},
            {"sim_time": 20.0, "edge_profit": None, "user_utility": 0.75},
        ]

        async def fake_get_metrics_timeseries(eid: str):
            return sample_points

        with patch("main.get_metrics_timeseries", new=AsyncMock(side_effect=fake_get_metrics_timeseries)):
            response = client.get("/api/experiments/partial-exp/objectives")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert len(payload["data"]) == 2
        
        first = payload["data"][0]
        assert first["time"] == 10.0
        assert first["profit"] == 50.0
        assert first["avgUserUtility"] is None
        
        second = payload["data"][1]
        assert second["time"] == 20.0
        assert second["profit"] is None
        assert second["avgUserUtility"] == 0.75


class TestStopEndpoint:
    """Tests for POST /api/queue/{exp_id}/stop endpoint."""

    def test_stop_running_experiment_via_queue_manager(self, client):
        """Stop endpoint should succeed when queue manager cancels running job."""
        with patch("main.queue_manager.cancel_experiment", new=AsyncMock(return_value=True)):
            response = client.post("/api/queue/run-exp/stop")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"

    def test_stop_queued_experiment_via_rq_cancel(self, client):
        """Stop endpoint should cancel queued RQ job and persist cancellation."""
        with patch("main.queue_manager.cancel_experiment", new=AsyncMock(return_value=False)), \
             patch("services.task_queue.cancel_simulation_job", return_value=True), \
             patch("services.database.update_experiment_status", new=AsyncMock(return_value=True)), \
             patch("services.database.append_log", new=AsyncMock(return_value=True)):
            response = client.post("/api/queue/queued-exp/stop")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "success"
        assert "cancelled" in payload["message"].lower()

    def test_stop_returns_error_when_cancel_fails(self, client):
        """Stop endpoint should report error when no cancellation path works."""
        with patch("main.queue_manager.cancel_experiment", new=AsyncMock(return_value=False)), \
             patch("services.task_queue.cancel_simulation_job", return_value=False):
            response = client.post("/api/queue/unknown-exp/stop")

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "error"


class TestTargetCheckEndpoint:
    """Tests for POST /api/targets/check endpoint."""

    def test_target_check_local(self, client):
        """Local target check should return reachability and specs."""
        response = client.post("/api/targets/check", json={
            "name": "Local",
            "mode": "local",
            "access_method": "ssh",
        })
        assert response.status_code == 200
        payload = response.json()
        assert "data" in payload
        assert payload["data"]["mode"] == "local"
        assert "reachable" in payload["data"]

    def test_target_check_remote_with_missing_fields(self, client):
        """Remote check without host/user should fail gracefully."""
        response = client.post("/api/targets/check", json={
            "name": "Broken Remote",
            "mode": "remote",
            "access_method": "ssh",
        })
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "error"
        assert payload["data"]["reachable"] is False

    def test_target_check_local_returns_specs(self, client):
        """Local target check should include specs (hostname, cpu_cores, memory, docker)."""
        response = client.post("/api/targets/check", json={
            "name": "Local Machine",
            "mode": "local",
            "access_method": "ssh",
        })
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["reachable"] is True
        assert "specs" in data
        specs = data["specs"]
        assert "hostname" in specs or "os" in specs
        assert "cpu_cores" in specs or "memory_bytes" in specs or "docker" in specs

    def test_target_check_remote_accepts_use_ssh_config_without_user(self, client):
        """With use_ssh_config=True, target_user is optional (host alias used)."""
        if not shutil.which("ssh"):
            pytest.skip("ssh not available")
        # Will likely fail to connect (no real host) but should not return "Missing target_user"
        response = client.post("/api/targets/check", json={
            "name": "SSH Config Host",
            "mode": "remote",
            "access_method": "ssh",
            "target_host": "nonexistent-host-alias",
            "use_ssh_config": True,
        })
        assert response.status_code == 200
        data = response.json()["data"]
        assert "Missing target_user" not in (data.get("message") or "")


# Run tests if executed directly
if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_completed_profit_reads_java_server_price_logs(client, temp_output_dir):
    """Java writes Pricelogs_<scenario>/<serverName>_log.csv, e.g. server-0_log.csv."""
    exp_id = "exp-profit-server-logs"
    pricelogs = os.path.join(temp_output_dir, "Pricelogs_scenario")
    os.makedirs(pricelogs)
    for name, profits in (("server-0", (1.0, 2.0)), ("server-1", (3.0, 4.0))):
        with open(os.path.join(pricelogs, f"{name}_log.csv"), "w") as handle:
            handle.write("SimTime,Profit\n")
            handle.writelines(f"{t},{p}\n" for t, p in zip((10, 20), profits))
    experiment = {"id": exp_id, "status": "completed", "config": {}, "output_dirs": ["x"]}

    with patch("main.queue_manager.get_experiment_status", new=AsyncMock(return_value=experiment)), \
         patch("main._resolve_latest_eval_run_dir", return_value=temp_output_dir):
        response = client.get(f"/api/queue/{exp_id}/profit")

    assert response.json() == {
        "status": "success",
        "data": [{"time": 10.0, "profit": 4.0}, {"time": 20.0, "profit": 10.0}],
    }
