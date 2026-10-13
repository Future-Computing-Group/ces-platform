import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

FALLBACK_DOCKER_IMAGE = "ces-sim:latest"
FALLBACK_APPTAINER_SIF = "ces-runtime.sif"
DEFAULT_RUNTIME_PATHS = {
    "container_data_root": "/tmp/ces",
    "local_settings_dir": "ces_settings",
    "local_output_revision_root": "ces_output/revision",
    "remote_job_root": "/tmp/ces_jobs",
    "remote_model_library_root": "/tmp/ces_models/trained",
}
LEGACY_CONTAINER_BIND_ROOTS = ("/tmp/eisim", "/opt/eisim")

_config_cache: Dict[str, Any] = {}


def get_repo_root() -> str:
    """Return the repository root containing config.json."""
    current_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(current_dir, "..", "..", ".."))


def _resolve_config_path() -> str:
    repo_config_path = os.path.join(get_repo_root(), "config.json")
    if os.path.exists(repo_config_path):
        return repo_config_path
    return os.path.join(os.getcwd(), "config.json")


def load_config() -> Dict[str, Any]:
    """
    Load config.json from the repository root.
    Uses a simple memory cache to avoid repeatedly loading/parsing the file.
    """
    global _config_cache
    if _config_cache:
        return _config_cache

    config_path = _resolve_config_path()

    if os.path.exists(config_path):
        try:
            with open(config_path, "r") as f:
                _config_cache = json.load(f)
                return _config_cache
        except Exception as e:
            # Fallback will handle failure
            print(f"[ConfigLoader] Error loading config.json from {config_path}: {e}")
            pass

    return {}

def get_default_docker_image() -> str:
    """Get the default docker image tag, fallback if not configured."""
    return load_config().get("default_docker_image") or FALLBACK_DOCKER_IMAGE


def get_default_apptainer_sif() -> str:
    """Get the default Apptainer SIF filename, fallback if not configured."""
    return load_config().get("default_apptainer_sif") or FALLBACK_APPTAINER_SIF


def get_runtime_artifact_defaults() -> Dict[str, str]:
    """Return centrally managed runtime defaults used by automatic targets.

    Operators can configure one release for every GUI/API user without placing
    registry references, SIF paths, or digests in individual target profiles.
    Environment variables take precedence over ``config.json``.
    """
    configured = load_config().get("runtime_artifacts") or {}
    return {
        "remote_docker_image": (
            os.getenv("CES_REMOTE_DOCKER_IMAGE")
            or configured.get("remote_docker_image")
            or get_default_docker_image()
        ),
        "remote_docker_digest": (
            os.getenv("CES_REMOTE_DOCKER_DIGEST")
            or configured.get("remote_docker_digest")
            or ""
        ),
        "apptainer_source": (
            os.getenv("CES_APPTAINER_SOURCE")
            or configured.get("apptainer_source")
            or ""
        ),
        "apptainer_sif_path": (
            os.getenv("CES_APPTAINER_SIF_PATH")
            or configured.get("apptainer_sif_path")
            or ""
        ),
        "apptainer_sif_filename": get_default_apptainer_sif(),
        "apptainer_sif_sha256": (
            os.getenv("CES_APPTAINER_SIF_SHA256")
            or configured.get("apptainer_sif_sha256")
            or ""
        ),
        "runtime_artifact_cache_dir": (
            os.getenv("CES_RUNTIME_ARTIFACT_CACHE_DIR")
            or configured.get("runtime_artifact_cache_dir")
            or ""
        ),
    }


def _normalize_local_path(path_value: str, repo_root: Optional[str] = None) -> str:
    root = os.path.abspath(repo_root or get_repo_root())
    raw = str(path_value or "").strip()
    if not raw:
        return root
    candidate = Path(raw).expanduser()
    if candidate.is_absolute():
        return os.path.abspath(str(candidate))
    return os.path.abspath(os.path.join(root, raw))


