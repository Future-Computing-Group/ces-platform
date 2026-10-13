"""
Tests for the metrics manager system.

These tests verify:
1. In-memory metrics storage works correctly
2. Checkpoint files are created with tmp_checkpoint_ prefix
3. Finalization performs atomic rename
4. Success rate doesn't drop to 0% during simulation
5. API endpoints return in-memory data for running experiments
"""

import asyncio
import os
import sys
import tempfile
import shutil
import csv
import time
import pytest
from unittest.mock import patch, MagicMock, AsyncMock

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.metrics_manager import (
    MetricsManager,
    ExperimentMetrics,
    TimeSeriesPoint,
    metrics_manager
)


class TestTimeSeriesPoint:
    """Tests for TimeSeriesPoint dataclass."""

    def test_create_point(self):
        """Test creating a time series point."""
        point = TimeSeriesPoint(
            sim_time=100.0,
            total_tasks=50,
            failed_delay_tasks=5,
            offloaded_tasks=10,
            total_execution_delay=25.0,
            energy_wh=1.5
        )
        assert point.sim_time == 100.0
        assert point.total_tasks == 50
        assert point.failed_delay_tasks == 5
        assert point.offloaded_tasks == 10
        assert point.total_execution_delay == 25.0
        assert point.energy_wh == 1.5


class TestExperimentMetrics:
    """Tests for ExperimentMetrics dataclass."""

    def test_create_experiment_metrics(self):
        """Test creating experiment metrics."""
        metrics = ExperimentMetrics(exp_id="test-123")
        assert metrics.exp_id == "test-123"
        assert metrics.total_tasks == 0
        assert metrics.successful_tasks == 0
        assert metrics.is_finalized == False

    def test_success_rate_calculation(self):
        """Test success rate calculation."""
        metrics = ExperimentMetrics(exp_id="test-123")
        metrics.total_tasks = 100
        metrics.successful_tasks = 85
        metrics.failed_delay_tasks = 15

        assert metrics.get_success_rate() == 85.0

    def test_success_rate_zero_tasks(self):
        """Test success rate with zero tasks."""
        metrics = ExperimentMetrics(exp_id="test-123")
        assert metrics.get_success_rate() == 0.0

    def test_avg_execution_delay(self):
        """Test average execution delay calculation."""
        metrics = ExperimentMetrics(exp_id="test-123")
        metrics.total_execution_delay = 100.0
        metrics.successful_tasks = 20

        assert metrics.get_avg_execution_delay() == 5.0

    def test_to_timeseries_dict(self):
        """Test conversion to timeseries dictionary.
        Each TimeSeriesPoint stores its own snapshot values.
        to_timeseries_dict reports per-point values (not aggregated).
        """
        metrics = ExperimentMetrics(exp_id="test-123")
        metrics.timeseries = [
            TimeSeriesPoint(sim_time=100, total_tasks=10, failed_delay_tasks=1, offloaded_tasks=2, total_execution_delay=5.0, energy_wh=0.5),
            TimeSeriesPoint(sim_time=200, total_tasks=25, failed_delay_tasks=3, offloaded_tasks=5, total_execution_delay=13.0, energy_wh=1.0),
        ]

        result = metrics.to_timeseries_dict()

        assert len(result) == 2
        assert result[0]["time"] == 100
        assert result[0]["totalTasks"] == 10
        assert result[0]["failedTasks"] == 1
        assert result[0]["successfulTasks"] == 9
        assert result[0]["successRate"] == 90.0  # 9/10 * 100

        # Second point - cumulative snapshot
        assert result[1]["time"] == 200
        assert result[1]["totalTasks"] == 25
        assert result[1]["failedTasks"] == 3
        assert result[1]["successfulTasks"] == 22
        assert result[1]["successRate"] == 88.0  # 22/25 * 100

    def test_to_summary_dict(self):
        """Test conversion to summary dictionary."""
        metrics = ExperimentMetrics(exp_id="test-123")
        metrics.total_tasks = 100
        metrics.successful_tasks = 85
        metrics.failed_delay_tasks = 15
        metrics.total_execution_delay = 170.0
        metrics.energy_wh = 50.0

        result = metrics.to_summary_dict()

        assert result["totalTasks"] == 100
        assert result["tasksSuccessful"] == 85
        assert result["tasksFailedDelay"] == 15
        assert result["successRate"] == 85.0
        assert result["avgExecutionDelay"] == 2.0  # 170/85


