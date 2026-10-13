"""Runtime identity and status helpers for the CES backend."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import socket
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import Request

from services.config_loader import get_default_docker_image
from services.subprocess_utils import communicate_with_timeout


STARTED_AT = datetime.now(timezone.utc).replace(microsecond=0)
INSTANCE_ID = os.getenv("CES_BACKEND_INSTANCE_ID") or (
    f"ces-{STARTED_AT.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(4)}"
)
os.environ.setdefault("CES_BACKEND_INSTANCE_ID", INSTANCE_ID)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def runtime_dir() -> Path:
    path = repo_root() / ".ces" / "runtime"
    path.mkdir(parents=True, exist_ok=True)
    return path


def backend_instance_file() -> Path:
    return runtime_dir() / "backend_instance.json"


def remote_targets_file() -> Path:
    return runtime_dir() / "remote_targets_ready.json"


def read_remote_targets_ready() -> list[Dict[str, Any]]:
    path = remote_targets_file()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def write_backend_instance_file() -> None:
    data = {
        "name": "CES Backend",
        "instance_id": INSTANCE_ID,
        "hostname": socket.gethostname(),
        "pid": os.getpid(),
        "started_at": STARTED_AT.isoformat().replace("+00:00", "Z"),
        "repo_root": str(repo_root()),
    }
    path = backend_instance_file()
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass


async def _run_command(args: list[str], timeout: float = 4.0) -> tuple[int, str, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await communicate_with_timeout(proc, timeout=timeout)
        return (
            int(proc.returncode or 0),
            stdout.decode("utf-8", errors="replace"),
            stderr.decode("utf-8", errors="replace"),
        )
    except FileNotFoundError as exc:
        return 127, "", str(exc)
    except asyncio.TimeoutError:
        return 124, "", "command timed out"
    except Exception as exc:
        return 1, "", str(exc)


async def _git_revision() -> tuple[Optional[str], Optional[bool]]:
    root = str(repo_root())
    rc, out, _ = await _run_command(["git", "-C", root, "rev-parse", "--short", "HEAD"], timeout=3.0)
    revision = out.strip() if rc == 0 else None
    rc_status, status_out, _ = await _run_command(["git", "-C", root, "status", "--short"], timeout=4.0)
    dirty = bool(status_out.strip()) if rc_status == 0 else None
    if revision is None:
        revision_file = repo_root() / ".ces-build-revision"
        if revision_file.is_file():
            candidate = revision_file.read_text(encoding="utf-8").strip()
            revision = candidate or None
            dirty = False if revision else None
    return revision, dirty


async def _docker_status() -> Dict[str, Any]:
    image = os.getenv("CES_DOCKER_IMAGE") or os.getenv("EISIM_DOCKER_IMAGE") or get_default_docker_image()
    info: Dict[str, Any] = {
        "status": "unknown",
        "default_image": image,
        "image_present": False,
        "image_id": None,
        "image_created": None,
    }

    rc, out, err = await _run_command(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=4.0)
    if rc != 0:
        info["status"] = "unavailable"
        info["message"] = (err or out).strip() or "docker is not available"
        return info

    info["status"] = "healthy"
    info["server_version"] = out.strip()

    rc, out, _ = await _run_command(
        ["docker", "image", "inspect", image, "--format", "{{.Id}}|{{.Created}}"],
        timeout=4.0,
    )
    if rc == 0 and "|" in out:
        image_id, created = out.strip().split("|", 1)
        info["image_present"] = True
        info["image_id"] = image_id
        info["image_created"] = created
    return info


def _service_account_token_path() -> Path:
    return Path("/var/run/secrets/kubernetes.io/serviceaccount/token")


async def _execution_runtime_status() -> Dict[str, Any]:
    """Describe the configured local execution engine without probing an irrelevant one."""
    mode = os.getenv("CES_LOCAL_RUNTIME", "docker").strip().lower()
    if mode in {"openshift", "kubernetes", "k8s"}:
        service_account = _service_account_token_path()
        configured = bool(os.getenv("KUBERNETES_SERVICE_HOST")) and service_account.is_file()
        image = os.getenv("CES_OPENSHIFT_SIM_IMAGE", "").strip() or None
        return {
            "mode": "openshift",
            "engine": "OpenShift",
            "engine_status": "healthy" if configured and image else "misconfigured",
            "default_image": image,
            "image_present": None,
            "image_id": None,
            "image_created": None,
            # Kept for API compatibility with older frontends.
            "docker": "not_applicable",
        }

    docker_info = await _docker_status()
    return {
        "mode": "docker",
        "engine": "Docker",
        "engine_status": docker_info.get("status"),
        **docker_info,
    }


async def _redis_queue_status() -> Dict[str, Any]:
    try:
        from services import task_queue

        queue = task_queue.get_queue()
        redis = queue.connection
        redis.ping()
        return {
            "redis": "healthy",
            "queue": queue.name,
            "queued_jobs": len(queue),
            "workers": task_queue.count_active_workers(),
            "worker_ids": task_queue.get_active_worker_ids(limit=20),
        }
    except Exception as exc:
        return {
            "redis": "unavailable",
            "queue": os.getenv("CES_QUEUE_NAME") or os.getenv("EISIM_QUEUE_NAME") or "ces_simulations",
            "queued_jobs": None,
            "workers": 0,
            "worker_ids": [],
            "message": str(exc),
        }


async def get_runtime_status(request: Request) -> Dict[str, Any]:
    revision, dirty = await _git_revision()
    execution_info, queue_info = await asyncio.gather(
        _execution_runtime_status(),
        _redis_queue_status(),
    )

    root = repo_root()
    return {
        "status": "success",
        "backend": {
            "name": "CES Backend",
            "instance_id": INSTANCE_ID,
            "base_url": str(request.base_url).rstrip("/"),
            "hostname": socket.gethostname(),
            "pid": os.getpid(),
            "started_at": STARTED_AT.isoformat().replace("+00:00", "Z"),
            "git_revision": revision,
            "dirty_worktree": dirty,
        },
        "runtime": {
            **queue_info,
            **execution_info,
            "docker_message": execution_info.get("message"),
            "docker_server_version": execution_info.get("server_version"),
        },
        "paths": {
            "repo_root": str(root),
            "output_root": str(root / "ces_output" / "revision"),
            "backend_data": str(root / "gui" / "backend" / "data"),
            "runtime_dir": str(runtime_dir()),
        },
        "remote_targets": read_remote_targets_ready(),
    }
