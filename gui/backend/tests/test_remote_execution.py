"""
Tests for remote execution flow: config validation, worker config merging, paths.
"""

import json

import pytest
from unittest import mock
from fastapi.testclient import TestClient

from main import (
    app,
    _hydrate_runtime_artifact_defaults,
    _validate_publication_runtime_config,
    _validate_remote_config,
)
from services.config_loader import get_remote_model_library_root
from sim_worker.tasks import (
    _get_remote_config,
    _pretrained_config_key,
    _tmux_start_session_command,
    _validate_remote_sync_return_codes,
)

client = TestClient(app)
REMOTE_MODEL_ROOT = get_remote_model_library_root()


def post_queue(payload):
    return client.post("/api/queue", json=payload)


# API validation


def test_enqueue_remote_requires_target_host():
    """Enqueue with target=remote but no target_host returns 400."""
    payload = {
        "topology": "C",
        "server_count": 20,
        "heterogeneous": False,
        "iterations": 1,
        "duration": 1,
        "execution_mode": "eval",
        "pricing_model": "Stackelberg",
        "device_count": 100,
        "target": "remote",
        "target_host": None,
        "remote_dir": "/home/user/eisim",
    }
    # Clear target_host to trigger validation
    payload["target_host"] = ""
    resp = post_queue(payload)
    assert resp.status_code == 400
    data = resp.json()
    assert "target_host" in data.get("detail", "").lower()


def test_enqueue_remote_requires_remote_dir():
    """Enqueue with target=remote but no remote_dir returns 400."""
    payload = {
        "topology": "C",
        "server_count": 20,
        "heterogeneous": False,
        "iterations": 1,
        "duration": 1,
        "execution_mode": "eval",
        "pricing_model": "Stackelberg",
        "device_count": 100,
        "target": "remote",
        "target_host": "remote.example.com",
        "remote_dir": "",
    }
    resp = post_queue(payload)
    assert resp.status_code == 400
    data = resp.json()
    assert "remote_dir" in data.get("detail", "").lower()


def test_enqueue_remote_accepts_backend_target():
    """Remote config can come from backend_target dict."""
    payload = {
        "topology": "C",
        "server_count": 20,
        "heterogeneous": False,
        "iterations": 1,
        "duration": 1,
        "execution_mode": "eval",
        "pricing_model": "Stackelberg",
        "device_count": 100,
        "target": "remote",
        "target_host": "",
        "remote_dir": "",
        "backend_target": {
            "target_host": "remote.example.com",
            "remote_dir": "/home/user/ces",
        },
    }
    # Validation should pass (we have backend_target with both required fields)
    _validate_remote_config(payload)  # no raise


def test_validate_remote_config_local_ignored():
    """Local target skips remote validation."""
    payload = {"target": "local", "target_host": "", "remote_dir": ""}
    _validate_remote_config(payload)  # no raise


def test_automatic_runtime_uses_central_docker_release(monkeypatch):
    monkeypatch.setattr(
        "main.get_runtime_artifact_defaults",
        lambda: {
            "remote_docker_image": "registry.example/ces:release",
            "remote_docker_digest": "a" * 64,
            "apptainer_source": "",
            "apptainer_sif_path": "",
            "apptainer_sif_filename": "ces.sif",
            "apptainer_sif_sha256": "",
            "runtime_artifact_cache_dir": "",
        },
    )
    payload = {
        "target": "remote",
        "container_runtime": "docker",
        "runtime_artifact_mode": "auto",
    }

    _hydrate_runtime_artifact_defaults(payload)

    assert payload["container_image"] == "registry.example/ces:release"
    assert payload["docker_image"] == "registry.example/ces:release"
    assert payload["container_digest"] == "a" * 64


