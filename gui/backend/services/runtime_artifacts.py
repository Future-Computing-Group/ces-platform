"""Content-addressed runtime artifact resolution for CES execution targets.

The resolver is intentionally independent from SSH and Slurm.  It turns the
runtime fields in a simulation request into an immutable Docker reference or a
shared Apptainer cache location, and produces fail-fast shell fragments used by
the remote worker.  Pulling/building is serialized on the target so concurrent
jobs cannot corrupt a shared SIF.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
import shlex
from dataclasses import dataclass
from typing import Literal, Mapping


SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
PINNED_OCI_RE = re.compile(r"@sha256:([0-9a-fA-F]{64})(?:$|[?#])")


class RuntimeArtifactError(ValueError):
    """Raised when a runtime artifact cannot be resolved safely."""


def normalize_sha256(value: object, *, field: str) -> str:
    """Return a lowercase 64-hex digest, accepting an optional sha256 prefix."""
    raw = str(value or "").strip().lower()
    if raw.startswith("sha256:"):
        raw = raw[7:]
    if not raw:
        return ""
    if not SHA256_RE.fullmatch(raw):
        raise RuntimeArtifactError(f"{field} must be a complete SHA-256 digest")
    return raw


def digest_from_reference(reference: str) -> str:
    """Extract the OCI digest from an immutable image reference, if present."""
    match = PINNED_OCI_RE.search(str(reference or "").strip())
    return match.group(1).lower() if match else ""


def docker_repository(reference: str) -> str:
    """Return a Docker repository name with any tag or digest removed."""
    ref = reference.removeprefix("docker://").strip()
    if "@" in ref:
        return ref.split("@", 1)[0]
    last_slash = ref.rfind("/")
    last_colon = ref.rfind(":")
    return ref[:last_colon] if last_colon > last_slash else ref


def resolve_docker_reference(image: str, explicit_digest: object = "") -> tuple[str, str]:
    """Resolve a Docker image plus optional digest to the exact run reference."""
    reference = str(image or "").strip().removeprefix("docker://")
    if not reference:
        raise RuntimeArtifactError("container image is required for Docker execution")
    embedded = digest_from_reference(reference)
    requested = normalize_sha256(explicit_digest, field="container_digest")
    if embedded and requested and embedded != requested:
        raise RuntimeArtifactError("container_digest does not match the digest in container_image")
    digest = requested or embedded
    if digest:
        reference = f"{docker_repository(reference)}@sha256:{digest}"
    return reference, digest


def immutable_apptainer_source(source: str, expected_sif_sha256: str = "") -> bool:
    """Return whether a remote source is immutable enough for cache reuse."""
    return bool(expected_sif_sha256 or digest_from_reference(source))


def _absolute_remote_path(path: str, *, field: str) -> str:
    normalized = posixpath.normpath(str(path or "").strip())
    if not normalized.startswith("/") or normalized == "/" or "/../" in f"/{normalized}/":
        raise RuntimeArtifactError(f"{field} must be a safe absolute remote path")
    return normalized


@dataclass(frozen=True)
class ApptainerArtifact:
    """Resolved shared SIF location and verification policy."""

    source: str
    sif_path: str
    expected_sif_sha256: str
    artifact_key: str
    artifact_cache_dir: str
    apptainer_cache_dir: str
    apptainer_tmp_dir: str
    authfile: str
    allow_mutable_source: bool
    pre_staged: bool


def resolve_apptainer_artifact(
    *,
    remote_root: str,
    source: object = "",
    requested_sif_path: object = "",
    expected_sif_sha256: object = "",
    artifact_cache_dir: object = "",
    apptainer_cache_dir: object = "",
    apptainer_tmp_dir: object = "",
    authfile: object = "",
    allow_mutable_source: bool = False,
) -> ApptainerArtifact:
    """Resolve an Apptainer source into a stable shared content-addressed path.

    An explicit SIF path remains supported when no source is configured.  When
    a source is configured the destination is always derived from its immutable
    identity, preventing a new image from silently reusing an old filename.
    """
    root = _absolute_remote_path(remote_root, field="remote root")
    image_source = str(source or "").strip()
    expected = normalize_sha256(expected_sif_sha256, field="apptainer_sif_sha256")
    explicit_sif = str(requested_sif_path or "").strip()

    cache_root_raw = str(artifact_cache_dir or "").strip() or posixpath.join(
        root, ".ces", "runtime-artifacts"
    )
    cache_root = _absolute_remote_path(cache_root_raw, field="runtime_artifact_cache_dir")

    if image_source:
        if not re.match(r"^(docker|oras|library|http|https)://", image_source):
            image_source = f"docker://{image_source.removeprefix('docker://')}"
        if not immutable_apptainer_source(image_source, expected) and not allow_mutable_source:
            raise RuntimeArtifactError(
                "Apptainer container_image must use @sha256:<digest>, or provide "
                "apptainer_sif_sha256; set runtime_artifact_allow_mutable=true only for development"
            )
        source_digest = digest_from_reference(image_source)
        if expected:
            key = f"sif-sha256-{expected}"
        elif source_digest:
            key = f"oci-sha256-{source_digest}"
        else:
            key = "source-sha256-" + hashlib.sha256(image_source.encode("utf-8")).hexdigest()
        sif_path = posixpath.join(cache_root, "images", f"{key}.sif")
        pre_staged = False
    else:
        if not explicit_sif:
            raise RuntimeArtifactError(
                "Apptainer execution requires container_image for automatic materialization "
                "or an existing apptainer_sif_path"
            )
        sif_path = _absolute_remote_path(explicit_sif, field="apptainer_sif_path")
        key_material = expected or hashlib.sha256(sif_path.encode("utf-8")).hexdigest()
        key = f"pre-staged-{key_material}"
        pre_staged = True

    appt_cache = _absolute_remote_path(
        str(apptainer_cache_dir or "").strip() or posixpath.join(cache_root, "apptainer-cache"),
        field="apptainer_cache_dir",
    )
    appt_tmp = _absolute_remote_path(
        str(apptainer_tmp_dir or "").strip() or posixpath.join(cache_root, "tmp"),
        field="apptainer_tmp_dir",
    )
    auth_path = str(authfile or "").strip()
    if auth_path:
        auth_path = _absolute_remote_path(auth_path, field="apptainer_authfile")

    return ApptainerArtifact(
        source=image_source,
        sif_path=sif_path,
        expected_sif_sha256=expected,
        artifact_key=key,
        artifact_cache_dir=cache_root,
        apptainer_cache_dir=appt_cache,
        apptainer_tmp_dir=appt_tmp,
        authfile=auth_path,
        allow_mutable_source=bool(allow_mutable_source),
        pre_staged=pre_staged,
    )


def _receipt_writer_script(
    *,
    receipt_path: str,
    runtime: Literal["docker", "apptainer"],
    source: str,
    resolved: str,
    digest_variable: str,
    cache_status_variable: str,
) -> str:
    """Return a small Python writer; argv avoids JSON/shell interpolation bugs."""
    return f"""python3 - {shlex.quote(receipt_path)} {shlex.quote(runtime)} {shlex.quote(source)} {shlex.quote(resolved)} \"${{{digest_variable}}}\" \"${{{cache_status_variable}}}\" <<'CES_ARTIFACT_RECEIPT_PY'