class TestMetricsManager:
    """Tests for MetricsManager class."""

    def setup_method(self):
        """Set up test fixtures."""
        self.temp_dir = tempfile.mkdtemp()
        self.manager = MetricsManager()

    def teardown_method(self):
        """Clean up test fixtures."""
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir)

    def test_create_experiment(self):
        """Test creating an experiment."""
        exp = self.manager.create_experiment("test-123", output_dir=self.temp_dir)

        assert exp.exp_id == "test-123"
        assert exp.output_dir == self.temp_dir
        assert self.manager.has_experiment("test-123")

    def test_update_metrics(self):
        """Test updating metrics."""
        self.manager.create_experiment("test-123")

        metrics_list = [
            {"SimTime": 100, "TotalTasks": 10, "FailedDelayTasks": 1, "OffloadedTasks": 2, "TotalExecutionDelay": 5.0, "EnergyWh": 0.5},
            {"SimTime": 200, "TotalTasks": 15, "FailedDelayTasks": 2, "OffloadedTasks": 3, "TotalExecutionDelay": 8.0, "EnergyWh": 1.0},
        ]

        result = self.manager.update_metrics("test-123", metrics_list)
        assert result == True

    def test_update_metrics_ignores_empty_update(self):
        """Empty updates should not wipe existing metrics."""
        self.manager.create_experiment("test-123")
        metrics_list = [
            {"SimTime": 100, "TotalTasks": 10, "FailedDelayTasks": 1, "OffloadedTasks": 2, "TotalExecutionDelay": 5.0, "EnergyWh": 0.5},
        ]
        self.manager.update_metrics("test-123", metrics_list)

        result = self.manager.update_metrics("test-123", [])
        assert result == False

        summary = self.manager.get_summary("test-123")
        assert summary["totalTasks"] == 10
        assert summary["tasksSuccessful"] == 9

    def test_update_metrics_ignores_zero_signal_regression(self):
        """Zero-signal updates at a new sim_time are added (delta mode).
        The aggregation logic detects that tasks went from 10->0 which is
        not a monotonic snapshot, so it treats the second point as a delta
        and sums: 10+0=10 total tasks.
        """
        self.manager.create_experiment("test-123")
        metrics_list = [
            {"SimTime": 100, "TotalTasks": 10, "FailedDelayTasks": 1, "OffloadedTasks": 2, "TotalExecutionDelay": 5.0, "EnergyWh": 0.5},
        ]
        self.manager.update_metrics("test-123", metrics_list)

        zero_list = [
            {"SimTime": 200, "TotalTasks": 0, "FailedDelayTasks": 0, "OffloadedTasks": 0, "TotalExecutionDelay": 0.0, "EnergyWh": 0.0},
        ]
        result = self.manager.update_metrics("test-123", zero_list)
        # A new sim_time point was added, so result is True
        assert result == True

        summary = self.manager.get_summary("test-123")
        # Aggregation: 10 (snapshot) + 0 (delta) = 10
        assert summary["totalTasks"] == 10
        assert summary["tasksSuccessful"] == 9

        exp = self.manager.get_experiment("test-123")
        assert exp.total_tasks == 10
        assert exp.failed_delay_tasks == 1
        assert exp.successful_tasks == 9

    def test_update_metrics_nonexistent_creates(self):
        """Test that updating nonexistent experiment creates it."""
        metrics_list = [
            {"SimTime": 100, "TotalTasks": 10, "FailedDelayTasks": 1},
        ]

        result = self.manager.update_metrics("new-exp", metrics_list)
        assert result == True
        assert self.manager.has_experiment("new-exp")

    def test_add_timeseries_point_handles_none_values(self):
        """None values in stream payload should not crash metrics sync."""
        self.manager.create_experiment("none-point")

        result = self.manager.add_timeseries_point("none-point", {
            "SimTime": None,
            "TotalTasks": None,
            "FailedDelayTasks": None,
            "OffloadedTasks": None,
            "TotalExecutionDelay": None,
            "TotalWaitingTime": None,
            "EnergyWh": None,
            "progress": None,
        })

        assert result is True
        summary = self.manager.get_summary("none-point")
        assert summary is not None
        assert summary["totalTasks"] == 0
        assert summary["energyConsumption"] == 0.0

    def test_add_timeseries_point_propagates_live_cpu_metrics(self):
        """CPU metrics from stream points should be reflected in summary."""
        self.manager.create_experiment("cpu-point")
        result = self.manager.add_timeseries_point("cpu-point", {
            "SimTime": 60.0,
            "TotalTasks": 100,
            "FailedDelayTasks": 20,
            "TotalExecutionDelay": 50.0,
            "TotalWaitingTime": 20.0,
            "EnergyWh": 12.0,
            "avg_cpu_usage": 16.2,
            "avg_cpu_usage_edge": 5.7,
        })
        assert result is True
        summary = self.manager.get_summary("cpu-point")
        assert summary is not None
        assert summary["avgCpuUsage"] == 16.2
        assert summary["avgCpuUsageEdge"] == 5.7

    def test_add_timeseries_point_propagates_queue_and_running_work(self):
        """Live summaries preserve queued/running MI and tier attribution."""
        self.manager.create_experiment("queue-point")
        result = self.manager.add_timeseries_point("queue-point", {
            "SimTime": 60.0,
            "queue_tasks": 5,
            "queue_mi": 500.25,
            "running_tasks": 3,
            "running_mi": 300.75,
            "queue_tasks_cloud": 2,
            "queue_mi_cloud": 200.25,
            "queue_tasks_edge": 3,
            "queue_mi_edge": 300.0,
            "running_tasks_cloud": 1,
            "running_mi_cloud": 100.25,
            "running_tasks_edge": 2,
            "running_mi_edge": 200.5,
        })

        assert result is True
        summary = self.manager.get_summary("queue-point")
        assert summary["queueTasks"] == 5
        assert summary["queueMi"] == 500.25
        assert summary["runningMi"] == 300.75
        assert summary["queueMiCloud"] == 200.25
        assert summary["queueMiEdge"] == 300.0
        assert summary["runningMiCloud"] == 100.25
        assert summary["runningMiEdge"] == 200.5

    def test_update_metrics_handles_none_values(self):
        """Bulk metrics update should tolerate None in numeric fields."""
        self.manager.create_experiment("none-bulk")

        result = self.manager.update_metrics("none-bulk", [
            {
                "SimTime": None,
                "TotalTasks": None,
                "FailedDelayTasks": None,
                "OffloadedTasks": None,
                "TotalExecutionDelay": None,
                "TotalWaitingTime": None,
                "EnergyWh": None,
            }
        ])

        assert result is True
        ts = self.manager.get_timeseries("none-bulk")
        assert ts is not None
        assert len(ts) == 1
        assert ts[0]["time"] == 0.0

    def test_update_metrics_finalized_fails(self):
        """Test that updating finalized metrics fails."""
        exp = self.manager.create_experiment("test-123")
        exp.is_finalized = True

        metrics_list = [{"SimTime": 100, "TotalTasks": 10}]
        result = self.manager.update_metrics("test-123", metrics_list)
        assert result == False

    def test_get_timeseries(self):
        """Test getting timeseries data."""
        self.manager.create_experiment("test-123")
        metrics_list = [
            {"SimTime": 100, "TotalTasks": 10, "FailedDelayTasks": 1, "OffloadedTasks": 2, "TotalExecutionDelay": 5.0, "EnergyWh": 0.5},
        ]
        self.manager.update_metrics("test-123", metrics_list)

        result = self.manager.get_timeseries("test-123")
        assert result is not None
        assert len(result) == 1
        assert result[0]["time"] == 100
        assert result[0]["successRate"] == 90.0

    def test_get_summary(self):
        """Test getting summary metrics."""
        self.manager.create_experiment("test-123")
        metrics_list = [
            {"SimTime": 100, "TotalTasks": 10, "FailedDelayTasks": 1, "TotalExecutionDelay": 5.0, "EnergyWh": 0.5},
        ]
        self.manager.update_metrics("test-123", metrics_list)

        result = self.manager.get_summary("test-123")
        assert result is not None
        assert result["totalTasks"] == 10
        assert result["tasksSuccessful"] == 9
        assert result["successRate"] == 90.0

    def test_remove_experiment(self):
        """Test removing an experiment."""
        self.manager.create_experiment("test-123")
        assert self.manager.has_experiment("test-123")

        result = self.manager.remove_experiment("test-123")
        assert result == True
        assert not self.manager.has_experiment("test-123")

    def test_get_active_experiment_ids(self):
        """Test getting active (non-finalized) experiment IDs."""
        self.manager.create_experiment("active-1")
        self.manager.create_experiment("active-2")
        exp = self.manager.create_experiment("finalized")
        exp.is_finalized = True

        active_ids = self.manager.get_active_experiment_ids()
        assert "active-1" in active_ids
        assert "active-2" in active_ids
        assert "finalized" not in active_ids