def test_automatic_apptainer_runtime_derives_target_sif_without_user_path(monkeypatch):
    monkeypatch.setattr(
        "main.get_runtime_artifact_defaults",
        lambda: {
            "remote_docker_image": "ces:latest",
            "remote_docker_digest": "",
            "apptainer_source": "",
            "apptainer_sif_path": "",
            "apptainer_sif_filename": "ces-release.sif",
            "apptainer_sif_sha256": "b" * 64,
            "runtime_artifact_cache_dir": "",
        },
    )
    payload = {
        "target": "remote",
        "container_runtime": "apptainer",
        "runtime_artifact_mode": "auto",
        "remote_dir": "/scratch/project/ces",
    }

    _hydrate_runtime_artifact_defaults(payload)

    assert (
        payload["apptainer_sif_path"] == "/scratch/project/ces/images/ces-release.sif"
    )
    assert payload["apptainer_sif_sha256"] == "b" * 64


def test_manual_runtime_is_never_overridden(monkeypatch):
    monkeypatch.setattr(
        "main.get_runtime_artifact_defaults",
        lambda: pytest.fail("must not resolve defaults"),
    )
    payload = {
        "runtime_artifact_mode": "manual",
        "container_runtime": "docker",
        "container_image": "custom.example/ces:test",
    }

    _hydrate_runtime_artifact_defaults(payload)

    assert payload["container_image"] == "custom.example/ces:test"


def test_validate_remote_config_raises_missing_host():
    """Remote without target_host raises."""
    from fastapi import HTTPException

    payload = {"target": "remote", "target_host": "", "remote_dir": "/path"}
    with pytest.raises(HTTPException) as exc_info:
        _validate_remote_config(payload)
    assert "target_host" in str(exc_info.value.detail).lower()


def test_validate_remote_config_raises_missing_remote_dir():
    """Remote without remote_dir raises."""
    from fastapi import HTTPException

    payload = {"target": "remote", "target_host": "host", "remote_dir": ""}
    with pytest.raises(HTTPException) as exc_info:
        _validate_remote_config(payload)
    assert "remote_dir" in str(exc_info.value.detail).lower()


def test_publication_runtime_validation_rejects_mutable_or_unchecksummed_artifacts():
    from fastapi import HTTPException

    with pytest.raises(HTTPException, match="container_digest"):
        _validate_publication_runtime_config(
            {
                "publication_evidence_required": True,
                "container_runtime": "docker",
                "container_image": "ghcr.io/example/ces:latest",
            }
        )

    with pytest.raises(HTTPException, match="apptainer_sif_sha256"):
        _validate_publication_runtime_config(
            {
                "publication_evidence_required": True,
                "container_runtime": "apptainer",
                "container_image": "docker://ghcr.io/example/ces@sha256:" + "a" * 64,
            }
        )


def test_remote_sync_validation_is_fail_fast_for_publication() -> None:
    with pytest.raises(RuntimeError, match="output synchronization"):
        _validate_remote_sync_return_codes(23, 0, publication_required=False)
    _validate_remote_sync_return_codes(0, 23, publication_required=False)
    with pytest.raises(RuntimeError, match="model synchronization"):
        _validate_remote_sync_return_codes(0, 23, publication_required=True)


# Worker _get_remote_config


def test_get_remote_config_from_payload():
    """Values from top-level payload take precedence."""
    payload = {
        "target_host": "direct.example.com",
        "backend_target": {"target_host": "bt.example.com"},
    }
    assert _get_remote_config(payload, "target_host") == "direct.example.com"


def test_get_remote_config_from_backend_target():
    """Falls back to backend_target when top-level missing."""
    payload = {"target_host": "", "backend_target": {"target_host": "bt.example.com"}}
    assert _get_remote_config(payload, "target_host") == "bt.example.com"


def test_get_remote_config_camel_case():
    """backend_target can use camelCase keys."""
    payload = {"backend_target": {"targetHost": "camel.example.com"}}
    assert _get_remote_config(payload, "target_host") == "camel.example.com"


def test_get_remote_config_default():
    """Returns default when neither payload nor backend_target has value."""
    payload = {}
    assert _get_remote_config(payload, "target_host") is None
    assert _get_remote_config(payload, "remote_dir", "~/default") == "~/default"


def test_pretrained_config_key_matches_synced_layout():
    payload = {
        "topology": "C",
        "server_count": 20,
        "device_count": 1000,
        "heterogeneous": True,
        "load_pattern": "steady",
    }
    assert _pretrained_config_key(payload) == "tC_s20_d1000_hetero_steady"