import json
import os
import sys
from datetime import datetime, timezone

path, runtime, source, resolved, digest, cache_status = sys.argv[1:]
payload = {{
    "schema": "ces-runtime-artifact/v1",
    "runtime": runtime,
    "source": source,
    "resolved": resolved,
    "sha256": digest.removeprefix("sha256:"),
    "cache_status": cache_status,
    "verified_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
}}
os.makedirs(os.path.dirname(path), exist_ok=True)
temporary = path + ".tmp-" + str(os.getpid())
with open(temporary, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=2, sort_keys=True)
    handle.write("\\n")
    handle.flush()
    os.fsync(handle.fileno())
os.replace(temporary, path)
CES_ARTIFACT_RECEIPT_PY"""


def build_apptainer_ensure_script(
    artifact: ApptainerArtifact,
    *,
    receipt_path: str,
) -> str:
    """Build a fail-fast, locked, atomic shared-SIF materialization script."""
    source_q = shlex.quote(artifact.source)
    sif_q = shlex.quote(artifact.sif_path)
    expected_q = shlex.quote(artifact.expected_sif_sha256)
    cache_q = shlex.quote(artifact.apptainer_cache_dir)
    tmp_q = shlex.quote(artifact.apptainer_tmp_dir)
    auth_q = shlex.quote(artifact.authfile)
    receipt = _receipt_writer_script(
        receipt_path=receipt_path,
        runtime="apptainer",
        source=artifact.source,
        resolved=artifact.sif_path,
        digest_variable="CES_ARTIFACT_SHA256",
        cache_status_variable="CES_ARTIFACT_CACHE_STATUS",
    )
    return f"""# Resolve the requested CES SIF once into a shared content-addressed cache.
