import pytest
import json
from unittest.mock import MagicMock, patch
from services.docker_runner import create_and_start_container

@patch("services.docker_runner._get_client")
@patch("os.path.exists")
@patch("os.makedirs")
def test_jvm_memory_budgeting(mock_makedirs, mock_exists, mock_get_client):
    """Verify that JVM memory options correctly stay within container limits."""
    mock_exists.return_value = True
    mock_docker = MagicMock()
    mock_get_client.return_value = mock_docker
    
    experiment_id = "test-oom-fix"
    # Config with 8GB limit
    config = {
        "resource_mode": "manual",
        "resource_spec": {
            "memory_mb": 8192,
            "cpu_cores": 2.0
        },
        "_exp_settings_dir": "/tmp/settings"
    }
    
    create_and_start_container(experiment_id, config)
    
    # Check the call to client.containers.run
    args, kwargs = mock_docker.containers.run.call_args
    env = kwargs["environment"]
    java_opts = env["JAVA_OPTS"]
    
    # 8192 * 0.66 ~= 5406
    assert "-Xmx5406m" in java_opts
    
    # ND4J off-heap should be 30% of 8192 ~= 2457
    assert "-Dorg.bytedeco.javacpp.maxbytes=2457m" in java_opts
    
    # Max Physical should be 90% of 8192 ~= 7372
    assert "-Dorg.bytedeco.javacpp.maxphysicalbytes=7372m" in java_opts
    
    # Docker limit must match the requested 8192m
    assert kwargs["mem_limit"] == "8192m"

@patch("services.docker_runner._get_client")
@patch("os.path.exists")
@patch("os.makedirs")
def test_jvm_memory_budgeting_high(mock_makedirs, mock_exists, mock_get_client):
    """Verify JVM options for a high memory limit (16GB)."""
    mock_exists.return_value = True
    mock_docker = MagicMock()
    mock_get_client.return_value = mock_docker
    
    experiment_id = "test-high-mem"
    config = {
        "resource_mode": "manual",
        "resource_spec": {
            "memory_mb": 16384,
            "cpu_cores": 4.0
        },
        "_exp_settings_dir": "/tmp/settings"
    }
    
    create_and_start_container(experiment_id, config)
    
    args, kwargs = mock_docker.containers.run.call_args
    java_opts = kwargs["environment"]["JAVA_OPTS"]
    
    # 16384 * 0.66 ~= 10813
    assert "-Xmx10813m" in java_opts
    # 16384 * 0.30 ~= 4915
    assert "-Dorg.bytedeco.javacpp.maxbytes=4915m" in java_opts
    # 16384 * 0.90 ~= 14745
    assert "-Dorg.bytedeco.javacpp.maxphysicalbytes=14745m" in java_opts


@patch("services.docker_runner._get_client")
@patch("services.docker_runner.shutil.copy2")
@patch("services.docker_runner.shutil.copytree")
@patch("os.path.exists")
@patch("os.makedirs")
def test_non_learning_local_container_ignores_pretrained_model_path(
    mock_makedirs,
    mock_exists,
    mock_copytree,
    mock_copy2,
    mock_get_client,
):
    """Non-learning pricing models must not copy stale pretrained model inputs."""
    mock_exists.return_value = True
    mock_docker = MagicMock()
    mock_get_client.return_value = mock_docker

    experiment_id = "test-nonlearning-ignore-pretrained"
    config = {
        "pricing_model": "Stackelberg",
        "execution_mode": "eval",
        "pretrained_model_path": "/tmp/pretrained-should-be-ignored",
        "resource_mode": "manual",
        "resource_spec": {
            "memory_mb": 8192,
            "cpu_cores": 2.0
        },
        "_exp_settings_dir": "/tmp/settings"
    }

    create_and_start_container(experiment_id, config)

    mock_copytree.assert_not_called()
    mock_copy2.assert_not_called()