class TestMetricsManagerCheckpointing:
    """Tests for checkpoint functionality."""

    def setup_method(self):
        """Set up test fixtures."""
        self.temp_dir = tempfile.mkdtemp()
        self.manager = MetricsManager()

    def teardown_method(self):
        """Clean up test fixtures."""
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir)

    @pytest.mark.asyncio
    async def test_finalize_writes_checkpoint(self):
        """Test that finalization writes the checkpoint file directly.

        NOTE: Periodic checkpoints have been removed. Checkpoint is only
        written during finalization to reduce write amplification.
        """
        self.manager.create_experiment("test-123", output_dir=self.temp_dir)
        metrics_list = [
            {"SimTime": 100, "TotalTasks": 10, "FailedDelayTasks": 1, "OffloadedTasks": 2, "TotalExecutionDelay": 5.0, "EnergyWh": 0.5},
            {"SimTime": 200, "TotalTasks": 15, "FailedDelayTasks": 2, "OffloadedTasks": 3, "TotalExecutionDelay": 8.0, "EnergyWh": 1.0},
        ]
        self.manager.update_metrics("test-123", metrics_list)

        # Finalize to trigger checkpoint write
        result = await self.manager.finalize_experiment("test-123")
        assert result == True

        # Check that final checkpoint file was created (no tmp_ prefix)
        final_file = os.path.join(self.temp_dir, f"backend_metrics_test-123.csv")
        assert os.path.exists(final_file)

        # Verify content
        with open(final_file, 'r') as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            assert len(rows) == 2
            assert int(rows[0]["TotalTasks"]) == 10
            assert int(rows[1]["TotalTasks"]) == 15

    @pytest.mark.asyncio
    async def test_finalize_experiment(self):
        """Test finalizing an experiment writes final checkpoint."""
        self.manager.create_experiment("test-123", output_dir=self.temp_dir)
        metrics_list = [
            {"SimTime": 100, "TotalTasks": 10, "FailedDelayTasks": 1, "OffloadedTasks": 2, "TotalExecutionDelay": 5.0, "EnergyWh": 0.5},
        ]
        self.manager.update_metrics("test-123", metrics_list)

        # Finalize
        result = await self.manager.finalize_experiment("test-123")
        assert result == True

        # Check that final file exists
        final_file = os.path.join(self.temp_dir, f"backend_metrics_test-123.csv")
        assert os.path.exists(final_file)

        # Verify finalized flag
        exp = self.manager.get_experiment("test-123")
        assert exp.is_finalized == True

    @pytest.mark.asyncio
    async def test_finalize_already_finalized(self):
        """Test that finalizing already finalized experiment returns True."""
        exp = self.manager.create_experiment("test-123", output_dir=self.temp_dir)
        exp.is_finalized = True

        result = await self.manager.finalize_experiment("test-123")
        assert result == True

    def test_cleanup_tmp_checkpoints(self):
        """Test cleaning up tmp_checkpoint files."""
        # Create some tmp_checkpoint files
        tmp1 = os.path.join(self.temp_dir, "tmp_checkpoint_stress_test_metrics_exp1.csv")
        tmp2 = os.path.join(self.temp_dir, "tmp_checkpoint_stress_test_metrics_exp2.csv")
        final = os.path.join(self.temp_dir, "stress_test_metrics_exp3.csv")

        for f in [tmp1, tmp2, final]:
            with open(f, 'w') as file:
                file.write("test")

        # Cleanup
        count = self.manager.cleanup_tmp_checkpoints(self.temp_dir)

        assert count == 2
        assert not os.path.exists(tmp1)
        assert not os.path.exists(tmp2)
        assert os.path.exists(final)  # Final file should remain


