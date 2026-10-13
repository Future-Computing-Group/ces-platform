"""Immutable, schema-validated provenance manifests for completed CES runs."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from services.runtime_artifacts import (
    RuntimeArtifactError,
    normalize_sha256,
    runtime_identity_from_receipt,
)


SCHEMA_VERSION = "1.0"
_IGNORED_NAMES = {"provenance.json", "output_manifest.json"}


class ProvenanceError(ValueError):
    """Raised when a publication provenance manifest cannot be trusted."""


@dataclass(frozen=True)
class SourceIdentity:
    revision: str | None
    dirty: bool | None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run(args: Sequence[str], *, cwd: Path | None = None) -> str | None:
    try:
        completed = subprocess.run(
            list(args),
            cwd=str(cwd) if cwd else None,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout.strip() or completed.stderr.strip() or None


def source_identity(repo_root: Path) -> SourceIdentity:
    revision = _run(["git", "rev-parse", "HEAD"], cwd=repo_root)
    status = _run(["git", "status", "--porcelain"], cwd=repo_root)
    if revision is None:
        return SourceIdentity(None, None)
    return SourceIdentity(revision, bool(status))


def _artifact_records(output_dirs: Iterable[str | os.PathLike[str]]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    visited: set[Path] = set()
    for root_index, raw_root in enumerate(output_dirs):
        root = Path(raw_root).expanduser()
        if not root.is_dir():
            continue
        root = root.resolve()
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.is_symlink() or path.name in _IGNORED_NAMES:
                continue
            resolved = path.resolve()
            if resolved in visited or ".tmp-" in path.name:
                continue
            visited.add(resolved)
            records.append(
                {
                    "root_index": root_index,
                    "path": path.relative_to(root).as_posix(),
                    "size_bytes": path.stat().st_size,
                    "sha256": _sha256_file(path),
                }
            )
    return records


def _checkpoint_records(output_dirs: Iterable[str | os.PathLike[str]]) -> list[dict[str, Any]]:
    checkpoints: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for raw_root in output_dirs:
        root = Path(raw_root).expanduser()
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("checkpoint_metadata.json")):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            try:
                metadata = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ProvenanceError(f"Invalid checkpoint metadata {path}: {exc}") from exc
            checkpoints.append(
                {
                    "path": str(path),
                    "generation_id": metadata.get("generation_id"),
                    "last_completed_round": metadata.get("last_completed_round"),
                    "state_sha256": metadata.get("state_sha256"),
                    "manifest_sha256": _sha256_file(path),
                }
            )
    return checkpoints


def _runtime_artifact_receipt(
    output_dirs: Iterable[str | os.PathLike[str]],
) -> dict[str, str] | None:
    """Load the verified runtime receipt synchronized from a remote target."""
    identities: list[dict[str, str]] = []
    seen: set[Path] = set()
    for raw_root in output_dirs:
        root = Path(raw_root).expanduser()
        if not root.is_dir():
            continue
        candidates = [root / "runtime_artifact.json", *root.rglob("runtime_artifact.json")]
        for path in candidates:
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
                identities.append(runtime_identity_from_receipt(document))
            except (OSError, json.JSONDecodeError, RuntimeArtifactError) as exc:
                raise ProvenanceError(f"Invalid runtime artifact receipt {path}: {exc}") from exc
    if not identities:
        return None
    canonical = identities[0]
    if any(
        (item["runtime"], item["source"], item["sha256"])
        != (canonical["runtime"], canonical["source"], canonical["sha256"])
        for item in identities[1:]
    ):
        raise ProvenanceError("Conflicting runtime artifact receipts were found in run outputs")
    return canonical


def _provenance_digest(value: object, *, field: str) -> str:
    """Normalize a configured digest and expose validation as provenance errors."""
    try:
        return normalize_sha256(value, field=field)
    except RuntimeArtifactError as exc:
        raise ProvenanceError(str(exc)) from exc


def build_provenance(
    *,
    experiment_id: str,
    output_dirs: Iterable[str | os.PathLike[str]],
    config_file: str | os.PathLike[str],
    payload: Mapping[str, Any],
    repo_root: str | os.PathLike[str],
) -> dict[str, Any]:
    roots = [str(Path(path).expanduser()) for path in output_dirs]
    config_path = Path(config_file).expanduser()
    if not config_path.is_file():
        raise ProvenanceError(f"Resolved experiment configuration is missing: {config_path}")
    artifacts = _artifact_records(roots)
    if not artifacts:
        raise ProvenanceError("No completed run artifacts were found for provenance")

    identity = source_identity(Path(repo_root).expanduser())
    training_seed = int(payload.get("seed", 42))
    raw_evaluation_seed = payload.get("evaluation_seed", payload.get("evaluationSeed"))
    evaluation_seed = int(raw_evaluation_seed) if raw_evaluation_seed is not None else training_seed + 100
    java_version = _run(["java", "-version"])
    runtime_receipt = _runtime_artifact_receipt(roots)
    configured_image = (
        payload.get("container_image")
        or payload.get("docker_image")
        or os.getenv("CES_DOCKER_IMAGE")
    )
    configured_runtime = str(payload.get("container_runtime") or "").strip().lower()
    claimed_container_digest = _provenance_digest(
        payload.get("container_digest") or os.getenv("CES_CONTAINER_IMAGE_DIGEST"),
        field="container_digest",
    )
    claimed_sif_sha256 = _provenance_digest(
        payload.get("apptainer_sif_sha256") or os.getenv("CES_APPTAINER_SIF_SHA256"),
        field="apptainer_sif_sha256",
    )
    container_digest = f"sha256:{claimed_container_digest}" if claimed_container_digest else None
    sif_sha256 = claimed_sif_sha256 or None
    if runtime_receipt:
        if configured_runtime and configured_runtime != runtime_receipt["runtime"]:
            raise ProvenanceError(
                "Runtime artifact receipt does not match the configured container runtime"
            )
        configured_image = runtime_receipt["source"] or configured_image
        if runtime_receipt["runtime"] == "docker":
            if claimed_container_digest and claimed_container_digest != runtime_receipt["sha256"]:
                raise ProvenanceError(
                    "Verified Docker runtime digest does not match container_digest"
                )
            container_digest = f"sha256:{runtime_receipt['sha256']}"
        else:
            if claimed_sif_sha256 and claimed_sif_sha256 != runtime_receipt["sha256"]:
                raise ProvenanceError(
                    "Verified SIF digest does not match apptainer_sif_sha256"
                )
            sif_sha256 = runtime_receipt["sha256"]
        runtime_name = runtime_receipt["runtime"]
    else:
        runtime_name = configured_runtime or ("apptainer" if sif_sha256 and not container_digest else "docker")
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment_id": experiment_id,
        "created_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "source": {
            "git_revision": identity.revision,
            "dirty_worktree": identity.dirty,
        },
        "runtime": {
            "python_version": platform.python_version(),
            "java_version": java_version,
            "platform": platform.platform(),
            "target": payload.get("target"),
            "target_name": payload.get("target_name"),
            "container_runtime": runtime_name,
            "container_image": configured_image,
            "container_digest": container_digest,
            "apptainer_sif_sha256": sif_sha256,
            "artifact_receipt_verified": runtime_receipt is not None,
            "artifact_resolved": runtime_receipt.get("resolved") if runtime_receipt else None,
            "artifact_cache_status": (
                runtime_receipt.get("cache_status")
                if runtime_receipt
                else payload.get("runtime_artifact_cache_status")
            ),
        },
        "seed_roles": {
            "training_base_seed": training_seed,
            "evaluation_seed": evaluation_seed,
            "training_round_rule": "base_seed + round_index",
        },
        "configuration": {
            "path": str(config_path.resolve()),
            "size_bytes": config_path.stat().st_size,
            "sha256": _sha256_file(config_path),
        },
        "checkpoint_generations": _checkpoint_records(roots),
        "artifact_roots": roots,
        "artifacts": artifacts,
    }


def validate_provenance(provenance: Mapping[str, Any], *, publication_strict: bool = False) -> None:
    if provenance.get("schema_version") != SCHEMA_VERSION:
        raise ProvenanceError("Unsupported provenance schema version")
    if not provenance.get("experiment_id") or not provenance.get("artifacts"):
        raise ProvenanceError("Provenance requires an experiment ID and artifact checksums")
    source = provenance.get("source")
    if not isinstance(source, Mapping):
        raise ProvenanceError("Provenance source identity is missing")
    if publication_strict:
        if not source.get("git_revision") or source.get("dirty_worktree") is not False:
            raise ProvenanceError("Publication runs require a clean, committed Git revision")
        runtime = provenance.get("runtime")
        if not isinstance(runtime, Mapping):
            raise ProvenanceError("Publication runs require runtime provenance")
        if str(runtime.get("target") or "").lower() == "remote" and not runtime.get(
            "artifact_receipt_verified"
        ):
            raise ProvenanceError(
                "Publication remote runs require a synchronized, verified runtime artifact receipt"
            )
        runtime_name = str(runtime.get("container_runtime") or "").strip().lower()
        field = "apptainer_sif_sha256" if runtime_name == "apptainer" else "container_digest"
        digest = _provenance_digest(runtime.get(field), field=field)
        if not digest:
            raise ProvenanceError(
                "Publication runs require a complete container or SIF SHA-256 digest"
            )


def write_provenance(
    destination: str | os.PathLike[str],
    provenance: Mapping[str, Any],
    *,
    publication_strict: bool = False,
) -> Path:
    validate_provenance(provenance, publication_strict=publication_strict)
    destination_path = Path(destination).expanduser()
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(provenance, indent=2, sort_keys=True) + "\n"
    descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{destination_path.name}.tmp-", dir=str(destination_path.parent)
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, destination_path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return destination_path


def _artifact_role(path: str) -> str:
    name = Path(path).name.lower()
    if name.endswith("_providers.csv"):
        return "provider-metrics"
    if "price" in name:
        return "price-trace"
    if "queue" in name:
        return "queue-trace"
    if "carbon" in name:
        return "carbon-trace"
    if name.endswith("simulation.csv"):
        return "aggregate-metrics"
    if name.endswith((".log", ".txt")):
        return "log"
    if name.endswith((".zip", ".ser", ".dat")):
        return "model"
    return "other"


def build_output_manifest(provenance: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
    """Convert internal provenance into the portable output-import contract."""
    configuration = provenance["configuration"]
    config_path = Path(str(configuration["path"]))
    try:
        config_document = json.loads(config_path.read_text(encoding="utf-8"))
        canonical = json.dumps(
            config_document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        canonical_config_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    except (OSError, json.JSONDecodeError) as exc:
        raise ProvenanceError(f"Cannot canonicalize resolved config {config_path}: {exc}") from exc
    reviewed_hash = payload.get("reviewed_config_sha256") or payload.get("expected_config_sha256")
    if reviewed_hash and reviewed_hash != canonical_config_hash:
        raise ProvenanceError("Resolved configuration changed after the reviewed hash was recorded")

    runtime = provenance["runtime"]
    image = runtime.get("container_image")
    digest = runtime.get("container_digest")
    runtime_image = image
    if image and digest and "@sha256:" not in str(image):
        normalized_digest = str(digest)
        if not normalized_digest.startswith("sha256:"):
            normalized_digest = f"sha256:{normalized_digest}"
        runtime_image = f"{image}@{normalized_digest}"
    artifacts = [{
        "path": str(configuration["path"]),
        "role": "resolved-config",
        "bytes": int(configuration["size_bytes"]),
        "sha256": str(configuration["sha256"]),
    }]
    artifacts.extend({
        "path": str(record["path"]),
        "role": _artifact_role(str(record["path"])),
        "bytes": int(record["size_bytes"]),
        "sha256": str(record["sha256"]),
    } for record in provenance["artifacts"])
    return {
        "schema": "ces-output-manifest/v1",
        "runId": provenance["experiment_id"],
        "status": "completed",
        "resolvedConfigSha256": canonical_config_hash,
        "provenance": {
            "sourceCommit": provenance["source"].get("git_revision"),
            "sourceDirty": provenance["source"].get("dirty_worktree"),
            "runtimeImage": runtime_image,
            "runtimeArtifact": {
                "runtime": runtime.get("container_runtime"),
                "containerDigest": runtime.get("container_digest"),
                "sifSha256": runtime.get("apptainer_sif_sha256"),
                "resolved": runtime.get("artifact_resolved"),
                "receiptVerified": runtime.get("artifact_receipt_verified"),
            },
            "baseSeed": provenance["seed_roles"]["training_base_seed"],
            "evaluationSeed": provenance["seed_roles"]["evaluation_seed"],
        },
        "artifacts": artifacts,
    }


def finalize_run_provenance(
    *,
    experiment_id: str,
    output_dirs: Iterable[str | os.PathLike[str]],
    config_file: str | os.PathLike[str],
    payload: Mapping[str, Any],
    repo_root: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    publication_strict: bool = False,
) -> Path:
    provenance = build_provenance(
        experiment_id=experiment_id,
        output_dirs=output_dirs,
        config_file=config_file,
        payload=payload,
        repo_root=repo_root,
    )
    provenance_path = write_provenance(
        destination, provenance, publication_strict=publication_strict
    )
    output_manifest = build_output_manifest(provenance, payload)
    write_provenance_document(
        provenance_path.with_name("output_manifest.json"), output_manifest
    )
    return provenance_path


def write_provenance_document(destination: Path, document: Mapping[str, Any]) -> Path:
    """Atomically write a derived portable manifest without re-validating provenance."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{destination.name}.tmp-", dir=str(destination.parent)
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(document, indent=2, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, destination)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return destination
