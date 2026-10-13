from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest
import docker

from services import docker_runner
from services.runtime_artifacts import (
    RuntimeArtifactError,
    build_apptainer_ensure_script,
    build_remote_docker_ensure_script,
    digest_from_reference,
    resolve_apptainer_artifact,
    resolve_docker_reference,
    runtime_identity_from_receipt,
)


DIGEST_A = "a" * 64
DIGEST_B = "b" * 64


def test_docker_reference_is_pinned_and_mismatches_fail() -> None:
    reference, digest = resolve_docker_reference("registry.example/ces:latest", f"sha256:{DIGEST_A}")
    assert reference == f"registry.example/ces@sha256:{DIGEST_A}"
    assert digest == DIGEST_A
    assert digest_from_reference(reference) == DIGEST_A

    with pytest.raises(RuntimeArtifactError, match="does not match"):
        resolve_docker_reference(f"registry.example/ces@sha256:{DIGEST_A}", DIGEST_B)


def test_apptainer_cache_path_is_content_addressed_and_shared(tmp_path: Path) -> None:
    source = f"docker://ghcr.io/example/ces@sha256:{DIGEST_A}"
    first = resolve_apptainer_artifact(remote_root=str(tmp_path), source=source)
    second = resolve_apptainer_artifact(
        remote_root=str(tmp_path),
        source=source,
        requested_sif_path=str(tmp_path / "legacy-name.sif"),
    )
    assert first.sif_path == second.sif_path
    assert first.sif_path.endswith(f"oci-sha256-{DIGEST_A}.sif")
    assert "/.ces/runtime-artifacts/images/" in first.sif_path
    assert not first.pre_staged


def test_apptainer_mutable_source_requires_explicit_development_opt_in(tmp_path: Path) -> None:
    with pytest.raises(RuntimeArtifactError, match="must use @sha256"):
        resolve_apptainer_artifact(
            remote_root=str(tmp_path),
            source="docker://ghcr.io/example/ces:latest",
        )

    artifact = resolve_apptainer_artifact(
        remote_root=str(tmp_path),
        source="docker://ghcr.io/example/ces:latest",
        allow_mutable_source=True,
    )
    assert artifact.allow_mutable_source
    assert "source-sha256-" in artifact.sif_path


def test_pre_staged_sif_remains_supported(tmp_path: Path) -> None:
    sif = tmp_path / "images" / "existing.sif"
    artifact = resolve_apptainer_artifact(
        remote_root=str(tmp_path),
        requested_sif_path=str(sif),
        expected_sif_sha256=DIGEST_B,
    )
    assert artifact.pre_staged
    assert artifact.sif_path == str(sif)
    assert artifact.expected_sif_sha256 == DIGEST_B


def _write_fake_apptainer(path: Path, source_file: Path, pull_counter: Path) -> None:
    path.write_text(
        """#!/bin/bash
set -euo pipefail
case "$1" in
  --version) echo 'apptainer version 1.test' ;;
  pull)
    if [ -n "${CES_TEST_ARGS_FILE:-}" ]; then
      printf '%s\\n' "$@" > "$CES_TEST_ARGS_FILE"
    fi
    sleep 0.2
    shift
    if [ "${1:-}" = "--authfile" ]; then
      test -r "$2"
      shift 2
    fi
    cp "$CES_TEST_SOURCE_FILE" "$1"
    printf 'pull\\n' >> "$CES_TEST_PULL_COUNTER"
    ;;
  inspect) test -s "$2" ;;
  *) exit 2 ;;
esac
""",
        encoding="utf-8",
    )
    path.chmod(0o755)
    source_file.write_bytes(b"deterministic fake SIF\n")
    pull_counter.write_text("", encoding="utf-8")