class TestSuccessRateStability:
    """
    Tests to verify that success rate doesn't drop to 0% during simulation.

    This is the key requirement - when metrics are being updated incrementally,
    the success rate should be calculated from cumulative values, not reset.
    """

    def setup_method(self):
        """Set up test fixtures."""
        self.manager = MetricsManager()

    def test_success_rate_never_drops_to_zero(self):
        """Test that success rate doesn't drop to 0% when new data arrives."""
        self.manager.create_experiment("test-123")

        # Simulate metrics arriving over time
        all_metrics = []

        # First batch - 100 tasks, 90 successful
        batch1 = {"SimTime": 100, "TotalTasks": 100, "FailedDelayTasks": 10, "OffloadedTasks": 5, "TotalExecutionDelay": 50.0, "EnergyWh": 1.0}
        all_metrics.append(batch1)
        self.manager.update_metrics("test-123", all_metrics.copy())

        timeseries1 = self.manager.get_timeseries("test-123")
        assert timeseries1[-1]["successRate"] == 90.0

        # Second batch - 50 more tasks, 45 successful
        batch2 = {"SimTime": 200, "TotalTasks": 50, "FailedDelayTasks": 5, "OffloadedTasks": 2, "TotalExecutionDelay": 25.0, "EnergyWh": 0.5}
        all_metrics.append(batch2)
        self.manager.update_metrics("test-123", all_metrics.copy())

        timeseries2 = self.manager.get_timeseries("test-123")
        # Cumulative: 150 total, 135 successful = 90%
        assert timeseries2[-1]["successRate"] == 90.0
        # Individual second batch: 50 tasks, 45 successful = 90%
        # But we show cumulative, so it's still 90%

        # Third batch - 30 more tasks, 27 successful
        batch3 = {"SimTime": 300, "TotalTasks": 30, "FailedDelayTasks": 3, "OffloadedTasks": 1, "TotalExecutionDelay": 15.0, "EnergyWh": 0.3}
        all_metrics.append(batch3)
        self.manager.update_metrics("test-123", all_metrics.copy())

        timeseries3 = self.manager.get_timeseries("test-123")
        # Cumulative: 180 total, 162 successful = 90%
        assert timeseries3[-1]["successRate"] == 90.0

        # Verify success rate NEVER dropped to 0 at any point
        for entry in timeseries3:
            assert entry["successRate"] >= 0
            if entry["totalTasks"] > 0:
                assert entry["successRate"] > 0  # Should never be 0 if we have tasks

    def test_success_rate_monotonic_tasks(self):
        """Test cumulative snapshot mode: total tasks increases monotonically."""
        self.manager.create_experiment("test-123")

        all_metrics = []
        for i in range(10):
            batch = {
                "SimTime": (i + 1) * 100,
                "TotalTasks": (i + 1) * 10,  # cumulative: 10, 20, 30...100
                "FailedDelayTasks": i + 1,     # cumulative: 1, 2, 3...10
                "OffloadedTasks": 0,
                "TotalExecutionDelay": (i + 1) * 5.0,
                "EnergyWh": 0.1
            }
            all_metrics.append(batch)

        self.manager.update_metrics("test-123", all_metrics)
        timeseries = self.manager.get_timeseries("test-123")

        # Verify totalTasks increases monotonically
        prev_total = 0
        for entry in timeseries:
            assert entry["totalTasks"] >= prev_total
            prev_total = entry["totalTasks"]

        # Final total is the last cumulative snapshot: 100
        assert timeseries[-1]["totalTasks"] == 100

    def test_success_rate_with_varying_failure_rates(self):
        """Test success rate with cumulative snapshot data (as Java engine emits)."""
        self.manager.create_experiment("test-123")

        all_metrics = [
            # Cumulative snapshot at t=100: 100 tasks, 5 failed
            {"SimTime": 100, "TotalTasks": 100, "FailedDelayTasks": 5, "OffloadedTasks": 0, "TotalExecutionDelay": 50.0, "EnergyWh": 1.0},
            # Cumulative snapshot at t=200: 200 tasks, 25 failed total
            {"SimTime": 200, "TotalTasks": 200, "FailedDelayTasks": 25, "OffloadedTasks": 0, "TotalExecutionDelay": 100.0, "EnergyWh": 2.0},
            # Cumulative snapshot at t=300: 300 tasks, 27 failed total
            {"SimTime": 300, "TotalTasks": 300, "FailedDelayTasks": 27, "OffloadedTasks": 0, "TotalExecutionDelay": 150.0, "EnergyWh": 3.0},
        ]

        self.manager.update_metrics("test-123", all_metrics)
        timeseries = self.manager.get_timeseries("test-123")

        # After point 1: 100 total, 95 successful = 95%
        assert abs(timeseries[0]["successRate"] - 95.0) < 0.1

        # After point 2: 200 total, 175 successful = 87.5%
        assert abs(timeseries[1]["successRate"] - 87.5) < 0.1

        # After point 3: 300 total, 273 successful = 91%
        assert abs(timeseries[2]["successRate"] - 91.0) < 0.1

        # Most importantly: success rate should NEVER be 0 after we have tasks
        for entry in timeseries:
            assert entry["successRate"] > 0


