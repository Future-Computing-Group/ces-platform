from __future__ import annotations

import json
from pathlib import Path
import re

import pytest
from jsonschema import Draft202012Validator, ValidationError


REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "schemas" / "ces-runtime-release-v1.schema.json"
DOCKERFILE_PATH = REPO_ROOT / "Dockerfile.simulation"
LOCK_PATH = REPO_ROOT / "docker" / "requirements-simulation.txt"
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "publish-runtime.yml"


def _schema() -> dict[str, object]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def test_runtime_release_schema_accepts_native_index_descriptor() -> None:
    schema = _schema()
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate({
        "schema": "ces-runtime-release/v1",
        "release": "ces-v0.2.0-rc2",
        "gitRevision": "a" * 40,
        "flavor": "native-multiarch",
        "architecture": "multi-arch",
        "ociReference": "ghcr.io/future-computing-group/ces-sim@sha256:" + "b" * 64,
        "ociDigest": "sha256:" + "b" * 64,
        "provenance": {
            "githubAttestation": "not-requested-non-public-repository",
            "repositoryVisibility": "private",
            "workflowRunUrl": "https://github.com/future-computing-group/ces/actions/runs/123",
        },
    })


def test_runtime_release_schema_rejects_mutable_reference() -> None:
    document = {
        "schema": "ces-runtime-release/v1",
        "release": "ces-v0.2.0-rc2",
        "gitRevision": "a" * 40,
        "flavor": "cuda11-amd64",
        "architecture": "amd64",
        "ociReference": "ghcr.io/future-computing-group/ces-sim:latest",
        "ociDigest": "sha256:" + "b" * 64,
        "provenance": {
            "githubAttestation": "published",
            "repositoryVisibility": "public",
            "workflowRunUrl": "https://github.com/future-computing-group/ces/actions/runs/123",
        },
    }
    with pytest.raises(ValidationError):
        Draft202012Validator(_schema()).validate(document)


def test_runtime_release_schema_rejects_attestation_visibility_mismatch() -> None:
    document = {
        "schema": "ces-runtime-release/v1",
        "release": "ces-v0.2.0-rc2",
        "gitRevision": "a" * 40,
        "flavor": "native-multiarch",
        "architecture": "multi-arch",
        "ociReference": "ghcr.io/future-computing-group/ces-sim@sha256:" + "b" * 64,
        "ociDigest": "sha256:" + "b" * 64,
        "provenance": {
            "githubAttestation": "published",
            "repositoryVisibility": "private",
            "workflowRunUrl": "https://github.com/future-computing-group/ces/actions/runs/123",
        },
    }
    with pytest.raises(ValidationError):
        Draft202012Validator(_schema()).validate(document)


def test_runtime_dockerfile_pins_external_images_and_python_artifacts() -> None:
    dockerfile = DOCKERFILE_PATH.read_text(encoding="utf-8")
    external_from_lines = [
        line for line in dockerfile.splitlines()
        if line.startswith("FROM ") and "FROM runtime" not in line
    ]
    assert external_from_lines
    assert all(re.search(r"@sha256:[0-9a-f]{64}(?:\s|$)", line) for line in external_from_lines)
    assert "pip3 install --no-cache-dir --require-hashes" in dockerfile

    lock = LOCK_PATH.read_text(encoding="utf-8")
    requirements = [line for line in lock.splitlines() if re.match(r"^[a-zA-Z0-9_-]+==", line)]
    hashes = re.findall(r"--hash=sha256:[0-9a-f]{64}", lock)
    assert len(requirements) == 7
    assert len(hashes) >= len(requirements)


def test_release_workflow_pins_third_party_actions_by_commit() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    uses = re.findall(r"^\s*uses:\s*([^\s#]+)", workflow, flags=re.MULTILINE)
    assert uses
    assert all(re.search(r"@[0-9a-f]{40}$", action) for action in uses)
    assert "target: runtime-native" in workflow
    assert "target: runtime-cuda11" in workflow


def test_release_workflow_preserves_native_diagnostics_and_requires_build_space() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")

    assert "fail-fast: false" in workflow
    assert "Reclaim runner disk for container build" in workflow
    assert "/usr/local/lib/android" in workflow
    assert "/usr/share/dotnet" in workflow
    assert "minimum_kib=\"$((20 * 1024 * 1024))\"" in workflow


def test_release_workflow_records_private_repository_attestation_boundary() -> None:
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")

    assert "if: ${{ github.event.repository.visibility == 'public' }}" in workflow
    assert '"not-requested-non-public-repository"' in workflow
    assert '"repositoryVisibility": visibility' in workflow
    assert '"workflowRunUrl": os.environ["WORKFLOW_RUN_URL"]' in workflow
