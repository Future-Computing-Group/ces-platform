from unittest.mock import AsyncMock

import pytest

from services import queue_manager
import pytest


def test_remote_ssh_builder_supports_direct_keyed_connection():
    ssh = queue_manager._build_remote_ssh({  # pylint: disable=protected-access
        "target_host": "compute.example",
        "target_user": "user",
        "ssh_key_path": "/tmp/.ssh/id_ed25519_puhti",
        "bastion_host": "none",
    })

    assert ssh is not None
    assert "-J" not in ssh["ssh_prefix"]
    assert ssh["ssh_prefix"][-1] == "user@compute.example"
    assert "/tmp/.ssh/id_ed25519_puhti" in ssh["ssh_prefix"]


async def _execute_like_openssh(
    args: list[str], timeout_sec: float = 45.0
) -> tuple[int, str, str]:
    """OpenSSH joins command arguments before the remote shell parses them."""
    import asyncio

    functions = """
squeue() { [ "$#" -gt 0 ] || return 64; }
sacct() {
    [ "$#" -gt 0 ] || return 64
    case " $* " in
      *--format=JobID,State*) printf '2278545|TIMEOUT|\\n';;
      *) printf 'TIMEOUT\\n';;
    esac
}
export -f squeue sacct
"""
    process = await asyncio.create_subprocess_exec(
        "bash",
        "-c",
        functions + " ".join(args[2:]),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    output, error = await asyncio.wait_for(process.communicate(), timeout=timeout_sec)
    return process.returncode, output.decode(), error.decode()


@pytest.mark.asyncio
async def test_remote_terminal_monitor_preserves_slurm_arguments(monkeypatch):
    config = {"target": "remote", "target_host": "fixture"}
    experiment = {
        "id": "fixture-exp",
        "status": "running",
        "config": config,
        "container_id": "slurm:2278545",
    }
    monkeypatch.setattr(
        queue_manager, "_build_remote_ssh", lambda _: {"ssh_prefix": ["ssh", "fixture"]}
    )
    monkeypatch.setattr(queue_manager, "_run_remote_cmd", _execute_like_openssh)
    monkeypatch.setattr(queue_manager, "_detached_remote_last_poll", {})
    monkeypatch.setattr(queue_manager, "_detached_remote_last_state", {})
    status = AsyncMock()
    state = AsyncMock()
    monkeypatch.setattr(queue_manager, "update_experiment_status", status)
    monkeypatch.setattr(queue_manager.metrics_streamer, "publish_log", AsyncMock())
    monkeypatch.setattr(queue_manager.metrics_streamer, "publish_state", state)

    await queue_manager._monitor_detached_remote_jobs([experiment])

    assert experiment["status"] == "failed"
    status.assert_awaited_once_with(
        "fixture-exp", "failed", failure_reason="SLURM_TIMEOUT"
    )
    assert state.await_args.args[1]["status"] == "failed"


@pytest.mark.asyncio
async def test_individual_slurm_query_preserves_remote_shell_program(monkeypatch):
    monkeypatch.setattr(
        queue_manager, "_build_remote_ssh", lambda _: {"ssh_prefix": ["ssh", "fixture"]}
    )
    monkeypatch.setattr(queue_manager, "_run_remote_cmd", _execute_like_openssh)
    result = await queue_manager._check_remote_slurm_state({"config": {}}, "2278545")
    assert result == "TIMEOUT"


def test_remote_target_without_user_fails_before_network_access() -> None:
    with pytest.raises(ValueError, match="target_user is required"):
        queue_manager._build_remote_ssh({"target_host": "compute.example"})


def test_ssh_alias_does_not_require_an_explicit_user() -> None:
    ssh = queue_manager._build_remote_ssh({"target_host": "my-cluster", "use_ssh_config": True})
    assert ssh is not None
    assert ssh["target_ssh"] == "my-cluster"


def test_case_id_keeps_seed_zero():
    from services.queue_manager import _default_case_id

    assert "_seed0_" in _default_case_id({"seed": 0})
    assert "_seed42_" in _default_case_id({})