def test_get_remote_config_empty_string_treated_as_missing():
    """Empty string is treated as missing, fallback to backend_target."""
    payload = {"target_host": "", "backend_target": {"target_host": "bt.example.com"}}
    assert _get_remote_config(payload, "target_host") == "bt.example.com"


# Worker remote flow


def test_worker_remote_config_merge():
    """Worker merges backend_target into remote config correctly."""
    payload = {
        "target": "remote",
        "backend_target": {"target_host": "bt-host", "remote_dir": "/bt/path"},
        "topology": "C",
        "server_count": 20,
        "heterogeneous": False,
        "pricing_model": "Stackelberg",
        "device_count": 100,
        "duration": 1,
        "seed": 42,
    }
    assert _get_remote_config(payload, "target_host") == "bt-host"
    assert _get_remote_config(payload, "remote_dir") == "/bt/path"


def test_remote_container_mounts_only_output_and_models():
    from sim_worker.tasks import _apptainer_bind_flags, _docker_volume_flags

    for build_flags in (_docker_volume_flags, _apptainer_bind_flags):
        flags = build_flags("/remote/output", "/remote/models")
        assert "/remote/output:" in flags and "/ces_output" in flags
        assert "/remote/models:" in flags and "/ces_models" in flags
        assert "/ces_settings" not in flags


def test_remote_runtime_config_resolution():
    from sim_worker.tasks import _get_remote_config

    payload = {
        "target": "remote",
        "backend_target": {
            "target_host": "compute-example",
            "remote_dir": "/home/user/eisim",
            "docker_image": "ces-sim:latest",
            "use_ssh_config": True,
        },
        "topology": "C",
        "server_count": 20,
    }
    assert _get_remote_config(payload, "docker_image") == "ces-sim:latest"
    assert _get_remote_config(payload, "use_ssh_config") is True


def test_tmux_start_command_does_not_append_log_twice():
    cmd = _tmux_start_session_command("eisim_test_session", "/tmp/eisim_jobs/run.sh")
    assert "tmux new-session -d -s" in cmd
    assert "bash /tmp/eisim_jobs/run.sh" in cmd
    assert ">>" not in cmd
    assert "2>&1" not in cmd


@pytest.mark.asyncio
@mock.patch("asyncio.create_subprocess_exec")
@mock.patch("services.metrics_streamer.publish_log")
@mock.patch("sim_worker.tasks.LogBuffer")
async def test_remote_ddpg_auto_inject_pretrained(mock_log_buffer, mock_publish_log, mock_create_sub):
    """Verify that compute.example DDPG runs resolve the exact synced config folder."""
    mock_instance = mock_log_buffer.return_value
    mock_instance.add_log = mock.AsyncMock()
    mock_instance.flush_final = mock.AsyncMock()
    mock_instance.host_log_path = "/dummy/log/path"

    # 1st call (metadata lookup) -> returns success and the resolved directory path
    mock_proc_metadata = mock.AsyncMock()
    mock_proc_metadata.returncode = 0
    mock_proc_metadata.communicate.return_value = (
        f"{REMOTE_MODEL_ROOT}/tC_s20_d1000_homo_steady\n".encode(),
        b"",
    )

    # Other calls (mkdir, etc.) -> returncode=0
    mock_proc_ok = mock.AsyncMock()
    mock_proc_ok.returncode = 0
    mock_proc_ok.communicate.return_value = (b"", b"")

    def side_effect(*args, **kwargs):
        cmd = args
        if any("checkpoint_metadata.json" in str(x) for x in cmd):
            return mock_proc_metadata
        return mock_proc_ok

    mock_create_sub.side_effect = side_effect

    payload = {
        "target": "remote",
        "backend_target": {
            "target_host": "compute.example",
            "target_user": "user",
            "remote_dir": "/bt/path",
        },
        "pricing_model": "DDPG",
        "execution_mode": "eval",
        "CES_CONFIG_JSON": json.dumps(_JAVA_CONFIG),
    }

    try:
        from sim_worker.tasks import _run_remote_simulation

        await _run_remote_simulation("test-exp-123", payload, "/dummy/root")
    except Exception as e:
        pass

    assert (
        payload.get("pretrained_model_remote_path")
        == f"{REMOTE_MODEL_ROOT}/tC_s20_d1000_homo_steady"
    )


