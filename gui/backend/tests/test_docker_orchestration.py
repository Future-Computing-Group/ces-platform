import pytest
from unittest.mock import MagicMock, patch, AsyncMock
import json
import uuid
import os

from sim_worker.tasks import _run_simulation_job_async
from services import docker_runner
from services import task_queue

@pytest.fixture
def mock_payload():
    return {
        "topology": "C",
        "server_count": 20,
        "heterogeneous": False,
        "seed": 42,
        "iterations": 5,
        "pricing_model": "DDPG",
        "action": "both"
    }

@pytest.fixture
def exp_id():
    return str(uuid.uuid4())

@pytest.mark.asyncio
@patch("services.database.update_experiment_status", new_callable=AsyncMock)
@patch("services.database.update_experiment_container_id", new_callable=AsyncMock)
@patch("services.database.update_experiment_output_dirs", new_callable=AsyncMock)
@patch("services.database.append_metrics_batch", new_callable=AsyncMock)
@patch("services.metrics_streamer.publish_log", new_callable=AsyncMock)
@patch("services.metrics_streamer.publish_logs_batch", new_callable=AsyncMock)
@patch("services.metrics_streamer.publish_metrics", new_callable=AsyncMock)
@patch("services.metrics_streamer.publish_metrics_batch", new_callable=AsyncMock)
@patch("services.metrics_streamer.publish_state", new_callable=AsyncMock)
@patch("services.metrics_streamer.set_stream_ttl", new_callable=AsyncMock)
@patch("services.docker_runner.create_and_start_container")
@patch("services.docker_runner.stop_and_remove_container")
async def test_full_docker_orchestration_flow(
    mock_stop_container,
    mock_create_container,
    mock_set_stream_ttl,
    mock_pub_state,
    mock_pub_metrics_batch,
    mock_pub_metrics,
    mock_pub_logs_batch,
    mock_pub_log,
    mock_append_metrics_batch,
    mock_update_output_dirs,
    mock_update_container_id,
    mock_update_status,
    exp_id,
    mock_payload,
    tmp_path
):
    # Setup mocks
    
    # Mock container
    container = MagicMock()
    container.id = "test-container-id"
    # Mock logs generator
    container.logs.return_value = [
        b"Starting engine...",
        b"METRICS {\"sim_time\": 10, \"edge_profit\": 100, \"avg_user_utility\": 0.8}",
        b"Simulation finished."
    ]
    container.wait.return_value = {"StatusCode": 0}
    container.attrs = {"State": {"OOMKilled": False}}
    
    mock_create_container.return_value = container
    
    # Run the worker job
    # We need to mock os.path and shutil for settings setup to avoid touching real FS if possible
    # or use a real tmp_path for the repo_root
    
    with patch("sim_worker.tasks.os.makedirs") as mock_makedirs, \
         patch("sim_worker.tasks.open", create=True) as mock_open, \
         patch("sim_worker.tasks.shutil.copy") as mock_copy:

        await _run_simulation_job_async(exp_id, mock_payload)
        
    # Verify sequence of calls
    
    # 1. Status -> running
    mock_update_status.assert_any_call(exp_id, "running")
    
    # 3. Container creation
    mock_create_container.assert_called_once()
    assert mock_create_container.call_args[1]["experiment_id"] == exp_id
    
    # 4. Logs and Metrics (logs go to Redis only now, metrics to both Redis and SQLite)
    # Logs are published to Redis via publish_log or publish_logs_batch
    assert mock_pub_log.called or mock_pub_logs_batch.called
    # Metrics are published to Redis
    assert mock_pub_metrics.called or mock_pub_metrics_batch.called
    
    # 5. Completion
    mock_update_status.assert_any_call(exp_id, "completed")
    # State includes progress in the new architecture
    assert mock_pub_state.called
    
    # 6. Cleanup
    mock_stop_container.assert_called_with(container.id)


@pytest.mark.asyncio
@patch("services.database.update_experiment_status", new_callable=AsyncMock)
@patch("services.metrics_streamer.publish_log", new_callable=AsyncMock)
@patch("services.docker_runner.create_and_start_container")
async def test_worker_rejects_review_hash_drift_before_starting_runtime(
    mock_create_container,
    _mock_pub_log,
    _mock_update_status,
    exp_id,
    mock_payload,
):
    mock_payload["expected_config_sha256"] = "0" * 64

    with pytest.raises(ValueError, match="reviewed SHA-256"):
        await _run_simulation_job_async(exp_id, mock_payload)

    mock_create_container.assert_not_called()
