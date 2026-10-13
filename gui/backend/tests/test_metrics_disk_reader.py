"""
Tests for disk-based live metrics loading helpers.
"""

import os
import tempfile

from services.queue_manager import _load_stress_metrics_file, _sum_total_tasks


def test_load_stress_metrics_file_empty():
    """Empty or header-only files should return no metrics."""
    with tempfile.TemporaryDirectory() as temp_dir:
        path = os.path.join(temp_dir, "stress_test_metrics_empty.csv")
        with open(path, "w") as f:
            f.write("BinIndex,SimTime,TotalTasks,FailedDelayTasks,OffloadedTasks,TotalExecutionDelay,TotalWaitingTime,EnergyWh\n")
        metrics = _load_stress_metrics_file(path)
        assert metrics == []


def test_load_stress_metrics_file_valid():
    """Valid metrics files should load and sum correctly."""
    with tempfile.TemporaryDirectory() as temp_dir:
        path = os.path.join(temp_dir, "stress_test_metrics_valid.csv")
        with open(path, "w") as f:
            f.write("BinIndex,SimTime,TotalTasks,FailedDelayTasks,OffloadedTasks,TotalExecutionDelay,TotalWaitingTime,EnergyWh\n")
            f.write("0,300,50,5,10,25.0,10.0,1.0\n")
            f.write("1,600,60,6,12,30.0,12.0,1.5\n")

        metrics = _load_stress_metrics_file(path)
        assert len(metrics) == 2
        assert _sum_total_tasks(metrics) == 110