_JAVA_CONFIG = {
    "version": "2.0",
    "pricing_model": "DDPG",
    "execution_mode": "eval",
    "simulation": {"duration": 60, "seed": 42, "evaluationSeed": 142},
    "pricing": {"model": "DDPG", "ddpg": {"batchSize": 128, "tau": 0.005}},
    "execution": {"mode": "eval", "train": False, "iterations": 100},
    "paths": {"outputFolder": "ces_output/", "modelFolder": "ces_models/"},
}
_BUNDLE = f"{REMOTE_MODEL_ROOT}/tC_s20_d1000_homo_steady"


def _remote_ddpg_payload(mode):
    config = json.loads(json.dumps(_JAVA_CONFIG))
    config["execution_mode"] = mode
    config["execution"].update(mode=mode, train=mode != "eval")
    return {
        "target": "remote",
        "backend_target": {
            "target_host": "compute.example",
            "target_user": "user",
            "remote_dir": "/bt/path",
        },
        "pricing_model": "DDPG",
        "execution_mode": mode,
        "CES_CONFIG_JSON": json.dumps(config),
    }


async def _run_remote_recording_commands(payload, metadata_stdout):
    """Run the remote flow with every subprocess stubbed; return commands and logs."""
    from sim_worker.tasks import _run_remote_simulation

    commands = []

    def make_proc(stdout):
        proc = mock.AsyncMock()
        proc.returncode = 0
        proc.communicate.return_value = (stdout, b"")
        return proc

    def side_effect(*args, **kwargs):
        text = " ".join(str(x) for x in args)
        commands.append(text)
        if "checkpoint_metadata.json" in text:
            return make_proc(metadata_stdout)
        return make_proc(b"")

    with mock.patch("asyncio.create_subprocess_exec", side_effect=side_effect), mock.patch(
        "services.metrics_streamer.publish_log"
    ), mock.patch("sim_worker.tasks.LogBuffer") as log_buffer:
        log_buffer.return_value.add_log = mock.AsyncMock()
        log_buffer.return_value.flush_final = mock.AsyncMock()
        log_buffer.return_value.host_log_path = "/dummy/log/path"
        try:
            await _run_remote_simulation("test-exp-123", payload, "/dummy/root")
        except Exception:  # the stubbed flow stops at a later step
            pass
        logs = [str(c.args[0]) for c in log_buffer.return_value.add_log.call_args_list]
    return commands, logs


@pytest.mark.asyncio
async def test_remote_ddpg_train_neither_loads_nor_modifies_library_bundle():
    for mode in ("train", "both"):
        payload = _remote_ddpg_payload(mode)
        commands, _ = await _run_remote_recording_commands(
            payload, f"{_BUNDLE}\n".encode()
        )
        assert payload.get("pretrained_model_remote_path") is None
        assert not any("checkpoint_metadata.json" in cmd for cmd in commands)
        assert not any(REMOTE_MODEL_ROOT in cmd for cmd in commands)


@pytest.mark.asyncio
async def test_remote_ddpg_eval_copies_bundle_instead_of_mounting_it():
    payload = _remote_ddpg_payload("eval")
    commands, _ = await _run_remote_recording_commands(
        payload, f"{_BUNDLE}\n".encode()
    )
    assert payload.get("pretrained_model_remote_path") == _BUNDLE
    mkdirs = [cmd for cmd in commands if "mkdir -p" in cmd and "/output" in cmd]
    assert mkdirs and all(_BUNDLE not in cmd for cmd in mkdirs)
    copies = [cmd for cmd in commands if "rsync" in cmd and _BUNDLE in cmd]
    assert copies and all("/models" in cmd for cmd in copies)