umask 077
CES_IMAGE_SRC={source_q}
CES_SIF_PATH={sif_q}
CES_EXPECTED_SIF_SHA256={expected_q}
CES_APPTAINER_AUTHFILE={auth_q}
CES_ARTIFACT_CACHE_STATUS="cache-hit"
CES_ARTIFACT_SHA256=""
CES_SIF_LOCK="$CES_SIF_PATH.lock"
CES_SIF_SHA_FILE="$CES_SIF_PATH.sha256"
CES_SIF_STAT_FILE="$CES_SIF_PATH.stat"
ces_sha256() {{
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{{print $1}}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | awk '{{print $1}}'
    else
        echo "ERROR: sha256sum or shasum is required to verify CES runtime artifacts" >&2
        return 1
    fi
}}
mkdir -p "$(dirname "$CES_SIF_PATH")" {cache_q} {tmp_q}
export APPTAINER_CACHEDIR={cache_q}
export APPTAINER_TMPDIR={tmp_q}
export SINGULARITY_CACHEDIR={cache_q}
export SINGULARITY_TMPDIR={tmp_q}
if [ -n "$CES_APPTAINER_AUTHFILE" ]; then
    if [ ! -r "$CES_APPTAINER_AUTHFILE" ]; then
        echo "ERROR: Apptainer auth file is not readable: $CES_APPTAINER_AUTHFILE" | tee -a "$LOG"
        exit 1
    fi
    export APPTAINER_AUTHFILE="$CES_APPTAINER_AUTHFILE"
    export SINGULARITY_AUTHFILE="$CES_APPTAINER_AUTHFILE"
fi
if command -v flock >/dev/null 2>&1; then
    exec 9>"$CES_SIF_LOCK"
    flock -x 9
else
    CES_LOCK_DIR="$CES_SIF_LOCK.d"
    CES_LOCK_ATTEMPTS=0
    until mkdir "$CES_LOCK_DIR" 2>/dev/null; do
        CES_LOCK_ATTEMPTS=$((CES_LOCK_ATTEMPTS + 1))
        if [ "$CES_LOCK_ATTEMPTS" -ge 600 ]; then
            echo "ERROR: timed out waiting for shared SIF lock $CES_LOCK_DIR" | tee -a "$LOG"
            exit 1
        fi
        sleep 1
    done
    trap 'rmdir "$CES_LOCK_DIR" 2>/dev/null || true' EXIT
fi
if [ -L "$CES_SIF_PATH" ]; then
    echo "ERROR: refusing symlink at shared SIF path $CES_SIF_PATH" | tee -a "$LOG"
    exit 1
fi
CES_CURRENT_STAT=""
if [ -f "$CES_SIF_PATH" ]; then
    CES_CURRENT_STAT=$(stat -c '%s:%Y' "$CES_SIF_PATH" 2>/dev/null || stat -f '%z:%m' "$CES_SIF_PATH")
    # Publication identity must be based on the bytes used by this run.  A
    # size/mtime sidecar is useful metadata but is not a cryptographic check:
    # both attributes can be preserved while bytes change.
    CES_ARTIFACT_SHA256=$(ces_sha256 "$CES_SIF_PATH")
    if [ -n "$CES_EXPECTED_SIF_SHA256" ] && [ "$CES_ARTIFACT_SHA256" != "$CES_EXPECTED_SIF_SHA256" ]; then
        CES_QUARANTINE="$CES_SIF_PATH.corrupt.$(date -u +%Y%m%dT%H%M%SZ)"
        echo "WARNING: cached SIF checksum mismatch; moving it to $CES_QUARANTINE" | tee -a "$LOG"
        mv "$CES_SIF_PATH" "$CES_QUARANTINE"
        rm -f "$CES_SIF_SHA_FILE" "$CES_SIF_STAT_FILE"
        CES_ARTIFACT_SHA256=""
    elif ! "$APPTAINER_CMD" inspect "$CES_SIF_PATH" >/dev/null 2>&1; then
        CES_QUARANTINE="$CES_SIF_PATH.invalid.$(date -u +%Y%m%dT%H%M%SZ)"
        echo "WARNING: cached SIF failed inspection; moving it to $CES_QUARANTINE" | tee -a "$LOG"
        mv "$CES_SIF_PATH" "$CES_QUARANTINE"
        rm -f "$CES_SIF_SHA_FILE" "$CES_SIF_STAT_FILE"
        CES_ARTIFACT_SHA256=""
    fi
