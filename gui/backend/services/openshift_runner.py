from __future__ import annotations

import json
import os
import re
import shutil
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from services.config_loader import get_container_data_root
from services.docker_runner import (
    _add_pretrained_server_aliases,
    get_resource_limits_from_config,
)
from services.pricing_model import (
    STACKELBERG,
    canonicalize_pricing_model,
    is_learning_pricing_model,
)
from services.runtime_artifacts import RuntimeArtifactError, resolve_docker_reference


class OpenShiftRunnerError(RuntimeError):
    def __init__(self, message: str, *, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def enabled() -> bool:
    return os.getenv("CES_LOCAL_RUNTIME", "").strip().lower() in {
        "openshift",
        "kubernetes",
        "k8s",
    }


def _service_account_root() -> Path:
    return Path("/var/run/secrets/kubernetes.io/serviceaccount")


def _namespace() -> str:
    explicit = os.getenv("CES_OPENSHIFT_NAMESPACE") or os.getenv("KUBERNETES_NAMESPACE")
    if explicit:
        return explicit.strip()
    namespace_file = _service_account_root() / "namespace"
    if namespace_file.exists():
        return namespace_file.read_text(encoding="utf-8").strip()
    raise OpenShiftRunnerError("Cannot determine Kubernetes namespace")


def _api_server() -> str:
    host = os.getenv("KUBERNETES_SERVICE_HOST")
    port = os.getenv("KUBERNETES_SERVICE_PORT", "443")
    if not host:
        raise OpenShiftRunnerError("KUBERNETES_SERVICE_HOST is not set")
    return f"https://{host}:{port}"


def _bearer_token() -> str:
    token_file = _service_account_root() / "token"
    if not token_file.exists():
        raise OpenShiftRunnerError("Kubernetes service-account token is not mounted")
    return token_file.read_text(encoding="utf-8").strip()


def _ssl_context() -> ssl.SSLContext:
    ca_file = _service_account_root() / "ca.crt"
    if ca_file.exists():
        return ssl.create_default_context(cafile=str(ca_file))
    return ssl.create_default_context()


def _request(
    method: str, path: str, body: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"{_api_server()}{path}",
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {_bearer_token()}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, context=_ssl_context(), timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise OpenShiftRunnerError(
            f"Kubernetes API {method} {path} failed: {exc.code} {detail}",
            status_code=exc.code,
        ) from exc


def _log_request(path: str) -> str:
    req = urllib.request.Request(
        f"{_api_server()}{path}",
        method="GET",
        headers={"Authorization": f"Bearer {_bearer_token()}", "Accept": "*/*"},
    )
    try:
        with urllib.request.urlopen(req, context=_ssl_context(), timeout=30) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            return ""
        detail = exc.read().decode("utf-8", errors="replace")
        raise OpenShiftRunnerError(
            f"Kubernetes log request failed: {exc.code} {detail}"
        ) from exc


def _safe_name(value: str) -> str:
    out = []
    for ch in value.lower():
        if ch.isalnum() or ch == "-":
            out.append(ch)
        else:
            out.append("-")
    name = "".join(out).strip("-")
    while "--" in name:
        name = name.replace("--", "-")
    return (name or "ces-job")[:63].rstrip("-")


def _pvc_relative_path(path: str) -> str:
    pvc_mount = os.getenv(
        "CES_OPENSHIFT_PVC_MOUNT", "/opt/eisim/gui/backend/data"
    ).rstrip("/")
    abs_path = os.path.abspath(path)
    abs_mount = os.path.abspath(pvc_mount)
    if abs_path == abs_mount:
        return "."
    if not abs_path.startswith(abs_mount + os.sep):
        raise OpenShiftRunnerError(
            f"Path is not inside PVC mount {abs_mount}: {abs_path}"
        )
    return abs_path[len(abs_mount) + 1 :]


def _float_env(name: str) -> Optional[float]:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError as exc:
        raise OpenShiftRunnerError(f"{name} must be a number, got {value!r}") from exc


def _int_env(name: str) -> Optional[int]:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise OpenShiftRunnerError(f"{name} must be an integer, got {value!r}") from exc


def _job_resources(config: Dict[str, Any]) -> Tuple[str, str]:
    cpu_limit, mem_limit_mb = get_resource_limits_from_config(config)
    cpu = float(cpu_limit or 1.0)
    memory_mb = int(mem_limit_mb or 8192)

    min_cpu = _float_env("CES_OPENSHIFT_JOB_MIN_CPU")
    max_cpu = _float_env("CES_OPENSHIFT_JOB_MAX_CPU")
    min_mem = _int_env("CES_OPENSHIFT_JOB_MIN_MEMORY_MB")
    max_mem = _int_env("CES_OPENSHIFT_JOB_MAX_MEMORY_MB")

    if min_cpu is not None:
        cpu = max(cpu, min_cpu)
    if max_cpu is not None:
        cpu = min(cpu, max_cpu)
    if min_mem is not None:
        memory_mb = max(memory_mb, min_mem)
    if max_mem is not None:
        memory_mb = min(memory_mb, max_mem)

    if cpu <= 0:
        raise OpenShiftRunnerError("OpenShift simulation CPU limit must be positive")
    if memory_mb < 512:
        raise OpenShiftRunnerError(
            "OpenShift simulation memory limit must be at least 512 MiB"
        )
    return f"{cpu:g}", f"{memory_mb}Mi"


def _job_image(config: Dict[str, Any]) -> str:
    """Resolve the exact image used by one OpenShift simulation Job.

    A reviewed publication request must control the Job image itself.  Falling
    back to the Deployment-wide mutable tag would make the recorded digest
    describe different bytes from those executed by Kubernetes.
    """
    explicit = str(
        config.get("container_image") or config.get("docker_image") or ""
    ).strip()
    publication = bool(config.get("publication_evidence_required", False))
    if (
        explicit in {"ces-sim", "ces-sim:latest"}
        and config.get("runtime_artifact_mode", "auto") == "auto"
        and not config.get("container_digest")
        and not publication
    ):
        # Older GUI defaults name the laptop image even for cluster-local runs.
        explicit = ""
    image = explicit or os.getenv("CES_OPENSHIFT_SIM_IMAGE", "").strip()
    if not image:
        namespace = _namespace()
        image = (
            "image-registry.openshift-image-registry.svc:5000/"
            f"{namespace}/eisim-simulation:latest"
        )

    if explicit or publication:
        try:
            resolved, digest = resolve_docker_reference(
                image, config.get("container_digest", "")
            )
        except RuntimeArtifactError as exc:
            raise OpenShiftRunnerError(str(exc)) from exc
        if publication and not digest:
            raise OpenShiftRunnerError(
                "publication OpenShift runs require a digest-pinned "
                "container_image or container_digest"
            )
        image = resolved
    return image


def _image_pull_secrets() -> list[Dict[str, str]]:
    """Return configured Kubernetes Secret names, never secret material."""
    raw = os.getenv("CES_OPENSHIFT_SIM_IMAGE_PULL_SECRETS", "")
    names = [value.strip() for value in raw.split(",") if value.strip()]
    for name in names:
        if not re.fullmatch(r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?", name):
            raise OpenShiftRunnerError(
                "CES_OPENSHIFT_SIM_IMAGE_PULL_SECRETS contains an invalid "
                f"Kubernetes Secret name: {name!r}"
            )
    if len(names) != len(set(names)):
        raise OpenShiftRunnerError(
            "CES_OPENSHIFT_SIM_IMAGE_PULL_SECRETS contains duplicate names"
        )
    return [{"name": name} for name in names]


def _cpu_millis(quantity: str) -> int:
    """Parse the Kubernetes CPU quantity forms used by resource quotas."""
    value = str(quantity).strip()
    try:
        if value.endswith("m"):
            return int(Decimal(value[:-1]))
        return int(Decimal(value) * 1000)
    except (InvalidOperation, ValueError) as exc:
        raise OpenShiftRunnerError(
            f"Unsupported Kubernetes CPU quantity: {quantity!r}"
        ) from exc


def _memory_bytes(quantity: str) -> int:
    """Parse binary and decimal Kubernetes memory quantities."""
    value = str(quantity).strip()
    suffixes = {
        "Ki": 1024,
        "Mi": 1024**2,
        "Gi": 1024**3,
        "Ti": 1024**4,
        "K": 1000,
        "M": 1000**2,
        "G": 1000**3,
        "T": 1000**4,
    }
    multiplier = 1
    number = value
    for suffix, factor in suffixes.items():
        if value.endswith(suffix):
            multiplier = factor
            number = value[: -len(suffix)]
            break
    try:
        return int(Decimal(number) * multiplier)
    except (InvalidOperation, ValueError) as exc:
        raise OpenShiftRunnerError(
            f"Unsupported Kubernetes memory quantity: {quantity!r}"
        ) from exc


def _quota_statuses(namespace: str) -> list[tuple[str, Dict[str, Any]]]:
    """Return every namespace and applied-cluster quota that constrains a Job."""
    sources = [
        ("ResourceQuota", f"/api/v1/namespaces/{namespace}/resourcequotas", False),
        (
            "AppliedClusterResourceQuota",
            f"/apis/quota.openshift.io/v1/namespaces/{namespace}/appliedclusterresourcequotas",
            True,
        ),
    ]
    statuses: list[tuple[str, Dict[str, Any]]] = []
    for kind, api_path, uses_total in sources:
        try:
            response = _request("GET", api_path)
        except OpenShiftRunnerError as exc:
            if exc.status_code == 404 and kind == "AppliedClusterResourceQuota":
                continue
            raise
        for item in response.get("items", []):
            status = (
                item.get("status", {}).get("total", {})
                if uses_total
                else item.get("status", {})
            )
            name = item.get("metadata", {}).get("name", "unnamed")
            statuses.append((f"{kind}/{name}", status))
    return statuses


def _validate_job_quota(
    namespace: str,
    manifest: Dict[str, Any],
    log: Optional[Callable[[str], None]] = None,
) -> None:
    """Reject a Job before creation when its declared limits cannot fit."""
    resources = manifest["spec"]["template"]["spec"]["containers"][0]["resources"][
        "limits"
    ]
    requested_cpu = _cpu_millis(resources["cpu"])
    requested_memory = _memory_bytes(resources["memory"])
    cpu_reserve = int((_float_env("CES_OPENSHIFT_QUOTA_CPU_RESERVE") or 0.0) * 1000)
    memory_reserve = int(
        (_int_env("CES_OPENSHIFT_QUOTA_MEMORY_RESERVE_MB") or 0) * 1024**2
    )

    violations: list[str] = []
    statuses = _quota_statuses(namespace)
    if log:
        log(
            "OpenShift quota admission snapshot: "
            + json.dumps(
                {
                    "namespace": namespace,
                    "job_limits": resources,
                    "cpu_reserve_millis": cpu_reserve,
                    "memory_reserve_bytes": memory_reserve,
                    "quotas": [{"name": name, **status} for name, status in statuses],
                },
                sort_keys=True,
            )
        )
    for quota_name, status in statuses:
        hard = status.get("hard", {})
        used = status.get("used", {})
        if "limits.cpu" in hard:
            available_cpu = max(
                0,
                _cpu_millis(hard["limits.cpu"])
                - _cpu_millis(used.get("limits.cpu", "0")),
            )
            if requested_cpu + cpu_reserve > available_cpu:
                violations.append(
                    f"{quota_name} has {available_cpu}m CPU available; "
                    f"the Job requires {requested_cpu}m"
                )
        if "limits.memory" in hard:
            available_memory = max(
                0,
                _memory_bytes(hard["limits.memory"])
                - _memory_bytes(used.get("limits.memory", "0")),
            )
            if requested_memory + memory_reserve > available_memory:
                available_mib = available_memory // 1024**2
                requested_mib = requested_memory // 1024**2
                violations.append(
                    f"{quota_name} has {available_mib} MiB memory available; "
                    f"the Job requires {requested_mib} MiB"
                )
    if violations:
        raise OpenShiftRunnerError(
            "OpenShift quota admission failed before Job creation: "
            + "; ".join(violations)
            + ". Wait for another workload to finish or select a runtime with sufficient resources."
        )


def _job_warning(namespace: str, job_name: str) -> str:
    selector = urllib.parse.quote(
        f"involvedObject.kind=Job,involvedObject.name={job_name}"
    )
    try:
        response = _request(
            "GET", f"/api/v1/namespaces/{namespace}/events?fieldSelector={selector}"
        )
    except OpenShiftRunnerError:
        return ""
    warnings = [
        item
        for item in response.get("items", [])
        if item.get("type") == "Warning" and item.get("message")
    ]
    if not warnings:
        return ""
    warnings.sort(
        key=lambda item: item.get("lastTimestamp") or item.get("eventTime") or ""
    )
    item = warnings[-1]
    return f"{item.get('reason', 'Warning')}: {item['message']}"


def _wait_for_job_pod(namespace: str, job_name: str) -> str:
    timeout_seconds = _int_env("CES_OPENSHIFT_POD_START_TIMEOUT_SECONDS") or 90
    if timeout_seconds <= 0:
        raise OpenShiftRunnerError(
            "CES_OPENSHIFT_POD_START_TIMEOUT_SECONDS must be positive"
        )
    selector = urllib.parse.quote(f"job-name={job_name}")
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        pods = _request(
            "GET", f"/api/v1/namespaces/{namespace}/pods?labelSelector={selector}"
        )
        items = pods.get("items", [])
        if items:
            return str(items[0]["metadata"]["name"])
        time.sleep(1)
    warning = _job_warning(namespace, job_name)
    detail = f" Last OpenShift warning: {warning}" if warning else ""
    raise OpenShiftRunnerError(
        f"OpenShift did not create a simulation pod for Job {job_name} within "
        f"{timeout_seconds} seconds.{detail}"
    )


def _copy_pretrained_models(
    config: Dict[str, Any], model_dir: str, experiment_id: str
) -> None:
    pricing_model = (
        canonicalize_pricing_model(config.get("pricing_model"), default=STACKELBERG)
        or STACKELBERG
    )
    pretrained_model_path = config.get("pretrained_model_path")
    if not is_learning_pricing_model(pricing_model) or not pretrained_model_path:
        return
    if not os.path.isdir(pretrained_model_path):
        raise OpenShiftRunnerError(
            f"pretrained_model_path not found: {pretrained_model_path}"
        )

    os.makedirs(model_dir, exist_ok=True)
    for item in os.listdir(pretrained_model_path):
        src = os.path.join(pretrained_model_path, item)
        dst = os.path.join(model_dir, item)
        if os.path.isdir(src):
            if os.path.exists(dst):
                shutil.rmtree(dst)
            shutil.copytree(src, dst, symlinks=True)
        else:
            shutil.copy2(src, dst)
    _add_pretrained_server_aliases(model_dir, experiment_id)


def prepare_job_inputs(
    *,
    experiment_id: str,
    config: Dict[str, Any],
    output_dir: str,
    model_dir: str,
) -> Tuple[str, str]:
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(model_dir, exist_ok=True)
    _copy_pretrained_models(config, model_dir, experiment_id)
    return (
        _pvc_relative_path(output_dir),
        _pvc_relative_path(model_dir),
    )


def build_job_manifest(
    *,
    experiment_id: str,
    config: Dict[str, Any],
    output_sub_path: str,
    model_sub_path: str,
) -> Dict[str, Any]:
    image = _job_image(config)
    pvc_name = os.getenv("CES_OPENSHIFT_PVC_NAME", "eisim-backend-data")
    cpu, memory = _job_resources(config)
    job_name = _safe_name(f"ces-sim-{experiment_id[:8]}")
    labels = {
        "app": "eisim",
        "component": "simulation-job",
        "ces-experiment-id": experiment_id,
    }

    pod_spec: Dict[str, Any] = {
        "restartPolicy": "Never",
        "affinity": {
            "podAffinity": {
                "requiredDuringSchedulingIgnoredDuringExecution": [
                    {
                        "labelSelector": {
                            "matchLabels": {
                                "app": "eisim",
                                "component": "control-plane",
                            }
                        },
                        "topologyKey": "kubernetes.io/hostname",
                    }
                ]
            }
        },
        "containers": [
            {
                "name": "simulation",
                "image": image,
                "imagePullPolicy": os.getenv(
                    "CES_OPENSHIFT_SIM_IMAGE_PULL_POLICY", "Always"
                ),
                "env": [
                    {"name": "CES_EXPERIMENT_ID", "value": experiment_id},
                    {
                        "name": "CES_CONFIG_JSON",
                        "value": config.get("CES_CONFIG_JSON", ""),
                    },
                    {
                        "name": "CES_CONTAINER_DATA_ROOT",
                        "value": get_container_data_root(),
                    },
                    {
                        "name": "JAVA_OPTS",
                        "value": os.getenv("CES_SIM_JAVA_OPTS", "-Xmx6g"),
                    },
                ],
                "resources": {
                    "requests": {"cpu": cpu, "memory": memory},
                    "limits": {"cpu": cpu, "memory": memory},
                },
                "volumeMounts": [
                    {
                        "name": "backend-data",
                        "mountPath": f"{get_container_data_root()}/ces_output",
                        "subPath": output_sub_path,
                    },
                    {
                        "name": "backend-data",
                        "mountPath": f"{get_container_data_root()}/ces_models",
                        "subPath": model_sub_path,
                    },
                ],
            }
        ],
        "volumes": [
            {"name": "backend-data", "persistentVolumeClaim": {"claimName": pvc_name}}
        ],
    }
    image_pull_secrets = _image_pull_secrets()
    if image_pull_secrets:
        pod_spec["imagePullSecrets"] = image_pull_secrets

    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": job_name, "labels": labels},
        "spec": {
            "backoffLimit": 0,
            "ttlSecondsAfterFinished": int(
                os.getenv("CES_OPENSHIFT_JOB_TTL_SECONDS", "3600")
            ),
            "template": {
                "metadata": {"labels": labels},
                "spec": pod_spec,
            },
        },
    }


def run_job(
    *,
    experiment_id: str,
    config: Dict[str, Any],
    output_dir: str,
    model_dir: str,
    log: Callable[[str], None],
) -> int:
    output_sub_path, model_sub_path = prepare_job_inputs(
        experiment_id=experiment_id,
        config=config,
        output_dir=output_dir,
        model_dir=model_dir,
    )
    namespace = _namespace()
    manifest = build_job_manifest(
        experiment_id=experiment_id,
        config=config,
        output_sub_path=output_sub_path,
        model_sub_path=model_sub_path,
    )
    job_name = manifest["metadata"]["name"]
    log(f"Starting OpenShift simulation Job: {job_name}")
    container = manifest["spec"]["template"]["spec"]["containers"][0]
    config["container_image"] = container["image"]
    config["docker_image"] = container["image"]
    log(f"Simulation image: {container['image']}")
    limits = container["resources"]["limits"]
    log(f"OpenShift Job resources: cpu={limits['cpu']}, memory={limits['memory']}")
    _validate_job_quota(namespace, manifest, log=log)
    _request("POST", f"/apis/batch/v1/namespaces/{namespace}/jobs", manifest)

    pod_name = ""
    emitted = ""
    try:
        pod_name = _wait_for_job_pod(namespace, job_name)
        log(f"OpenShift simulation pod: {pod_name}")
        start_deadline = time.monotonic() + 180
        started = False
        while True:
            pod = _request("GET", f"/api/v1/namespaces/{namespace}/pods/{pod_name}")
            statuses = pod.get("status", {}).get("containerStatuses", [])
            state = next(
                (
                    item.get("state", {})
                    for item in statuses
                    if item.get("name") == "simulation"
                ),
                {},
            )
            waiting = state.get("waiting", {})
            reason = waiting.get("reason", "")
            if reason in {
                "ErrImagePull",
                "ImagePullBackOff",
                "InvalidImageName",
                "CreateContainerConfigError",
                "CreateContainerError",
            }:
                raise OpenShiftRunnerError(
                    f"Simulation pod {pod_name} cannot start: {reason}: "
                    f"{waiting.get('message', '')}"
                )
            if pod.get("status", {}).get("phase") == "Failed" and not state.get(
                "terminated"
            ):
                raise OpenShiftRunnerError(
                    f"Simulation pod {pod_name} failed before startup"
                )
            if not started and not (state.get("running") or state.get("terminated")):
                if time.monotonic() >= start_deadline:
                    raise OpenShiftRunnerError(
                        f"Simulation pod {pod_name} did not start within 180 seconds: "
                        f"{reason or pod.get('status', {}).get('phase', 'Pending')}"
                    )
                time.sleep(2)
                continue
            started = True
            logs = _log_request(
                f"/api/v1/namespaces/{namespace}/pods/{pod_name}/log?container=simulation"
            )
            if logs.startswith(emitted):
                new_text = logs[len(emitted) :]
            else:
                new_text = logs
            emitted = logs
            for line in new_text.splitlines():
                if line.strip():
                    log(line.rstrip())

            terminated = state.get("terminated")
            if terminated:
                log(
                    f"OpenShift container termination: exitCode={terminated.get('exitCode', 1)}, "
                    f"reason={terminated.get('reason', 'unknown')}, message={terminated.get('message', '')}"
                )
                return int(terminated.get("exitCode", 1))
            time.sleep(2)
    finally:
        if os.getenv("CES_OPENSHIFT_KEEP_JOBS", "").strip().lower() not in {
            "1",
            "true",
            "yes",
        }:
            try:
                _request(
                    "DELETE",
                    f"/apis/batch/v1/namespaces/{namespace}/jobs/{job_name}?propagationPolicy=Background",
                )
            except Exception:
                pass