@pytest.mark.asyncio
async def test_remote_ddpg_eval_fails_on_ambiguous_bundles():
    payload = _remote_ddpg_payload("eval")
    commands, logs = await _run_remote_recording_commands(
        payload, f"{_BUNDLE}\n{_BUNDLE}_copy\n".encode()
    )
    assert any("ambiguous" in line for line in logs)
    assert payload.get("pretrained_model_remote_path") is None
    assert not any("rsync" in cmd for cmd in commands)


@pytest.mark.asyncio
async def test_remote_ddpg_bundle_lookup_matches_the_training_config_digest():
    from sim_worker.tasks import _training_config_digest

    payload = _remote_ddpg_payload("eval")
    commands, _ = await _run_remote_recording_commands(payload, b"")
    lookup = next(cmd for cmd in commands if "checkpoint_metadata.json" in cmd)
    assert _training_config_digest(payload["CES_CONFIG_JSON"]) in lookup


def test_training_config_digest_matches_the_container_entrypoint():
    import importlib.util
    from pathlib import Path

    from sim_worker.tasks import _training_config_digest

    path = Path(__file__).resolve().parents[3] / "docker" / "entrypoint.py"
    spec = importlib.util.spec_from_file_location("ces_entrypoint", path)
    entrypoint = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entrypoint)

    train = json.loads(_remote_ddpg_payload("train")["CES_CONFIG_JSON"])
    container_view = entrypoint._use_direct_json_config(train)
    eval_json = _remote_ddpg_payload("eval")["CES_CONFIG_JSON"]
    assert _training_config_digest(eval_json) == entrypoint._config_digest(
        container_view
    )
    other_seed = json.loads(eval_json)
    other_seed["simulation"]["seed"] = 43
    assert _training_config_digest(json.dumps(other_seed)) != _training_config_digest(
        eval_json
    )


@pytest.mark.asyncio
@mock.patch("asyncio.create_subprocess_exec")
@mock.patch("services.metrics_streamer.publish_log")
@mock.patch("sim_worker.tasks.LogBuffer")
async def test_remote_ddpg_auto_inject_pretrained_fallback(mock_log_buffer, mock_publish_log, mock_create_sub):
    """Verify eval-only DDPG requires an exact pretrained config match."""
    mock_instance = mock_log_buffer.return_value
    mock_instance.add_log = mock.AsyncMock()
    mock_instance.flush_final = mock.AsyncMock()
    mock_instance.host_log_path = "/dummy/log/path"

    # 1st call (metadata lookup) -> returns empty
    mock_proc_metadata_miss = mock.AsyncMock()
    mock_proc_metadata_miss.returncode = 0
    mock_proc_metadata_miss.communicate.return_value = (b"", b"")

    # 2nd call (find prefix lookup) -> returns 1 or empty
    mock_proc_find_fail = mock.AsyncMock()
    mock_proc_find_fail.returncode = 1
    mock_proc_find_fail.communicate.return_value = (b"", b"")

    # Other calls -> returncode=0
    mock_proc_ok = mock.AsyncMock()
    mock_proc_ok.returncode = 0
    mock_proc_ok.communicate.return_value = (b"", b"")

    def side_effect(*args, **kwargs):
        cmd = args
        if any("checkpoint_metadata.json" in str(x) for x in cmd):
            return mock_proc_metadata_miss
        if any("find" in str(x) for x in cmd):
            return mock_proc_find_fail
        return mock_proc_ok

    mock_create_sub.side_effect = side_effect

    payload = {
        "target": "remote",
        "backend_target": {
            "target_host": "compute.example",
            "target_user": "user",
            "remote_dir": "/bt/path",
        },
        "pricing_model": "DDPG",
        "execution_mode": "eval",
    }

    try:
        from sim_worker.tasks import _run_remote_simulation

        await _run_remote_simulation("test-exp-123", payload, "/dummy/root")
    except Exception as e:
        pass

    assert payload.get("pretrained_model_remote_path") is None