fi
if [ ! -f "$CES_SIF_PATH" ]; then
    if [ -z "$CES_IMAGE_SRC" ]; then
        echo "ERROR: pre-staged SIF is missing: $CES_SIF_PATH" | tee -a "$LOG"
        exit 1
    fi
    CES_ARTIFACT_CACHE_STATUS="materialized"
    CES_SIF_PARTIAL="$CES_SIF_PATH.partial.$$"
    CES_SHA_PARTIAL="$CES_SIF_SHA_FILE.partial.$$"
    CES_STAT_PARTIAL="$CES_SIF_STAT_FILE.partial.$$"
    trap 'rm -f "$CES_SIF_PARTIAL" "$CES_SHA_PARTIAL" "$CES_STAT_PARTIAL"; rmdir "${{CES_LOCK_DIR:-}}" 2>/dev/null || true' EXIT
    rm -f "$CES_SIF_PARTIAL" "$CES_SHA_PARTIAL" "$CES_STAT_PARTIAL"
    echo "Materializing shared CES SIF: $CES_IMAGE_SRC" | tee -a "$LOG"
    if [ -n "$CES_APPTAINER_AUTHFILE" ]; then
        # Apptainer 1.4 does not consistently consume APPTAINER_AUTHFILE for
        # docker:// pulls. Pass the documented flag explicitly so a target-side
        # Docker-style auth file is actually used.
        "$APPTAINER_CMD" pull --authfile "$CES_APPTAINER_AUTHFILE" "$CES_SIF_PARTIAL" "$CES_IMAGE_SRC" 2>&1 | tee -a "$LOG"
    else
        "$APPTAINER_CMD" pull "$CES_SIF_PARTIAL" "$CES_IMAGE_SRC" 2>&1 | tee -a "$LOG"
    fi
    test -s "$CES_SIF_PARTIAL"
    "$APPTAINER_CMD" inspect "$CES_SIF_PARTIAL" >/dev/null
    CES_ARTIFACT_SHA256=$(ces_sha256 "$CES_SIF_PARTIAL")
    if [ -n "$CES_EXPECTED_SIF_SHA256" ] && [ "$CES_ARTIFACT_SHA256" != "$CES_EXPECTED_SIF_SHA256" ]; then
        echo "ERROR: downloaded SIF checksum mismatch: expected $CES_EXPECTED_SIF_SHA256, got $CES_ARTIFACT_SHA256" | tee -a "$LOG"
        exit 1
    fi
    chmod 0444 "$CES_SIF_PARTIAL"
    CES_CURRENT_STAT=$(stat -c '%s:%Y' "$CES_SIF_PARTIAL" 2>/dev/null || stat -f '%z:%m' "$CES_SIF_PARTIAL")
    printf '%s\\n' "$CES_ARTIFACT_SHA256" > "$CES_SHA_PARTIAL"
    printf '%s\\n' "$CES_CURRENT_STAT" > "$CES_STAT_PARTIAL"
    mv "$CES_SIF_PARTIAL" "$CES_SIF_PATH"
    mv "$CES_SHA_PARTIAL" "$CES_SIF_SHA_FILE"
    mv "$CES_STAT_PARTIAL" "$CES_SIF_STAT_FILE"
fi
if [ -z "$CES_ARTIFACT_SHA256" ]; then
    CES_ARTIFACT_SHA256=$(ces_sha256 "$CES_SIF_PATH")
fi
CES_CURRENT_STAT=$(stat -c '%s:%Y' "$CES_SIF_PATH" 2>/dev/null || stat -f '%z:%m' "$CES_SIF_PATH")
printf '%s\\n' "$CES_ARTIFACT_SHA256" > "$CES_SIF_SHA_FILE"
printf '%s\\n' "$CES_CURRENT_STAT" > "$CES_SIF_STAT_FILE"
echo "CES runtime artifact: $CES_ARTIFACT_CACHE_STATUS $CES_SIF_PATH sha256:$CES_ARTIFACT_SHA256" | tee -a "$LOG"
{receipt}
if [ -n "${{CES_LOCK_DIR:-}}" ]; then
    rmdir "$CES_LOCK_DIR" 2>/dev/null || true
elif command -v flock >/dev/null 2>&1; then
    flock -u 9
    exec 9>&-