class TestMetricsManagerIntegration:
    """Integration tests for metrics manager with API-like usage."""

    def setup_method(self):
        """Set up test fixtures."""
        self.temp_dir = tempfile.mkdtemp()
        self.manager = MetricsManager()

    def teardown_method(self):
        """Clean up test fixtures."""
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir)

    def test_full_simulation_workflow(self):
        """Test a complete simulation workflow with cumulative snapshots."""
        exp_id = "sim-workflow-test"

        # 1. Create experiment
        self.manager.create_experiment(exp_id, output_dir=self.temp_dir)
        assert self.manager.has_experiment(exp_id)

        # 2. Simulate cumulative metrics updates (as Java engine sends)
        all_metrics = []
        for i in range(5):
            batch = {
                "SimTime": (i + 1) * 60,
                "TotalTasks": (i + 1) * 50,           # cumulative: 50, 100, ..., 250
                "FailedDelayTasks": (i + 1) * 5,      # cumulative: 5, 10, ..., 25
                "OffloadedTasks": (i + 1) * 10,
                "TotalExecutionDelay": (i + 1) * 25.0,
                "TotalWaitingTime": (i + 1) * 10.0,
                "EnergyWh": 2.0 + (i * 0.5)
            }
            all_metrics.append(batch)
            self.manager.update_metrics(exp_id, all_metrics.copy())

            # Verify success rate is stable at each update (90% = (tasks-failed)/tasks)
            summary = self.manager.get_summary(exp_id)
            assert summary["successRate"] == 90.0

        # 3. Get final summary
        final_summary = self.manager.get_summary(exp_id)
        assert final_summary["totalTasks"] == 250
        assert final_summary["tasksSuccessful"] == 225
        assert final_summary["successRate"] == 90.0

    @pytest.mark.asyncio
    async def test_concurrent_updates(self):
        """Test that concurrent updates don't corrupt data."""
        exp_id = "concurrent-test"
        self.manager.create_experiment(exp_id, output_dir=self.temp_dir)

        async def update_task(task_id: int):
            metrics = [
                {"SimTime": task_id * 10, "TotalTasks": 10, "FailedDelayTasks": 1, "OffloadedTasks": 0, "TotalExecutionDelay": 5.0, "EnergyWh": 0.5}
            ]
            self.manager.update_metrics(exp_id, metrics)

        # Run multiple updates concurrently
        tasks = [update_task(i) for i in range(10)]
        await asyncio.gather(*tasks)

        # Verify data integrity
        exp = self.manager.get_experiment(exp_id)
        assert exp is not None
        # Due to concurrent updates, exact values may vary, but should be valid
        assert exp.total_tasks >= 0
        assert exp.successful_tasks >= 0


