"""
Docker runner for CES simulations.

This module is used by worker processes, not by the FastAPI app directly.
It encapsulates Docker SDK calls and enforces resource limits.
"""

from __future__ import annotations

import os
import json
import re
import shutil
import socket
from typing import Any, Dict, Optional, Tuple

import docker
from docker.types import Mount
from docker.models.containers import Container

from services.config_loader import (
    get_container_bind_roots,
    get_container_data_root,
    get_default_docker_image,
    get_local_output_revision_root,
    get_local_settings_dir,
)
from services.pricing_model import DDPG, STACKELBERG, LYAPUNOV, canonicalize_pricing_model, is_learning_pricing_model
from services.runtime_artifacts import (
    digest_from_reference,
    docker_repository,
    resolve_docker_reference,
)


# Centralized resource limits
MIN_MEMORY_MB = 8192   # 8 GB minimum for all simulations
MAX_MEMORY_MB = 65536  # 64 GB maximum
MIN_CPU = 1.0
MAX_CPU = 32.0


_docker_client: Optional[docker.DockerClient] = None


def _get_client() -> docker.DockerClient:
    global _docker_client
    if _docker_client is None:
        base_url = os.getenv("DOCKER_HOST", None)  # default local unix socket
        _docker_client = docker.from_env() if base_url is None else docker.DockerClient(base_url=base_url)
    return _docker_client


def _image_repo_digest(image_obj: Any, requested_reference: str) -> str:
    """Return the best matching repository digest from a Docker SDK image."""
    repo_digests = list((getattr(image_obj, "attrs", {}) or {}).get("RepoDigests") or [])
    requested_repository = docker_repository(requested_reference)
    for repo_digest in repo_digests:
        if str(repo_digest).split("@", 1)[0] == requested_repository:
            return str(repo_digest)
    return ""


def ensure_docker_image(config: Dict[str, Any], *, client: Any = None) -> tuple[str, str, str]:
    """Resolve, materialize, and verify the local Docker runtime image.

    Returns ``(reference, digest, cache_status)`` and updates ``config`` so the
    exact runtime identity is available to provenance generation.
    """
    docker_client = client or _get_client()
    requested_image = (
        config.get("container_image")
        or config.get("docker_image")
        or os.getenv("CES_DOCKER_IMAGE")
        or os.getenv("EISIM_DOCKER_IMAGE")
        or get_default_docker_image()
    )
    reference, expected_digest = resolve_docker_reference(
        str(requested_image), config.get("container_digest")
    )
    cache_status = "cache-hit"
    try:
        image_obj = docker_client.images.get(reference)
    except docker.errors.ImageNotFound:
        if reference in {"ces-sim", "ces-sim:latest"}:
            raise RuntimeError(
                f"Local simulator image {reference} is missing. Run `make build-sim` "
                "from the CES repository root, then retry the experiment. "
                "Alternatively, configure an available registry runtime image."
            ) from None
        cache_status = "materialized"
        print(f"[RuntimeArtifact] Docker image is not cached; pulling {reference}", flush=True)
        image_obj = docker_client.images.pull(reference)

    repo_digest = _image_repo_digest(image_obj, reference)
    resolved_digest = digest_from_reference(repo_digest)
    if expected_digest and resolved_digest != expected_digest:
        raise RuntimeError(
            f"Docker image digest mismatch for {reference}: expected sha256:{expected_digest}, "
            f"resolved {repo_digest or 'no repository digest'}"
        )

    config["container_image"] = reference
    config["docker_image"] = reference
    if resolved_digest:
        config["container_digest"] = f"sha256:{resolved_digest}"
    config["runtime_artifact_cache_status"] = cache_status
    print(
        f"[RuntimeArtifact] {cache_status} {reference}"
        + (f" sha256:{resolved_digest}" if resolved_digest else ""),
        flush=True,
    )
    return reference, resolved_digest, cache_status


def _safe_symlink_alias(src_dir: str, alias_dir: str) -> None:
    """
    Create a symlink alias if it does not already exist.
    Uses a relative link target to keep copied model trees portable.
    """
    if os.path.exists(alias_dir) or os.path.islink(alias_dir):
        return
    try:
        rel = os.path.relpath(src_dir, os.path.dirname(alias_dir))
        os.symlink(rel, alias_dir)
    except Exception:
        # Best-effort only: never fail experiment setup due to aliasing.
        pass


