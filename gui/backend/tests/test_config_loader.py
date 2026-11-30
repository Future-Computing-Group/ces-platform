import os
import pytest
from unittest.mock import patch
from services import config_loader


def test_config_loader_fallbacks():
    # Force mock missing config file by mocking load_config to return empty dict
    with patch("services.config_loader.load_config", return_value={}):
        assert (
            config_loader.get_default_docker_image()
            == config_loader.FALLBACK_DOCKER_IMAGE
        )
        assert (
            config_loader.get_default_apptainer_sif()
            == config_loader.FALLBACK_APPTAINER_SIF
        )
        assert (
            config_loader.get_remote_model_library_root()
            == config_loader.DEFAULT_RUNTIME_PATHS["remote_model_library_root"]
        )


def test_config_loader_valid_values():
    # Mock load_config to return custom config values
    custom_config = {
        "default_docker_image": "test_image:custom",
        "default_apptainer_sif": "test_image.sif",
        "runtime_paths": {
            "container_data_root": "/srv/eisim",
            "remote_model_library_root": "/srv/models/trained",
        },
    }
    with patch("services.config_loader.load_config", return_value=custom_config):
        assert config_loader.get_default_docker_image() == "test_image:custom"
        assert config_loader.get_default_apptainer_sif() == "test_image.sif"
        assert config_loader.get_container_data_root() == "/srv/eisim"
        assert config_loader.get_remote_model_library_root() == "/srv/models/trained"


def test_config_loader_load_from_disk():
    # Verify that load_config reads config.json or returns a dict
    config = config_loader.load_config()
    assert isinstance(config, dict)
    if config:
        assert "default_docker_image" in config
        assert "default_apptainer_sif" in config
        assert "runtime_paths" in config


def test_runtime_paths_normalize_relative_local_paths():
    custom_config = {
        "runtime_paths": {
            "local_settings_dir": "custom/settings",
            "local_output_revision_root": "custom/output/revision",
        }
    }
    with patch("services.config_loader.load_config", return_value=custom_config):
        runtime_paths = config_loader.get_runtime_paths(repo_root="/repo/root")
    assert "local_settings_dir" not in runtime_paths
    assert (
        runtime_paths["local_output_revision_root"]
        == "/repo/root/custom/output/revision"
    )


def test_runtime_artifact_defaults_are_centralized_and_environment_overridable(
    monkeypatch,
):
    custom_config = {
        "default_docker_image": "local:dev",
        "default_apptainer_sif": "default.sif",
        "runtime_artifacts": {
            "remote_docker_image": "registry.example/ces:release",
            "remote_docker_digest": "a" * 64,
            "apptainer_source": "docker://registry.example/ces@sha256:" + "b" * 64,
            "runtime_artifact_cache_dir": "/shared/cache",
        },
    }
    monkeypatch.setenv("CES_REMOTE_DOCKER_IMAGE", "registry.example/ces:override")
    with patch("services.config_loader.load_config", return_value=custom_config):
        defaults = config_loader.get_runtime_artifact_defaults()

    assert defaults == {
        "remote_docker_image": "registry.example/ces:override",
        "remote_docker_digest": "a" * 64,
        "apptainer_source": "docker://registry.example/ces@sha256:" + "b" * 64,
        "apptainer_sif_path": "",
        "apptainer_sif_filename": "default.sif",
        "apptainer_sif_sha256": "",
        "runtime_artifact_cache_dir": "/shared/cache",
    }
