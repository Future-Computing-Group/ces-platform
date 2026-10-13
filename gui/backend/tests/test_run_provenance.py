import json
from pathlib import Path

import pytest

from services import run_provenance


def test_provenance_records_config_seeds_and_artifact_checksums(tmp_path, monkeypatch):
    output = tmp_path / "run" / "output"
    output.mkdir(parents=True)
    (output / "Sequential_simulation.csv").write_text("Result\n1\n", encoding="utf-8")
    config = tmp_path / "experiment_config.json"
    config.write_text('{"simulation":{"seed":42}}\n', encoding="utf-8")
    monkeypatch.setattr(
        run_provenance,
        "source_identity",
        lambda root: run_provenance.SourceIdentity("a" * 40, False),
    )

    provenance = run_provenance.build_provenance(
        experiment_id="exp-1",
        output_dirs=[output],
        config_file=config,
        payload={"seed": 42, "evaluation_seed": 777, "target": "local"},
        repo_root=tmp_path,
    )
    destination = run_provenance.write_provenance(tmp_path / "run" / "provenance.json", provenance)

    stored = json.loads(destination.read_text(encoding="utf-8"))
    assert stored["seed_roles"]["training_base_seed"] == 42
    assert stored["seed_roles"]["evaluation_seed"] == 777
    assert stored["configuration"]["sha256"]
    assert stored["artifacts"][0]["path"] == "Sequential_simulation.csv"
    assert stored["artifacts"][0]["sha256"]


def test_publication_strict_rejects_dirty_or_unidentified_container(tmp_path):
    base = {
        "schema_version": "1.0",
        "experiment_id": "exp-1",
        "artifacts": [{"path": "result.csv"}],
        "source": {"git_revision": "a" * 40, "dirty_worktree": True},
        "runtime": {"container_digest": "sha256:abc"},
    }
    with pytest.raises(run_provenance.ProvenanceError, match="clean, committed"):
        run_provenance.write_provenance(tmp_path / "provenance.json", base, publication_strict=True)

    base["source"]["dirty_worktree"] = False
    base["runtime"]["container_digest"] = None
    with pytest.raises(run_provenance.ProvenanceError, match="complete container or SIF"):
        run_provenance.write_provenance(tmp_path / "provenance.json", base, publication_strict=True)


def test_finalize_writes_portable_output_manifest_with_provider_role(tmp_path, monkeypatch):
    output = tmp_path / "run" / "output"
    output.mkdir(parents=True)
    (output / "Sequential_simulation.csv").write_text("Result\n1\n", encoding="utf-8")
    (output / "Sequential_simulation_providers.csv").write_text(
        "ProviderId,Revenue\nprovider-a,1\n", encoding="utf-8"
    )
    config = tmp_path / "resolved.json"
    document = {"version": "2.0", "simulation": {"seed": 42}}
    config.write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr(
        run_provenance,
        "source_identity",
        lambda root: run_provenance.SourceIdentity("a" * 40, False),
    )

    destination = run_provenance.finalize_run_provenance(
        experiment_id="exp-provider",
        output_dirs=[output],
        config_file=config,
        payload={
            "seed": 42,
            "evaluation_seed": 142,
            "container_image": "registry.example/ces:1",
            "container_digest": "sha256:" + "b" * 64,
        },
        repo_root=tmp_path,
        destination=tmp_path / "run" / "provenance.json",
    )

    manifest = json.loads(destination.with_name("output_manifest.json").read_text())
    assert manifest["schema"] == "ces-output-manifest/v1"
    assert manifest["provenance"]["runtimeImage"].endswith("@sha256:" + "b" * 64)
    assert {artifact["role"] for artifact in manifest["artifacts"]} >= {
        "resolved-config", "aggregate-metrics", "provider-metrics",
    }


def test_remote_runtime_receipt_overrides_unverified_submission_identity(tmp_path, monkeypatch):
    output = tmp_path / "run" / "output"
    output.mkdir(parents=True)
    (output / "Sequential_simulation.csv").write_text("Result\n1\n", encoding="utf-8")
    digest = "c" * 64
    (output / "runtime_artifact.json").write_text(
        json.dumps({
            "schema": "ces-runtime-artifact/v1",
            "runtime": "apptainer",
            "source": "oras://ghcr.io/example/ces:release",
            "resolved": f"/scratch/.ces/images/sif-sha256-{digest}.sif",
            "sha256": digest,
            "cache_status": "cache-hit",
        }),
        encoding="utf-8",
    )
    config = tmp_path / "resolved.json"
    config.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(
        run_provenance,
        "source_identity",
        lambda root: run_provenance.SourceIdentity("a" * 40, False),
    )

    provenance = run_provenance.build_provenance(
        experiment_id="remote-exp",
        output_dirs=[output],
        config_file=config,
        payload={"target": "remote", "container_image": "mutable:old"},
        repo_root=tmp_path,
    )

    assert provenance["runtime"]["container_image"] == "oras://ghcr.io/example/ces:release"
    assert provenance["runtime"]["apptainer_sif_sha256"] == digest
    assert provenance["runtime"]["artifact_cache_status"] == "cache-hit"
    assert provenance["runtime"]["artifact_receipt_verified"] is True


def test_publication_strict_requires_verified_receipt_for_remote_run(tmp_path):
    provenance = {
        "schema_version": "1.0",
        "experiment_id": "remote-exp",
        "artifacts": [{"path": "result.csv"}],
        "source": {"git_revision": "a" * 40, "dirty_worktree": False},
        "runtime": {
            "target": "remote",
            "container_runtime": "docker",
            "container_digest": "sha256:" + "b" * 64,
            "artifact_receipt_verified": False,
        },
    }
    with pytest.raises(run_provenance.ProvenanceError, match="verified runtime artifact receipt"):
        run_provenance.write_provenance(
            tmp_path / "provenance.json", provenance, publication_strict=True
        )


def test_runtime_receipt_must_match_claimed_sif_digest(tmp_path, monkeypatch):
    output = tmp_path / "output"
    output.mkdir()
    (output / "result.csv").write_text("value\n1\n", encoding="utf-8")
    (output / "runtime_artifact.json").write_text(
        json.dumps({
            "schema": "ces-runtime-artifact/v1",
            "runtime": "apptainer",
            "source": "",
            "resolved": "/shared/ces.sif",
            "sha256": "a" * 64,
            "cache_status": "cache-hit",
        }),
        encoding="utf-8",
    )
    config = tmp_path / "config.json"
    config.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(
        run_provenance,
        "source_identity",
        lambda root: run_provenance.SourceIdentity("c" * 40, False),
    )
    with pytest.raises(run_provenance.ProvenanceError, match="does not match"):
        run_provenance.build_provenance(
            experiment_id="mismatch",
            output_dirs=[output],
            config_file=config,
            payload={
                "target": "remote",
                "container_runtime": "apptainer",
                "apptainer_sif_sha256": "b" * 64,
            },
            repo_root=tmp_path,
        )
