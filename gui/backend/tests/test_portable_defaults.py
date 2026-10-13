"""Portable defaults must not target a research account."""

from main import ConfigRequest
from services.config_loader import DEFAULT_RUNTIME_PATHS, FALLBACK_APPTAINER_SIF


def test_remote_request_defaults_are_operator_supplied() -> None:
    request = ConfigRequest(topology="C", server_count=20)
    assert request.target == "local"
    assert request.target_host == ""
    assert request.target_user == ""
    assert request.bastion_host == ""
    assert request.bastion_user == ""
    assert request.bastion_port == 22
    assert request.remote_dir == "/tmp/ces_jobs"


def test_runtime_defaults_are_portable() -> None:
    assert FALLBACK_APPTAINER_SIF == "ces-runtime.sif"
    assert DEFAULT_RUNTIME_PATHS["remote_model_library_root"] == "/tmp/ces_models/trained"
