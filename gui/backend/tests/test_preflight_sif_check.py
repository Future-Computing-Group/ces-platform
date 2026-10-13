from __future__ import annotations

import sys

from scripts import preflight_sif_check


def test_preflight_requires_operator_target_before_ssh(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["preflight_sif_check.py"])
    def refuse_network(*args, **kwargs):
        raise AssertionError("SSH must not run without an explicit target")
    monkeypatch.setattr(preflight_sif_check, "_ssh_run", refuse_network)
    assert preflight_sif_check.main() == 2
    assert "--ssh-host and --sif-path are required" in capsys.readouterr().out


def test_runtime_prefix_quotes_sif_path_and_detects_supported_commands() -> None:
    prefix = preflight_sif_check._runtime_prefix("/scratch/project/CES images/release.sif")
    assert "for c in apptainer appcontainer singularity" in prefix
    assert "'/scratch/project/CES images/release.sif'" in prefix


def test_preflight_rejects_incomplete_expected_digest(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        ["preflight_sif_check.py", "--expected-sha256", "sha256:short"],
    )
    assert preflight_sif_check.main() == 2
    assert "complete SHA-256" in capsys.readouterr().out


def test_preflight_verifies_expected_sif_bytes(monkeypatch) -> None:
    digest = "a" * 64
    monkeypatch.setattr(
        sys,
        "argv",
        ["preflight_sif_check.py", "--ssh-host", "cluster.example", "--sif-path", "/shared/ces.sif", "--expected-sha256", digest],
    )
    monkeypatch.setattr(preflight_sif_check, "check_sif_exists", lambda host, path: True)
    monkeypatch.setattr(
        preflight_sif_check,
        "_ssh_run",
        lambda host, command, timeout=30: (0, digest + "\n", ""),
    )
    monkeypatch.setattr(
        preflight_sif_check, "extract_entrypoint_version", lambda host, path: "release-v1"
    )
    monkeypatch.setattr(
        preflight_sif_check, "check_multi_round_support", lambda host, path: True
    )
    assert preflight_sif_check.main() == 0