def _add_pretrained_server_aliases(model_root: str, experiment_id: str) -> None:
    """
    Add compatibility aliases for pretrained agent folders.

    Older model bundles frequently use `dc1`, `dc2`, ... while current JSON-driven
    runs often expect `server-0`, `server-1`, ... (or `server-default-*` in some
    legacy runs). We add symlink aliases so either naming style can be resolved.
    """
    if not os.path.isdir(model_root):
        return

    scenario_dirs = [
        os.path.join(model_root, d)
        for d in os.listdir(model_root)
        if d.startswith("scenario_") and os.path.isdir(os.path.join(model_root, d))
    ]
    roots_to_process = scenario_dirs[:] if scenario_dirs else [model_root]

    for scenario_dir in roots_to_process:
        subdirs = [
            os.path.join(scenario_dir, d)
            for d in os.listdir(scenario_dir)
            if os.path.isdir(os.path.join(scenario_dir, d))
        ]
        if not subdirs:
            continue

        # Map dcN -> server-(N-1), server-default-(N-1)
        for agent_dir in subdirs:
            name = os.path.basename(agent_dir)
            m = re.match(r"^dc(\d+)$", name)
            if not m:
                continue
            idx = int(m.group(1)) - 1
            if idx < 0:
                continue
            _safe_symlink_alias(agent_dir, os.path.join(scenario_dir, f"server-{idx}"))
            _safe_symlink_alias(agent_dir, os.path.join(scenario_dir, f"server-default-{idx}"))

        # Single-agent fallback (common in centralized scenarios)
        if len(subdirs) == 1:
            only = subdirs[0]
            _safe_symlink_alias(only, os.path.join(scenario_dir, "server-0"))
            _safe_symlink_alias(only, os.path.join(scenario_dir, "server-default-0"))

    print(f"[{experiment_id}] Added pretrained model alias links for server naming compatibility", flush=True)


def _is_learning_pricing_model(pricing_model) -> bool:
    return is_learning_pricing_model(pricing_model)


def get_resource_limits_from_config(config: Dict[str, Any]) -> Tuple[Optional[float], Optional[int]]:
    """
    Extract resource limits from simulation config.

    Supports both explicit resource_spec and auto-estimation based on config parameters.

    Returns:
        Tuple of (cpu_limit, mem_limit_mb)
    """
    cpu_limit = None
    mem_limit_mb = None

    resource_spec = config.get("resource_spec")
    resource_mode = config.get("resource_mode", "auto")

    if resource_spec and resource_mode == "manual":
        # Use explicit resource specification
        cpu_limit = resource_spec.get("cpu_cores")
        mem_limit_mb = resource_spec.get("memory_mb")
        print(f"[ResourceLimits] Using manual spec: {cpu_limit} CPUs, {mem_limit_mb} MB RAM", flush=True)
    else:
        # Auto-estimate based on config parameters
        # Import here to avoid circular imports
        try:
            from services.resource_estimator import get_estimator
            estimator = get_estimator()
            spec = estimator.estimate(config)
            cpu_limit = spec.cpu_cores
            mem_limit_mb = spec.memory_mb
            print(f"[ResourceLimits] Auto-estimated: {cpu_limit} CPUs, {mem_limit_mb} MB RAM (tier: {spec.tier})", flush=True)
        except ImportError as e:
            # Fallback if resource_estimator not available
            print(f"[ResourceLimits] resource_estimator not available: {e}", flush=True)
            pass

    # Default fallback if estimation failed or not manual
    if cpu_limit is None or mem_limit_mb is None:
        pricing_model = canonicalize_pricing_model(config.get("pricing_model"), default=STACKELBERG) or STACKELBERG
        device_count = config.get("device_count", 1000)

        # Base memory: 8GB minimum
        base_memory = MIN_MEMORY_MB

        # Add memory based on pricing model
        if pricing_model == DDPG:
            base_memory = 16384  # DDPG needs more for neural networks (16GB)
        elif pricing_model in (STACKELBERG, LYAPUNOV):
            base_memory = 8192

        # Scale with device count
        memory_per_1k_devices = 500  # 500MB per 1000 devices
        device_memory = (device_count / 1000) * memory_per_1k_devices

        if mem_limit_mb is None:
            mem_limit_mb = int(base_memory + device_memory)
        if cpu_limit is None:
            cpu_limit = 4.0 if pricing_model == DDPG else 2.0

    # Ensure bounds are applied even to estimated/manual values
    if mem_limit_mb is not None:
        mem_limit_mb = max(MIN_MEMORY_MB, min(MAX_MEMORY_MB, mem_limit_mb))
    if cpu_limit is not None:
        cpu_limit = max(MIN_CPU, min(MAX_CPU, cpu_limit))

    return cpu_limit, mem_limit_mb