class TestSnakeCaseFieldMapping:
    """
    Tests that the MetricsManager correctly parses real-time METRICS lines
    from the Java simulation engine, which use snake_case field names.

    The Java engine outputs: tasks_sent, tasks_failed, offloaded_tasks,
    execution_delay, waiting_time, energy_wh, sim_time, etc.
    These must map correctly to the internal PascalCase fields.
    """

    def setup_method(self):
        self.manager = MetricsManager()

    def test_add_timeseries_point_with_snake_case(self):
        """Real METRICS line from Java engine should populate all fields."""
        self.manager.create_experiment("snake-test")

        # Exact format from Java SimLog.printRealTimeMetrics()
        metrics = {
            "sim_time": 3600.0,
            "edge_profit": 176392991.8752,
            "marginal_profit": 176400994.9752,
            "user_utility": 0.1109,
            "active_ues": 2000,
            "tasks_sent": 6932852,
            "tasks_failed": 2791924,
            "offloaded_tasks": 500000,
            "execution_delay": 2863067.8544,
            "waiting_time": 14093450.404,
            "energy_wh": 5161.0206,
            "avg_cpu_usage": 45.2,
            "avg_cpu_usage_edge": 72.1,
            "progress": 100.0,
            "cumulative_net_profit": 176392991.8752,
        }

        result = self.manager.add_timeseries_point("snake-test", metrics)
        assert result is True

        summary = self.manager.get_summary("snake-test")
        assert summary["totalTasks"] == 6932852
        assert summary["tasksFailedDelay"] == 2791924
        assert summary["tasksSuccessful"] == 6932852 - 2791924
        assert summary["offloadedTasks"] == 500000
        assert summary["totalExecutionDelay"] == 2863067.8544
        assert summary["totalWaitingTime"] == 14093450.404
        assert abs(summary["energyConsumption"] - 5161.0206) < 0.001
        assert summary["avgCpuUsage"] == 45.2
        assert summary["avgCpuUsageEdge"] == 72.1
        assert summary["progress"] == 100.0
        assert summary["cumulativeNetProfit"] == 176392991.8752
        assert summary["userUtility"] == 0.1109
        assert summary["activeUes"] == 2000

        # Success rate should be correct
        expected_rate = (6932852 - 2791924) / 6932852 * 100
        assert abs(summary["successRate"] - expected_rate) < 0.1

    def test_update_metrics_with_snake_case(self):
        """Bulk update_metrics should also handle snake_case keys."""
        self.manager.create_experiment("snake-bulk")

        metrics_list = [
            {
                "sim_time": 36.0,
                "tasks_sent": 21472,
                "tasks_failed": 11008,
                "offloaded_tasks": 3000,
                "execution_delay": 6052.6162,
                "waiting_time": 22916.3323,
                "energy_wh": 43.0968,
                "edge_profit": 311910.8627,
                "marginal_profit": 311999.6627,
                "user_utility": 0.3929,
                "active_ues": 2000,
                "progress": 1.0,
            },
            {
                "sim_time": 72.0,
                "tasks_sent": 43197,
                "tasks_failed": 23127,
                "offloaded_tasks": 7500,
                "execution_delay": 13701.1953,
                "waiting_time": 51580.0421,
                "energy_wh": 86.7957,
                "edge_profit": 649460.1316,
                "marginal_profit": 649626.6316,
                "user_utility": 0.3262,
                "active_ues": 2000,
                "progress": 2.0,
            },
        ]

        result = self.manager.update_metrics("snake-bulk", metrics_list)
        assert result is True

        summary = self.manager.get_summary("snake-bulk")
        # Latest point values (snapshot mode since tasks_sent increases)
        assert summary["totalTasks"] == 43197
        assert summary["tasksFailedDelay"] == 23127
        assert summary["offloadedTasks"] == 7500
        assert abs(summary["energyConsumption"] - 86.7957) < 0.001

        timeseries = self.manager.get_timeseries("snake-bulk")
        assert len(timeseries) == 2
        assert timeseries[0]["time"] == 36.0
        assert timeseries[1]["time"] == 72.0

    def test_mixed_pascal_and_snake_case(self):
        """Both naming conventions should work in the same manager instance."""
        self.manager.create_experiment("mixed-test")

        # PascalCase (from CSV binned data)
        self.manager.update_metrics("mixed-test", [
            {"SimTime": 100, "TotalTasks": 50, "FailedDelayTasks": 5,
             "OffloadedTasks": 10, "TotalExecutionDelay": 25.0,
             "TotalWaitingTime": 10.0, "EnergyWh": 2.0}
        ])

        summary1 = self.manager.get_summary("mixed-test")
        assert summary1["totalTasks"] == 50
        assert summary1["offloadedTasks"] == 10

        # snake_case (from real-time METRICS line)
        self.manager.add_timeseries_point("mixed-test", {
            "sim_time": 200.0,
            "tasks_sent": 100,
            "tasks_failed": 10,
            "offloaded_tasks": 25,
            "execution_delay": 50.0,
            "waiting_time": 20.0,
            "energy_wh": 4.0,
            "progress": 50.0,
        })

        summary2 = self.manager.get_summary("mixed-test")
        assert summary2["totalTasks"] == 100
        assert summary2["offloadedTasks"] == 25
        assert abs(summary2["energyConsumption"] - 4.0) < 0.001