def _normalize_runtime_root(path_value: str, fallback: str) -> str:
    normalized = str(path_value or fallback).strip() or fallback
    if normalized == "/":
        return normalized
    return normalized.rstrip("/")


def get_runtime_paths(repo_root: Optional[str] = None) -> Dict[str, str]:
    """
    Return normalized runtime paths merged with defaults.

    Local paths are returned as absolute paths under the repo when configured
    relatively. Remote/container roots are returned as normalized POSIX-like
    strings without a trailing slash.
    """
    raw = load_config().get("runtime_paths") or {}
    merged = {**DEFAULT_RUNTIME_PATHS, **raw}
    env_overrides = {
        "container_data_root": os.getenv("CES_CONTAINER_DATA_ROOT") or os.getenv("EISIM_CONTAINER_DATA_ROOT"),
        "local_settings_dir": os.getenv("CES_LOCAL_SETTINGS_DIR") or os.getenv("EISIM_LOCAL_SETTINGS_DIR"),
        "local_output_revision_root": (
            os.getenv("CES_LOCAL_OUTPUT_REVISION_ROOT")
            or os.getenv("EISIM_LOCAL_OUTPUT_REVISION_ROOT")
        ),
        "remote_job_root": os.getenv("CES_REMOTE_JOB_ROOT") or os.getenv("EISIM_REMOTE_JOB_ROOT"),
        "remote_model_library_root": (
            os.getenv("CES_REMOTE_MODEL_LIBRARY_ROOT")
            or os.getenv("EISIM_REMOTE_MODEL_LIBRARY_ROOT")
        ),
    }
    for key, value in env_overrides.items():
        if value:
            merged[key] = value
    return {
        "container_data_root": _normalize_runtime_root(
            merged.get("container_data_root"),
            DEFAULT_RUNTIME_PATHS["container_data_root"],
        ),
        "local_settings_dir": _normalize_local_path(
            merged.get("local_settings_dir", DEFAULT_RUNTIME_PATHS["local_settings_dir"]),
            repo_root=repo_root,
        ),
        "local_output_revision_root": _normalize_local_path(
            merged.get(
                "local_output_revision_root",
                DEFAULT_RUNTIME_PATHS["local_output_revision_root"],
            ),
            repo_root=repo_root,
        ),
        "remote_job_root": _normalize_runtime_root(
            merged.get("remote_job_root"),
            DEFAULT_RUNTIME_PATHS["remote_job_root"],
        ),
        "remote_model_library_root": _normalize_runtime_root(
            merged.get("remote_model_library_root"),
            DEFAULT_RUNTIME_PATHS["remote_model_library_root"],
        ),
    }


def get_container_data_root() -> str:
    return get_runtime_paths()["container_data_root"]


def get_container_bind_roots() -> list[str]:
    roots = [get_container_data_root(), *LEGACY_CONTAINER_BIND_ROOTS]
    uniq = []
    seen = set()
    for root in roots:
        normalized = _normalize_runtime_root(root, DEFAULT_RUNTIME_PATHS["container_data_root"])
        if normalized not in seen:
            uniq.append(normalized)
            seen.add(normalized)
    return uniq


def get_local_settings_dir(repo_root: Optional[str] = None) -> str:
    root = os.path.abspath(repo_root or get_repo_root())
    configured = get_runtime_paths(repo_root=root)["local_settings_dir"]
    if os.path.exists(configured):
        return configured
    for legacy_rel in ("EISim_settings", os.path.join("EISim", "EISim_settings")):
        legacy = os.path.abspath(os.path.join(root, legacy_rel))
        if os.path.exists(legacy):
            return legacy
    return configured


def get_local_output_revision_root(repo_root: Optional[str] = None) -> str:
    return get_runtime_paths(repo_root=repo_root)["local_output_revision_root"]


def get_remote_job_root() -> str:
    return get_runtime_paths()["remote_job_root"]


def get_remote_model_library_root() -> str:
    return get_runtime_paths()["remote_model_library_root"]