def create_and_start_container(
    experiment_id: str,
    config: Dict[str, Any],
    cpu_limit: Optional[float] = None,
    mem_limit_mb: Optional[int] = None,
) -> Container:
    """
    Create and start an ephemeral container for a single simulation.

    Resource limits can be:
      1. Explicitly passed as parameters (cpu_limit, mem_limit_mb)
      2. Specified in config["resource_spec"]
      3. Auto-estimated based on simulation parameters

    Args:
        experiment_id: Unique experiment identifier
        config: Simulation configuration dict
        cpu_limit: number of CPUs (e.g. 0.5, 1, 2) - overrides config
        mem_limit_mb: memory limit in MB - overrides config

    Returns:
        Running Docker container
    """
    client = _get_client()

    image, _, _ = ensure_docker_image(config, client=client)

    # Host paths
    # docker_runner.py is in gui/backend/services/, repo root is 3 levels up
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))

    # Use the specifically prepared settings directory for this job
    settings_dir = config.get("_exp_settings_dir")
    if not settings_dir or not os.path.exists(settings_dir):
        # Fallback to default if not provided (should not happen with new worker flow)
        settings_dir = get_local_settings_dir(repo_root=repo_root)

    output_root = get_local_output_revision_root(repo_root=repo_root)
    os.makedirs(output_root, exist_ok=True)

    exp_output_dir = config.get("_output_dir_hint") or os.path.join(output_root, f"exp_{experiment_id}")
    os.makedirs(exp_output_dir, exist_ok=True)

    exp_model_dir = config.get("_model_dir_hint") or os.path.join(output_root, f"models_{experiment_id}")
    os.makedirs(exp_model_dir, exist_ok=True)

    # Check for pretrained model path (DDPG only).
    pricing_model = canonicalize_pricing_model(config.get("pricing_model"), default=STACKELBERG) or STACKELBERG
    pretrained_model_path = config.get("pretrained_model_path")
    if not _is_learning_pricing_model(pricing_model) and pretrained_model_path:
        print(
            f"[{experiment_id}] Ignoring pretrained_model_path for non-learning pricing model {pricing_model}",
            flush=True,
        )
    elif pretrained_model_path and os.path.exists(pretrained_model_path):
        print(f"[{experiment_id}] Copying pretrained models from: {pretrained_model_path}", flush=True)

        # Determine if the provided path is a scenario folder itself or a parent of scenario folders
        dirname = os.path.basename(pretrained_model_path.rstrip('/'))
        if dirname.startswith("scenario_"):
            # It's a single scenario folder, copy it as a subfolder of exp_model_dir
            dst = os.path.join(exp_model_dir, dirname)
            if os.path.exists(dst):
                shutil.rmtree(dst)
            shutil.copytree(pretrained_model_path, dst)
            print(f"[{experiment_id}] Copied single scenario folder: {dirname}", flush=True)
        else:
            # Assume it's a parent folder containing multiple scenario folders
            for item in os.listdir(pretrained_model_path):
                src = os.path.join(pretrained_model_path, item)
                dst = os.path.join(exp_model_dir, item)
                if os.path.isdir(src):
                    if os.path.exists(dst):
                        shutil.rmtree(dst)
                    shutil.copytree(src, dst)
                else:
                    shutil.copy2(src, dst)
            print(f"[{experiment_id}] Pretrained models from parent folder copied successfully", flush=True)

        # Add aliases like dc1 -> server-0 to support current JSON topology naming.
        _add_pretrained_server_aliases(exp_model_dir, experiment_id)

    # Mount the configured container root plus legacy aliases so local Docker
    # stays in sync with remote launcher path resolution.
    mounts = []
    for root in get_container_bind_roots():
        mounts.extend(
            [
                Mount(target=f"{root}/ces_settings", source=settings_dir, type="bind", read_only=True),
                Mount(target=f"{root}/ces_output", source=exp_output_dir, type="bind", read_only=False),
                Mount(target=f"{root}/ces_models", source=exp_model_dir, type="bind", read_only=False),
            ]
        )

    # Get resource limits: explicit params > config > auto-estimate
    if cpu_limit is None or mem_limit_mb is None:
        auto_cpu, auto_mem = get_resource_limits_from_config(config)
        if cpu_limit is None:
            cpu_limit = auto_cpu
        if mem_limit_mb is None:
            mem_limit_mb = auto_mem

    # Ensure minimum and maximum bounds are consistently applied
    if mem_limit_mb is not None:
        mem_limit_mb = max(MIN_MEMORY_MB, min(MAX_MEMORY_MB, mem_limit_mb))
    else:
        mem_limit_mb = MIN_MEMORY_MB

    if cpu_limit is not None:
        cpu_limit = max(MIN_CPU, min(MAX_CPU, cpu_limit))

    mem_limit = f"{mem_limit_mb}m"
    oom_kill_disable = False  # we *want* OOM kill to be visible

    # Configure JVM heap size based on container limit.
    # We use a more conservative 66% for heap to leave ~34% for off-heap (ND4J/GCP/Direct)
    # and OS overhead. This specifically addresses OOM kills (-9) in pricing models.
    heap_size = int(mem_limit_mb * 0.66)
    
    # Add ND4J/JavaCPP memory constraints to prevent off-heap runaway allocations
    # Max physical bytes set to 90% of container limit
    # Max bytes (off-heap) set to 30% of container limit
    max_physical = int(mem_limit_mb * 0.90)
    max_off_heap = int(mem_limit_mb * 0.30)
    
    extra_jvm_opts = (
        f"-Dorg.bytedeco.javacpp.maxbytes={max_off_heap}m "
        f"-Dorg.bytedeco.javacpp.maxphysicalbytes={max_physical}m"
    )
    
    java_opts = os.environ.get("JAVA_OPTS", f"-Xmx{heap_size}m {extra_jvm_opts}")

    # Build command / args contract
    # We delegate interpretation of config to container entrypoint.
    # Use existing CES_CONFIG_JSON if provided, otherwise generate from config.
    ces_config_json = (
        config.get("CES_CONFIG_JSON")
        or config.get("EISIM_CONFIG_JSON")
    )
    if not ces_config_json:
        # Add resource info to config for logging/debugging
        config_with_resources = {
            **config,
            "_resource_limits": {
                "memory_mb": mem_limit_mb,
                "cpu_cores": cpu_limit,
                "jvm_heap_mb": heap_size,
            }
        }
        ces_config_json = json.dumps(config_with_resources)

    environment = {
        "CES_EXPERIMENT_ID": experiment_id,
        "EISIM_EXPERIMENT_ID": experiment_id,
        "CES_CONFIG_JSON": ces_config_json,
        "EISIM_CONFIG_JSON": ces_config_json,
        "CES_CONTAINER_DATA_ROOT": get_container_data_root(),
        "EISIM_CONTAINER_DATA_ROOT": get_container_data_root(),
        "JAVA_OPTS": java_opts,
    }


    # Log resource allocation
    print(f"[{experiment_id}] Resource allocation: {mem_limit_mb}MB RAM, {cpu_limit} CPU cores, JVM heap {heap_size}MB", flush=True)

    kwargs: Dict[str, Any] = {
        "image": image,
        "detach": True,
        "mounts": mounts,
        "environment": environment,
        "labels": {
            "ces.managed": "true",
            "ces.experiment_id": experiment_id,
            "ces.backend_instance_id": os.getenv("CES_BACKEND_INSTANCE_ID", ""),
            "ces.hostname": socket.gethostname(),
            "ces.memory_mb": str(mem_limit_mb),
            "ces.cpu_cores": str(cpu_limit) if cpu_limit else "",
        },
        "oom_kill_disable": oom_kill_disable,
        "mem_limit": mem_limit,
        "tty": True,
    }

    if cpu_limit is not None:
        kwargs["nano_cpus"] = int(cpu_limit * 1e9)

    container = client.containers.run(**kwargs)
    return container


def stop_and_remove_container(container_id: str) -> None:
    """Stop (if running) and remove a container."""
    client = _get_client()
    try:
        container = client.containers.get(container_id)
    except docker.errors.NotFound:
        return

    try:
        if container.status == "running":
            container.stop(timeout=10)
    finally:
        try:
            container.remove(force=True)
        except docker.errors.APIError:
            # Best-effort cleanup; log upstream
            pass
