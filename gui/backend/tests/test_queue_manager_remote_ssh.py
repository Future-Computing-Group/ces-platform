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


def test_remote_target_without_user_fails_before_network_access() -> None:
    with pytest.raises(ValueError, match="target_user is required"):
        queue_manager._build_remote_ssh({"target_host": "compute.example"})


def test_ssh_alias_does_not_require_an_explicit_user() -> None:
    ssh = queue_manager._build_remote_ssh({"target_host": "my-cluster", "use_ssh_config": True})
    assert ssh is not None
    assert ssh["target_ssh"] == "my-cluster"