def test_concurrent_apptainer_materialization_pulls_once_and_writes_receipts(tmp_path: Path) -> None:
    fake_apptainer = tmp_path / "apptainer"
    source_file = tmp_path / "source.sif"
    pull_counter = tmp_path / "pull-count.txt"
    _write_fake_apptainer(fake_apptainer, source_file, pull_counter)
    expected = hashlib.sha256(source_file.read_bytes()).hexdigest()
    artifact = resolve_apptainer_artifact(
        remote_root=str(tmp_path),
        source="oras://registry.example/ces:release",
        expected_sif_sha256=expected,
        artifact_cache_dir=str(tmp_path / "shared-cache"),
    )

    env = {
        **os.environ,
        "CES_TEST_SOURCE_FILE": str(source_file),
        "CES_TEST_PULL_COUNTER": str(pull_counter),
    }
    processes: list[subprocess.Popen[str]] = []
    receipts = [tmp_path / "run-a" / "runtime_artifact.json", tmp_path / "run-b" / "runtime_artifact.json"]
    for index, receipt in enumerate(receipts):
        script = (
            "set -euo pipefail\n"
            f"LOG={tmp_path / f'run-{index}.log'}\n"
            f"APPTAINER_CMD={fake_apptainer}\n"
            + build_apptainer_ensure_script(artifact, receipt_path=str(receipt))
        )
        processes.append(
            subprocess.Popen(
                ["/bin/bash"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
        )
        assert processes[-1].stdin is not None
        processes[-1].stdin.write(script)
        processes[-1].stdin.close()

    failures = []
    for process in processes:
        stdout = process.stdout.read() if process.stdout else ""
        stderr = process.stderr.read() if process.stderr else ""
        return_code = process.wait(timeout=20)
        if return_code:
            failures.append((return_code, stdout, stderr))
    assert not failures
    assert pull_counter.read_text(encoding="utf-8").splitlines() == ["pull"]
    assert Path(artifact.sif_path).read_bytes() == source_file.read_bytes()

    documents = [json.loads(path.read_text(encoding="utf-8")) for path in receipts]
    assert {item["cache_status"] for item in documents} == {"materialized", "cache-hit"}
    assert all(item["sha256"] == expected for item in documents)


def test_remote_docker_script_pulls_on_miss_and_records_identity() -> None:
    script = build_remote_docker_ensure_script(
        docker_command="docker",
        image_reference=f"ghcr.io/example/ces@sha256:{DIGEST_A}",
        receipt_path="/tmp/run/runtime_artifact.json",
    )
    assert "docker image inspect" in script
    assert "docker pull" in script
    assert "CES_EXPECTED_IMAGE_SHA256=" in script
    assert "CES_DOCKER_REPOSITORY=ghcr.io/example/ces" in script
    assert "index($0, prefix) == 1" in script
    assert "ces-runtime-artifact/v1" in script


def test_apptainer_cache_hit_is_rehashed_from_bytes() -> None:
    artifact = resolve_apptainer_artifact(
        remote_root="/scratch/project/ces",
        requested_sif_path="/scratch/project/ces/image.sif",
        expected_sif_sha256=DIGEST_A,
    )
    script = build_apptainer_ensure_script(
        artifact, receipt_path="/scratch/project/ces/output/runtime_artifact.json"
    )
    assert 'CES_ARTIFACT_SHA256=$(ces_sha256 "$CES_SIF_PATH")' in script
    assert '$(cat "$CES_SIF_STAT_FILE")' not in script


def test_apptainer_pull_passes_authfile_explicitly(tmp_path: Path) -> None:
    """The generated command must work on targets that ignore auth env vars."""
    fake_apptainer = tmp_path / "apptainer"
    source_file = tmp_path / "source.sif"
    pull_counter = tmp_path / "pull-count.txt"
    arguments = tmp_path / "arguments.txt"
    authfile = tmp_path / "ghcr.json"
    authfile.write_text("{}\n", encoding="utf-8")
    _write_fake_apptainer(fake_apptainer, source_file, pull_counter)
    expected = hashlib.sha256(source_file.read_bytes()).hexdigest()
    artifact = resolve_apptainer_artifact(
        remote_root=str(tmp_path),
        source=f"docker://ghcr.io/example/ces@sha256:{DIGEST_A}",
        expected_sif_sha256=expected,
        authfile=str(authfile),
    )
    script = build_apptainer_ensure_script(
        artifact,
        receipt_path=str(tmp_path / "output" / "runtime_artifact.json"),
    )
    completed = subprocess.run(
        ["/bin/bash"],
        input=(
            "set -euo pipefail\n"
            f"LOG={tmp_path / 'materialization.log'}\n"
            f"APPTAINER_CMD={fake_apptainer}\n"
            + script
        ),
        text=True,
        capture_output=True,
        check=False,
        env={
            **os.environ,
            "CES_TEST_SOURCE_FILE": str(source_file),
            "CES_TEST_PULL_COUNTER": str(pull_counter),
            "CES_TEST_ARGS_FILE": str(arguments),
        },
    )

    assert completed.returncode == 0, completed.stderr
    observed = arguments.read_text(encoding="utf-8").splitlines()
    assert observed[:3] == ["pull", "--authfile", str(authfile)]
    assert observed[-1] == artifact.source
    assert pull_counter.read_text(encoding="utf-8").splitlines() == ["pull"]


def test_local_docker_resolver_reuses_cache_and_updates_provenance() -> None:
    image = type("Image", (), {"attrs": {"RepoDigests": [f"ghcr.io/example/ces@sha256:{DIGEST_A}"]}})()
    client = type("Client", (), {})()
    client.images = type("Images", (), {})()
    client.images.get = lambda reference: image
    pull_calls: list[str] = []
    client.images.pull = lambda reference: pull_calls.append(reference)
    config = {
        "docker_image": "ghcr.io/example/ces:release",
        "container_digest": f"sha256:{DIGEST_A}",
    }

    reference, digest, cache_status = docker_runner.ensure_docker_image(config, client=client)

    assert reference == f"ghcr.io/example/ces@sha256:{DIGEST_A}"
    assert digest == DIGEST_A
    assert cache_status == "cache-hit"
    assert config["container_digest"] == f"sha256:{DIGEST_A}"
    assert not pull_calls


def test_local_docker_resolver_pulls_only_when_missing() -> None:
    image = type("Image", (), {"attrs": {"RepoDigests": [f"ghcr.io/example/ces@sha256:{DIGEST_A}"]}})()
    client = type("Client", (), {})()
    client.images = type("Images", (), {})()

    def missing(_reference: str):
        raise docker.errors.ImageNotFound("not cached")

    pulls: list[str] = []
    client.images.get = missing

    def pull(reference: str):
        pulls.append(reference)
        return image

    client.images.pull = pull
    config = {"container_image": f"ghcr.io/example/ces@sha256:{DIGEST_A}"}

    _, _, cache_status = docker_runner.ensure_docker_image(config, client=client)

    assert cache_status == "materialized"
    assert pulls == [f"ghcr.io/example/ces@sha256:{DIGEST_A}"]


@pytest.mark.parametrize("reference", ["ces-sim", "ces-sim:latest"])
def test_missing_local_development_image_reports_build_instruction(reference: str) -> None:
    client = type("Client", (), {})()
    client.images = type("Images", (), {})()

    def missing(_reference: str) -> None:
        raise docker.errors.ImageNotFound("not cached")

    pulls: list[str] = []
    client.images.get = missing
    client.images.pull = lambda image: pulls.append(image)
    config = {"container_image": reference}

    with pytest.raises(RuntimeError, match="make build-sim"):
        docker_runner.ensure_docker_image(config, client=client)

    assert pulls == []
    assert "runtime_artifact_cache_status" not in config


def test_local_docker_resolver_rejects_unrelated_repository_digest() -> None:
    image = type(
        "Image",
        (),
        {"attrs": {"RepoDigests": [f"ghcr.io/other/ces@sha256:{DIGEST_A}"]}},
    )()
    client = type("Client", (), {})()
    client.images = type("Images", (), {})()
    client.images.get = lambda reference: image
    client.images.pull = lambda reference: image

    with pytest.raises(RuntimeError, match="digest mismatch"):
        docker_runner.ensure_docker_image(
            {
                "container_image": "ghcr.io/example/ces:release",
                "container_digest": DIGEST_A,
            },
            client=client,
        )


def test_runtime_receipt_requires_a_complete_digest() -> None:
    receipt = {
        "schema": "ces-runtime-artifact/v1",
        "runtime": "apptainer",
        "source": "oras://registry/ces:release",
        "resolved": "/shared/ces.sif",
        "sha256": DIGEST_A,
        "cache_status": "cache-hit",
    }
    identity = runtime_identity_from_receipt(receipt)
    assert identity["sha256"] == DIGEST_A

    receipt["sha256"] = "short"
    with pytest.raises(RuntimeArtifactError, match="complete SHA-256"):
        runtime_identity_from_receipt(receipt)


def test_runtime_receipt_requires_resolved_location_and_known_cache_status() -> None:
    receipt = {
        "schema": "ces-runtime-artifact/v1",
        "runtime": "apptainer",
        "source": "",
        "resolved": "",
        "sha256": DIGEST_A,
        "cache_status": "cache-hit",
    }
    with pytest.raises(RuntimeArtifactError, match="resolved location"):
        runtime_identity_from_receipt(receipt)

    receipt["resolved"] = "/shared/ces.sif"
    receipt["cache_status"] = "unverified"
    with pytest.raises(RuntimeArtifactError, match="cache status"):
        runtime_identity_from_receipt(receipt)