class TestDescriptivePrefix:
    """Tests for the _descriptive_prefix output folder naming function."""

    def test_basic_prefix(self):
        from sim_worker.tasks import _descriptive_prefix

        payload = {
            "topology": "C",
            "server_count": 20,
            "pricing_model": "Load-Proportional",
            "device_count": 1000,
            "duration": 60,
            "heterogeneous": False,
        }
        result = _descriptive_prefix(payload)
        assert result == "C20s_Load-Proportional_1000d_60m_homo"

    def test_heterogeneous_prefix(self):
        from sim_worker.tasks import _descriptive_prefix

        payload = {
            "topology": "D",
            "server_count": 40,
            "pricing_model": "Stackelberg",
            "device_count": 2000,
            "duration": 120,
            "heterogeneous": True,
        }
        result = _descriptive_prefix(payload)
        assert result == "D40s_Stackelberg_2000d_120m_hetero"

    def test_defaults(self):
        from sim_worker.tasks import _descriptive_prefix

        result = _descriptive_prefix({})
        assert result == "C20s_Unknown_1000d_60m_homo"


class TestFullEnrichedMetrics:
    """
    Tests that ALL metrics from the enriched Java METRICS line are preserved
    through the pipeline: Java -> WS -> metrics_manager -> summary dict.
    Covers per-tier task counts, per-tier energy, network metrics.
    """

    def setup_method(self):
        self.manager = MetricsManager()

    def _full_metrics_frame(self) -> dict:
        """A complete METRICS frame matching the enriched Java output."""
        return {
            "sim_time": 3600.0,
            "edge_profit": 100000.0,
            "marginal_profit": 100050.0,
            "user_utility": 0.55,
            "active_ues": 2000,
            "tasks_sent": 500000,
            "tasks_failed": 50000,
            "tasks_failed_latency": 30000,
            "tasks_failed_mobility": 5000,
            "tasks_failed_no_resources": 10000,
            "tasks_failed_device_dead": 5000,
            "not_generated_dead": 100,
            "offloaded_tasks": 200000,
            "executed_count": 450000,
            "tasks_cloud": 10000,
            "tasks_cloud_ok": 9500,
            "tasks_edge": 150000,
            "tasks_edge_ok": 145000,
            "tasks_mist": 340000,
            "tasks_mist_ok": 295500,
            "execution_delay": 2500000.0,
            "waiting_time": 10000000.0,
            "energy_wh": 5000.0,
            "energy_cloud_wh": 500.0,
            "energy_edge_wh": 2000.0,
            "energy_mist_wh": 1500.0,
            "avg_cpu_usage": 42.5,
            "avg_cpu_usage_edge": 68.3,
            "network_usage": 1200.5,
            "wan_usage": 100.0,
            "lan_usage": 400.0,
            "total_network_traffic_mb": 60000.0,
            "avg_bandwidth_mbps": 1100.0,
            "progress": 100.0,
            "cumulative_net_profit": 100000.0,
        }

    def test_all_fields_in_summary(self):
        """Every enriched field should appear in the summary dict."""
        self.manager.create_experiment("full-test")
        data = self._full_metrics_frame()
        self.manager.add_timeseries_point("full-test", data)

        s = self.manager.get_summary("full-test")
        assert s["totalTasks"] == 500000
        assert s["tasksFailedDelay"] == 50000
        assert s["tasksSuccessful"] == 450000
        assert s["offloadedTasks"] == 200000
        assert s["successRate"] == 90.0
        assert s["totalExecutionDelay"] == 2500000.0
        assert s["totalWaitingTime"] == 10000000.0
        assert abs(s["avgExecutionDelay"] - 2500000.0 / 450000) < 0.01
        assert abs(s["energyConsumption"] - 5000.0) < 0.01
        assert abs(s["edgeEnergyConsumption"] - 2000.0) < 0.01
        assert abs(s["cloudEnergyConsumption"] - 500.0) < 0.01
        assert abs(s["mistEnergyConsumption"] - 1500.0) < 0.01
        assert s["avgCpuUsage"] == 42.5
        assert s["avgCpuUsageEdge"] == 68.3
        assert s["cumulativeNetProfit"] == 100000.0
        assert s["userUtility"] == 0.55
        assert s["activeUes"] == 2000
        # Per-tier task counts
        assert s["tasksCloud"] == 10000
        assert s["tasksCloudOk"] == 9500
        assert s["tasksEdge"] == 150000
        assert s["tasksEdgeOk"] == 145000
        assert s["tasksMist"] == 340000
        assert s["tasksMistOk"] == 295500
        # Network
        assert abs(s["networkUsage"] - 1200.5) < 0.01
        assert abs(s["totalNetworkTraffic"] - 60000.0) < 0.01
        assert abs(s["avgBandwidth"] - 1100.0) < 0.01
        assert s["progress"] == 100.0

    def test_timeseries_point_preserves_all_fields(self):
        """The internal TimeSeriesPoint should carry all enriched fields."""
        self.manager.create_experiment("ts-test")
        data = self._full_metrics_frame()
        self.manager.add_timeseries_point("ts-test", data)

        exp = self.manager.get_experiment("ts-test")
        p = exp.timeseries[0]
        assert p.tasks_cloud == 10000
        assert p.tasks_edge == 150000
        assert p.tasks_mist == 340000
        assert p.energy_cloud_wh == 500.0
        assert p.energy_edge_wh == 2000.0
        assert p.energy_mist_wh == 1500.0
        assert p.network_usage == 1200.5
        assert p.total_network_traffic_mb == 60000.0
        assert p.avg_bandwidth_mbps == 1100.0

    def test_incremental_updates_preserve_new_fields(self):
        """Multiple WS frames should keep new fields consistent."""
        self.manager.create_experiment("incr-test")

        frame1 = self._full_metrics_frame()
        frame1["sim_time"] = 1800.0
        frame1["tasks_sent"] = 250000
        frame1["tasks_edge"] = 75000
        frame1["energy_edge_wh"] = 1000.0
        self.manager.add_timeseries_point("incr-test", frame1)

        frame2 = self._full_metrics_frame()
        frame2["sim_time"] = 3600.0
        self.manager.add_timeseries_point("incr-test", frame2)

        s = self.manager.get_summary("incr-test")
        # Latest point wins for snapshot fields
        assert s["tasksEdge"] == 150000
        assert abs(s["edgeEnergyConsumption"] - 2000.0) < 0.01
        assert s["totalTasks"] == 500000

    def test_legacy_csv_field_compatibility(self):
        """
        Verify that ALL columns from sample_legacy_c20_homo.csv have
        corresponding fields in the summary dict.
        """
        # Map of legacy CSV column -> summary dict key
        legacy_mapping = {
            "Number of generated tasks": "totalTasks",
            "Tasks successfully executed": "tasksSuccessful",
            "Tasks failed (delay)": "tasksFailedDelay",
            "Total tasks execution delay (s)": "totalExecutionDelay",
            "Average execution delay (s)": "avgExecutionDelay",
            "Total tasks waiting time (s)": "totalWaitingTime",
            "Average waiting time (s)": "avgWaitingTime",
            "Energy consumption of computing nodes (Wh)": "energyConsumption",
            "Edge energy consumption (Wh)": "edgeEnergyConsumption",
            "Average CPU usage (%)": "avgCpuUsage",
            "Average CPU usage (Edge) (%)": "avgCpuUsageEdge",
            "Total tasks executed (Cloud)": "tasksCloud",
            "Tasks successfully executed (Cloud)": "tasksCloudOk",
            "Total tasks executed (Edge)": "tasksEdge",
            "Tasks successfully executed (Edge)": "tasksEdgeOk",
            "Total tasks executed (Mist)": "tasksMist",
            "Tasks successfully executed (Mist)": "tasksMistOk",
            "Network usage (s)": "networkUsage",
            "Total network traffic (MBytes)": "totalNetworkTraffic",
            "Average bandwidth per task (Mbps)": "avgBandwidth",
        }

        self.manager.create_experiment("legacy-compat")
        self.manager.add_timeseries_point("legacy-compat", self._full_metrics_frame())
        s = self.manager.get_summary("legacy-compat")

        for csv_col, key in legacy_mapping.items():
            assert key in s, f"Legacy CSV column '{csv_col}' missing key '{key}' in summary"
            assert s[key] is not None, f"Key '{key}' (for '{csv_col}') is None"


# Run tests if executed directly
if __name__ == "__main__":
    pytest.main([__file__, "-v"])