fi
trap - EXIT
"""


def build_remote_docker_ensure_script(
    *,
    docker_command: str,
    image_reference: str,
    receipt_path: str,
) -> str:
    """Build the remote Docker inspect/pull/verify stage and provenance receipt."""
    docker_q = docker_command
    image_q = shlex.quote(image_reference)
    expected = digest_from_reference(image_reference)
    repository_q = shlex.quote(docker_repository(image_reference))
    receipt = _receipt_writer_script(
        receipt_path=receipt_path,
        runtime="docker",
        source=image_reference,
        resolved=image_reference,
        digest_variable="CES_ARTIFACT_SHA256",
        cache_status_variable="CES_ARTIFACT_CACHE_STATUS",
    )
    return f"""CES_DOCKER_IMAGE={image_q}
CES_DOCKER_REPOSITORY={repository_q}
CES_EXPECTED_IMAGE_SHA256={shlex.quote(expected)}
CES_ARTIFACT_CACHE_STATUS="cache-hit"
if ! {docker_q} image inspect "$CES_DOCKER_IMAGE" >/dev/null 2>&1; then
    CES_ARTIFACT_CACHE_STATUS="materialized"
    echo "Docker image is not cached; pulling $CES_DOCKER_IMAGE" | tee -a "$LOG"
    {docker_q} pull "$CES_DOCKER_IMAGE" 2>&1 | tee -a "$LOG"
fi
{docker_q} image inspect "$CES_DOCKER_IMAGE" >/dev/null
CES_RESOLVED_REPO_DIGEST=$({docker_q} image inspect "$CES_DOCKER_IMAGE" --format '{{{{join .RepoDigests "\\n"}}}}' | awk -v prefix="$CES_DOCKER_REPOSITORY@sha256:" 'index($0, prefix) == 1 {{ print; exit }}')
case "$CES_RESOLVED_REPO_DIGEST" in
    *@sha256:*) CES_ARTIFACT_SHA256="${{CES_RESOLVED_REPO_DIGEST##*@sha256:}}" ;;
    *)
        CES_IMAGE_ID=$({docker_q} image inspect "$CES_DOCKER_IMAGE" --format '{{{{.Id}}}}')
        CES_ARTIFACT_SHA256="${{CES_IMAGE_ID#sha256:}}"
        ;;
esac
if [ -n "$CES_EXPECTED_IMAGE_SHA256" ] && [ "$CES_ARTIFACT_SHA256" != "$CES_EXPECTED_IMAGE_SHA256" ]; then
    echo "ERROR: resolved Docker digest does not match requested digest" | tee -a "$LOG"
    exit 1
fi
echo "CES runtime artifact: $CES_ARTIFACT_CACHE_STATUS $CES_DOCKER_IMAGE${{CES_ARTIFACT_SHA256:+ sha256:$CES_ARTIFACT_SHA256}}" | tee -a "$LOG"
{receipt}
"""


def runtime_identity_from_receipt(receipt: Mapping[str, object]) -> dict[str, str]:
    """Validate a runtime receipt before it is merged into provenance."""
    if receipt.get("schema") != "ces-runtime-artifact/v1":
        raise RuntimeArtifactError("unsupported runtime artifact receipt schema")
    runtime = str(receipt.get("runtime") or "").strip()
    if runtime not in {"docker", "apptainer"}:
        raise RuntimeArtifactError("runtime artifact receipt has an invalid runtime")
    digest = normalize_sha256(receipt.get("sha256"), field="runtime artifact sha256")
    if not digest:
        raise RuntimeArtifactError("runtime artifact receipt is missing its SHA-256 digest")
    source = str(receipt.get("source") or "").strip()
    resolved = str(receipt.get("resolved") or "").strip()
    cache_status = str(receipt.get("cache_status") or "").strip()
    if runtime == "docker" and not source:
        raise RuntimeArtifactError("Docker runtime artifact receipt is missing its source")
    if not resolved:
        raise RuntimeArtifactError("runtime artifact receipt is missing its resolved location")
    if cache_status not in {"cache-hit", "materialized"}:
        raise RuntimeArtifactError("runtime artifact receipt has an invalid cache status")
    return {
        "runtime": runtime,
        "source": source,
        "resolved": resolved,
        "sha256": digest,
        "cache_status": cache_status,
    }


def artifact_descriptor_json(artifact: ApptainerArtifact) -> str:
    """Stable JSON form used by tests, diagnostics, and readiness records."""
    return json.dumps(
        {
            "source": artifact.source,
            "sif_path": artifact.sif_path,
            "expected_sif_sha256": artifact.expected_sif_sha256,
            "artifact_key": artifact.artifact_key,
            "artifact_cache_dir": artifact.artifact_cache_dir,
            "pre_staged": artifact.pre_staged,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