@pytest.mark.asyncio
@mock.patch("asyncio.create_subprocess_exec")
@mock.patch("services.metrics_streamer.publish_log")
@mock.patch("sim_worker.tasks.LogBuffer")
async def test_remote_ddpg_auto_inject_pretrained_ambiguous_prefix_uses_fallback(
    mock_log_buffer,
    mock_publish_log,
    mock_create_sub,
):
    """Verify nearby but wrong config folders are not auto-selected for eval-only DDPG."""
    mock_instance = mock_log_buffer.return_value
    mock_instance.add_log = mock.AsyncMock()
    mock_instance.flush_final = mock.AsyncMock()
    mock_instance.host_log_path = "/dummy/log/path"

    mock_proc_metadata_miss = mock.AsyncMock()
    mock_proc_metadata_miss.returncode = 0
    mock_proc_metadata_miss.communicate.return_value = (b"", b"")

    mock_proc_find_many = mock.AsyncMock()
    mock_proc_find_many.returncode = 0
    mock_proc_find_many.communicate.return_value = (
        f"{REMOTE_MODEL_ROOT}/tC_s20_d1000_homo_steady\n".encode()
        + f"{REMOTE_MODEL_ROOT}/tC_s20_d1000_hetero_burst\n".encode(),
        b"",
    )

    mock_proc_ok = mock.AsyncMock()
    mock_proc_ok.returncode = 0
    mock_proc_ok.communicate.return_value = (b"", b"")

    def side_effect(*args, **kwargs):
        cmd = args
        if any("checkpoint_metadata.json" in str(x) for x in cmd):
            return mock_proc_metadata_miss
        if any("find" in str(x) for x in cmd):
            return mock_proc_find_many
        return mock_proc_ok

    mock_create_sub.side_effect = side_effect

    payload = {
        "target": "remote",
        "backend_target": {
            "target_host": "compute.example",
            "target_user": "user",
            "remote_dir": "/bt/path",
        },
        "pricing_model": "DDPG",
        "execution_mode": "eval",
    }

    try:
        from sim_worker.tasks import _run_remote_simulation

        await _run_remote_simulation("test-exp-123", payload, "/dummy/root")
    except Exception:
        pass

    assert payload.get("pretrained_model_remote_path") is None


@pytest.mark.asyncio
@mock.patch("asyncio.create_subprocess_exec")
@mock.patch("services.metrics_streamer.publish_log")
@mock.patch("sim_worker.tasks.LogBuffer")
async def test_non_learning_remote_eval_ignores_pretrained_inputs(
    mock_log_buffer,
    mock_publish_log,
    mock_create_sub,
):
    """Non-learning pricing models must not enter DDPG pretrained lookup/sync paths."""
    mock_instance = mock_log_buffer.return_value
    mock_instance.add_log = mock.AsyncMock()
    mock_instance.flush_final = mock.AsyncMock()
    mock_instance.host_log_path = "/dummy/log/path"

    mock_proc_fail = mock.AsyncMock()
    mock_proc_fail.returncode = 1
    mock_proc_fail.communicate.return_value = (b"", b"stop-after-ignore")

    def side_effect(*args, **kwargs):
        cmd = args
        if any("checkpoint_metadata.json" in str(x) for x in cmd):
            raise AssertionError(
                "non-learning model should not resolve DDPG pretrained metadata"
            )
        return mock_proc_fail

    mock_create_sub.side_effect = side_effect

    payload = {
        "target": "remote",
        "backend_target": {
            "target_host": "compute.example",
            "target_user": "user",
            "remote_dir": "/bt/path",
        },
        "pricing_model": "Stackelberg",
        "execution_mode": "eval",
        "pretrained_model_remote_path": f"{REMOTE_MODEL_ROOT}/tC_s20_d1000_homo_steady",
        "pretrained_model_path": "/tmp/local-pretrained",
        "resume_run_remote_path": "/tmp/remote-run",
        "resume_run_local_path": "/tmp/local-run",
    }

    try:
        from sim_worker.tasks import _run_remote_simulation

        await _run_remote_simulation("test-exp-123", payload, "/dummy/root")
    except Exception:
        pass

    assert payload.get("pretrained_model_remote_path") is None
    assert payload.get("pretrained_model_path") is None
    assert payload.get("resume_run_remote_path") is None
    assert payload.get("resume_run_local_path") is None
