import pytest
import time
from services.metrics_manager import MetricsManager, TimeSeriesPoint

@pytest.mark.asyncio
async def test_metrics_incremental_updates():
    manager = MetricsManager()
    exp_id = "test_incremental_exp"
    
    # Batch 1: T=0 to T=10
    batch1 = []
    for t in range(0, 11):
        batch1.append({
            "SimTime": float(t),
            "TotalTasks": t * 10,
            "FailedDelayTasks": t,
            "EnergyWh": float(t * 5),
            "marginal_profit": 100.0,
            "user_utility": 0.8,
            "active_ues": 50
        })
    
    assert manager.update_metrics(exp_id, batch1) is True
    summary1 = manager.get_summary(exp_id)
    assert summary1["cumulativeNetProfit"] == 1100.0
    assert len(manager._metrics[exp_id].timeseries) == 11
    
    # Batch 2: T=10 to T=20 (Duplicate T=10)
    batch2 = []
    for t in range(10, 21):
        batch2.append({
            "SimTime": float(t),
            "TotalTasks": t * 10,
            "FailedDelayTasks": t,
            "EnergyWh": float(t * 5),
            "marginal_profit": 100.0,
            "user_utility": 0.85,
            "active_ues": 50
        })
        
    assert manager.update_metrics(exp_id, batch2) is True
    summary2 = manager.get_summary(exp_id)
    
    # Check deduplication: T=10 should not be added again.
    # History: 0-10 (11 points). New: 11-20 (10 points). Total: 21 points.
    assert len(manager._metrics[exp_id].timeseries) == 21
    
    # Check Cumulative Profit Persistence: 
    # Batch 1 Profit: 11 * 100 = 1100
    # Batch 2 Profit (excluding T=10): 10 * 100 = 1000
    # Total: 2100
    assert summary2["cumulativeNetProfit"] == 2100.0
    
    # Verify summary fields are from the LATEST point
    assert summary2["totalTasks"] == 200
    assert summary2["userUtility"] == 0.85

@pytest.mark.asyncio
async def test_metrics_reset_on_zero():
    manager = MetricsManager()
    exp_id = "test_reset_exp"
    
    # Init with some data
    manager.update_metrics(exp_id, [{"SimTime": 10.0, "marginal_profit": 500.0}])
    assert manager.get_summary(exp_id)["cumulativeNetProfit"] == 500.0
    
    # New run starts (sim_time = 0)
    manager.update_metrics(exp_id, [{"SimTime": 0.0, "marginal_profit": 100.0}])
    summary = manager.get_summary(exp_id)
    assert summary["cumulativeNetProfit"] == 100.0
    assert len(manager._metrics[exp_id].timeseries) == 1


def test_add_timeseries_point_uses_cumulative_edge_profit_snapshot():
    manager = MetricsManager()
    exp_id = "test_edge_profit_snapshot"

    manager.add_timeseries_point(exp_id, {
        "SimTime": 1.0,
        "TotalTasks": 100,
        "FailedDelayTasks": 10,
        "edge_profit": 100.0,
    })
    manager.add_timeseries_point(exp_id, {
        "SimTime": 2.0,
        "TotalTasks": 200,
        "FailedDelayTasks": 20,
        "edge_profit": 110.0,
    })

    summary = manager.get_summary(exp_id)
    assert summary["totalTasks"] == 200
    assert summary["tasksFailedDelay"] == 20
    assert summary["cumulativeNetProfit"] == 110.0
    assert summary["marginalProfit"] == 10.0

    ts = manager.get_timeseries(exp_id)
    assert ts is not None
    assert ts[0]["totalTasks"] == 100
    assert ts[1]["totalTasks"] == 200
