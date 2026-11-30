import asyncio
import csv
import os
import platform
import shutil
import shlex
import time
import json
import hmac
import re
import traceback
import random
import base64
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List

if platform.system() == "Darwin":
    os.environ.setdefault("OBJC_DISABLE_INITIALIZE_FORK_SAFETY", "YES")

import psutil
import numpy as np
import tempfile

_EXP5_CASE_RE = re.compile(r"^t[CHD]_s\d+_d1000_hetero_\d+m_it\d+_seed\d+_both_DDPG$")

from services.config_loader import (
    get_container_data_root,
    get_default_docker_image,
    get_local_output_revision_root,
    get_remote_job_root,
    get_remote_model_library_root,
)
from services.pricing_model import canonicalize_pricing_model, is_learning_pricing_model
from services.runtime_artifacts import (
    ApptainerArtifact,
    RuntimeArtifactError,
    build_apptainer_ensure_script,
    build_remote_docker_ensure_script,
    resolve_apptainer_artifact,
    resolve_docker_reference,
)


def _env_with_legacy(name: str, legacy_name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value is not None:
        return value
    return os.getenv(legacy_name, default)


def _normalize_log_line(line: str) -> str:
    """
    Normalize decoded container log lines for UI readability.
    Replaces unknown-byte placeholders produced by decode(errors="replace").
    """
    if not line:
        return line
    return line.replace("\ufffd", "?")


def _safe_path_component(value: Any, max_len: int = 120) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "").strip())
    s = re.sub(r"-{2,}", "-", s).strip("-_.")
    if not s:
        s = "na"
    return s[:max_len]


def _resolve_experiment_label(payload: Dict[str, Any]) -> str:
    """
    Resolve experiment label for output folders and Slurm job names.

    This keeps names stable even when legacy/manual submissions omit
    experiment_name and only provide a case_id.
    """
    explicit = str(
        payload.get("experiment_name") or payload.get("experiment") or ""
    ).strip()
    if explicit and explicit != "manual_run":
        return explicit

    case_id = str(payload.get("case_id") or "").strip()
    if "__" in case_id:
        prefix = case_id.split("__", 1)[0].strip()
        if prefix:
            return prefix

    if _EXP5_CASE_RE.match(case_id):
        return "exp5_ddpg_training_efficiency"

    return explicit or "manual_run"


def _descriptive_prefix(payload: Dict[str, Any]) -> str:
    """
    Build a short, descriptive prefix from experiment config for folder/file names.
    Format: {topology}{servers}s_{pricing}_{devices}d_{duration}m
    Example: C20s_Load-Proportional_1000d_60m
    """
    case_id = payload.get("case_id")
    if case_id:
        return _safe_path_component(case_id, max_len=180)

    topo = str(payload.get("topology", "C")).upper()
    servers = payload.get("server_count", 20)
    pricing = (
        canonicalize_pricing_model(payload.get("pricing_model"), default="Unknown")
        or "Unknown"
    )
    devices = payload.get("device_count", 1000)
    duration = payload.get("duration", 60)
    hetero = "_hetero" if payload.get("heterogeneous") else "_homo"
    return f"{topo}{servers}s_{pricing}_{devices}d_{duration}m{hetero}"


def _payload_heterogeneous(payload: Dict[str, Any]) -> bool:
    value = payload.get("heterogeneous", False)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return bool(value)


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return bool(value)


def _validate_remote_sync_return_codes(
    output_return_code: int,
    model_return_code: int,
    *,
    publication_required: bool,
) -> None:
    """Fail before completion when authoritative remote artifacts did not sync."""
    if output_return_code != 0:
        raise RuntimeError(
            f"remote output synchronization failed with exit code {output_return_code}"
        )
    if publication_required and model_return_code != 0:
        raise RuntimeError(
            f"remote model synchronization failed with exit code {model_return_code}"
        )


def _pretrained_config_key(payload: Dict[str, Any]) -> str:
    topology = str(payload.get("topology", "C")).strip().upper() or "C"
    servers = int(payload.get("server_count", 20))
    devices = int(payload.get("device_count", 1000))
    hetero = "hetero" if _payload_heterogeneous(payload) else "homo"
    load_pattern = str(payload.get("load_pattern", "steady")).strip() or "steady"
    return f"t{topology}_s{servers}_d{devices}_{hetero}_{load_pattern}"


def _is_learning_pricing_model(pricing_model: Any) -> bool:
    return is_learning_pricing_model(pricing_model)


def _result_paths(
    repo_root: str, payload: Dict[str, Any], experiment_id: str
) -> Dict[str, str]:
    """
    Build stable, human-readable output paths.
    Layout:
    ces_output/revision/<experiment_name>/<campaign_name>/<case_id>/run_<short_hash>/{output,models}
    """
    short_hash = experiment_id.split("-")[0]
    campaign_name = _safe_path_component(
        payload.get("campaign_name") or "manual", max_len=96
    )
    experiment_name = _safe_path_component(
        _resolve_experiment_label(payload), max_len=64
    )
    case_id = _safe_path_component(
        payload.get("case_id") or _descriptive_prefix(payload), max_len=180
    )
    local_output_root = get_local_output_revision_root(repo_root=repo_root)
    run_root = os.path.join(
        local_output_root,
        experiment_name,
        campaign_name,
        case_id,
        f"run_{short_hash}",
    )
    return {
        "campaign_name": campaign_name,
        "experiment_name": experiment_name,
        "case_id": case_id,
        "run_root": run_root,
        "output_dir": os.path.join(run_root, "output"),
        "model_dir": os.path.join(run_root, "models"),
    }


def _docker_volume_flags(output_dir: str, model_dir: str) -> str:
    root = get_container_data_root()
    return "\n".join(
        [
            f"  -v {output_dir}:{root}/ces_output:rw \\",
            f"  -v {model_dir}:{root}/ces_models:rw \\",
        ]
    )


def _apptainer_bind_flags(output_dir: str, model_dir: str) -> str:
    root = get_container_data_root()
    return "\n".join(
        [
            f"  --bind {output_dir}:{root}/ces_output \\",
            f"  --bind {model_dir}:{root}/ces_models \\",
        ]
    )


def _slurm_job_name(payload: Dict[str, Any], experiment_id: str) -> str:
    """
    Build a descriptive Slurm job name while preserving hash uniqueness.
    """
    short_hash = experiment_id.split("-")[0]
    exp = _safe_path_component(_resolve_experiment_label(payload), max_len=14)
    model = _safe_path_component(
        canonicalize_pricing_model(payload.get("pricing_model"), default="Unknown"),
        max_len=18,
    )
    topo = _safe_path_component(payload.get("topology"), max_len=4).upper()
    servers = _safe_path_component(payload.get("server_count"), max_len=6)
    seed = _safe_path_component(payload.get("seed"), max_len=8)
    raw = f"ces_{exp}_{model}_t{topo}_s{servers}_seed{seed}_{short_hash}"
    return raw[:120]


def _write_local_run_metadata(
    run_root: str, payload: Dict[str, Any], experiment_id: str
) -> None:
    """
    Persist self-contained metadata inside the local run directory for post-hoc analysis.
    """
    try:
        os.makedirs(run_root, exist_ok=True)
        run_hash = experiment_id.split("-")[0]
        meta = {
            "experiment_id": experiment_id,
            "run_hash": run_hash,
            "experiment_name": payload.get("experiment_name")
            or payload.get("experiment"),
            "campaign_name": payload.get("campaign_name"),
            "case_id": payload.get("case_id"),
            "pricing_model": payload.get("pricing_model"),
            "topology": payload.get("topology"),
            "server_count": payload.get("server_count"),
            "device_count": payload.get("device_count"),
            "heterogeneous": payload.get("heterogeneous"),
            "load_pattern": payload.get("load_pattern"),
            "duration_min": payload.get("duration"),
            "iterations": payload.get("iterations"),
            "execution_mode": payload.get("execution_mode"),
            "seed": payload.get("seed"),
            "target_name": payload.get("target_name"),
            "generated_at_utc": datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat(),
        }
        with open(
            os.path.join(run_root, "run_metadata.json"), "w", encoding="utf-8"
        ) as f:
            json.dump(meta, f, indent=2, sort_keys=True)
    except Exception:
        pass


def _host_container_log_path(exp_id: str) -> str:
    """Return host-side debug log path for a simulation experiment."""
    backend_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    log_dir = os.path.join(backend_root, "data", "container_logs")
    os.makedirs(log_dir, exist_ok=True)
    return os.path.join(log_dir, f"{exp_id}.log")


def _host_artifacts_dir(exp_id: str) -> str:
    """Return host-side artifact directory for an experiment."""
    backend_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    art_dir = os.path.join(backend_root, "data", "simulations", exp_id)
    os.makedirs(art_dir, exist_ok=True)
    return art_dir


def _tmux_start_session_command(tmux_session: str, script_file_remote: str) -> str:
    """Build the remote tmux launch command without double-writing the same log."""
    return (
        f"tmux new-session -d -s {shlex.quote(tmux_session)} "
        f"'bash {shlex.quote(script_file_remote)}'"
    )


def _safe_link(target_path: str, link_path: str) -> None:
    """
    Best-effort symlink creation.
    Falls back silently when the platform/filesystem disallows symlinks.
    """
    try:
        if os.path.lexists(link_path):
            if os.path.islink(link_path) or os.path.isfile(link_path):
                os.remove(link_path)
            else:
                shutil.rmtree(link_path)
        os.symlink(target_path, link_path)
    except Exception:
        pass


def _write_artifacts_manifest(
    exp_id: str,
    *,
    output_dir: Optional[str] = None,
    model_dir: Optional[str] = None,
    config_json_path: Optional[str] = None,
    desc_prefix: Optional[str] = None,
    campaign_name: Optional[str] = None,
    experiment_name: Optional[str] = None,
    case_id: Optional[str] = None,
    execution_mode: Optional[str] = None,
    iterations: Optional[Any] = None,
    seed: Optional[Any] = None,
) -> None:
    """Persist a host-side artifacts manifest and stable shortcuts for debugging."""
    art_dir = _host_artifacts_dir(exp_id)
    container_log_file = _host_container_log_path(exp_id)

    manifest = {
        "experiment_id": exp_id,
        "campaign_name": campaign_name,
        "experiment_name": experiment_name,
        "case_id": case_id,
        "desc_prefix": desc_prefix,
        "execution_mode": execution_mode,
        "iterations": iterations,
        "seed": seed,
        "container_log_file": container_log_file,
        "output_dir": output_dir,
        "model_dir": model_dir,
        "config_json_path": config_json_path,
    }
    try:
        with open(os.path.join(art_dir, "artifacts.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
    except Exception:
        pass

    _safe_link(container_log_file, os.path.join(art_dir, "container.log"))
    if output_dir:
        _safe_link(output_dir, os.path.join(art_dir, "output"))
    if model_dir:
        _safe_link(model_dir, os.path.join(art_dir, "models"))
    if config_json_path:
        _safe_link(config_json_path, os.path.join(art_dir, "config.json"))

    # Provide human-readable browsing path in addition to UUID-based artifacts folder.
    if experiment_name and case_id:
        try:
            sim_root = os.path.dirname(art_dir)
            alias_dir = os.path.join(
                sim_root,
                "by_experiment",
                _safe_path_component(experiment_name, max_len=64),
                _safe_path_component(campaign_name or "manual", max_len=96),
                _safe_path_component(case_id, max_len=180),
            )
            os.makedirs(alias_dir, exist_ok=True)
            _safe_link(art_dir, os.path.join(alias_dir, f"run_{exp_id.split('-')[0]}"))
        except Exception:
            pass


def _clamp_stress_csv_times(output_root: str, duration_minutes: Any) -> int:
    """
    Best-effort safety clamp for stress_test_metrics CSVs:
    ensure SimTime never exceeds configured simulation duration (seconds).
    """
    try:
        max_sim_time = float(duration_minutes) * 60.0
    except Exception:
        return 0

    if max_sim_time <= 0 or not output_root or not os.path.isdir(output_root):
        return 0

    clamped_files = 0
    for root, _, files in os.walk(output_root):
        for name in files:
            if not name.startswith("stress_test_metrics_") or not name.endswith(".csv"):
                continue
            path = os.path.join(root, name)
            try:
                with open(path, "r", encoding="utf-8", newline="") as f:
                    reader = csv.reader(f)
                    rows = list(reader)
                if not rows:
                    continue

                header = rows[0]
                try:
                    sim_col = header.index("SimTime")
                except ValueError:
                    continue

                changed = False
                out_rows = [header]
                for row in rows[1:]:
                    if sim_col >= len(row):
                        out_rows.append(row)
                        continue
                    try:
                        sim_t = float(row[sim_col])
                    except Exception:
                        out_rows.append(row)
                        continue
                    if sim_t > max_sim_time:
                        row = list(row)
                        row[sim_col] = f"{max_sim_time:.2f}".rstrip("0").rstrip(".")
                        changed = True
                    out_rows.append(row)

                if not changed:
                    continue

                tmp_path = f"{path}.tmp"
                with open(tmp_path, "w", encoding="utf-8", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerows(out_rows)
                os.replace(tmp_path, path)
                clamped_files += 1
            except Exception:
                continue
    return clamped_files


class LogBuffer:
    """
    Streams logs and metrics to frontend immediately via Redis.

    - Logs: Published to Redis immediately (no batching) for responsive frontend.
    - Metrics: Published to Redis immediately for real-time charts; SQLite writes
      are batched for efficiency (reduces DB write amplification).
    """

    def __init__(
        self,
        exp_id: str,
        metrics_db_batch_size: int = 200,
        metrics_db_flush_interval: float = 15.0,
    ):
        self.exp_id = exp_id
        self.metrics_db_batch_size = int(
            _env_with_legacy(
                "CES_METRICS_DB_BATCH_SIZE",
                "EISIM_METRICS_DB_BATCH_SIZE",
                str(metrics_db_batch_size),
            )
        )
        self.metrics_db_flush_interval = float(
            _env_with_legacy(
                "CES_METRICS_DB_FLUSH_INTERVAL",
                "EISIM_METRICS_DB_FLUSH_INTERVAL",
                str(metrics_db_flush_interval),
            )
        )
        # off (default): no worker-side SQLite metrics writes (avoids write-lock storms)
        # best_effort: try writes, skip transient lock errors
        # strict: raise on write errors
        self.sqlite_metrics_mode = (
            _env_with_legacy(
                "CES_SQLITE_METRICS_MODE", "EISIM_SQLITE_METRICS_MODE", "off"
            )
            .strip()
            .lower()
        )
        self.metrics_db_buffer: List[Dict[str, Any]] = []
        self.last_db_flush = time.time()
        self.cumulative_profit = 0.0
        self.host_log_path = _host_container_log_path(exp_id)

    def _append_host_log_line(self, line: str) -> None:
        """Append a line to host-side simulation log for container-debug visibility."""
        if not line:
            return
        try:
            with open(self.host_log_path, "a", encoding="utf-8") as f:
                f.write(line.rstrip("\n") + "\n")
        except Exception:
            # Logging must never break the simulation execution flow.
            pass

    async def add_log(self, message: str) -> None:
        """Stream a log message to Redis immediately"""
        self._append_host_log_line(message)
        from services import metrics_streamer

        await metrics_streamer.publish_log(self.exp_id, {"message": message})

    async def add_metric(self, metric: Dict[str, Any]) -> None:
        """Stream metric to Redis immediately; batch SQLite writes for efficiency."""
        from services import metrics_streamer

        # Normalize cumulative vs marginal profit semantics.
        # SimLog streams `edge_profit` as cumulative total profit, while
        # `marginal_profit` may be cumulative in some runs and step-wise in others.
        explicit_cumulative = metric.get("cumulative_net_profit")
        edge_profit = metric.get("edge_profit")
        marginal_profit = metric.get("marginal_profit")

        if explicit_cumulative is not None:
            self.cumulative_profit = float(explicit_cumulative)
        elif edge_profit is not None:
            self.cumulative_profit = float(edge_profit)
        else:
            self.cumulative_profit += float(marginal_profit or 0.0)

        # Inject normalized cumulative value into the metric object
        metric["cumulative_net_profit"] = self.cumulative_profit
        self._append_host_log_line(
            f"METRICS {json.dumps(metric, ensure_ascii=False, default=str)}"
        )

        # Immediate Redis publish for responsive frontend
        await metrics_streamer.publish_metrics(
            self.exp_id, {"type": "metrics", **metric}
        )

        if self.sqlite_metrics_mode != "off":
            # Batch SQLite writes to reduce DB load
            self.metrics_db_buffer.append(
                {
                    "sim_time": metric.get("sim_time", metric.get("SimTime", 0.0)),
                    "edge_profit": metric.get("edge_profit", 0.0),
                    "marginal_profit": metric.get("marginal_profit"),
                    "cumulative_net_profit": self.cumulative_profit,
                    "user_utility": metric.get("user_utility")
                    or metric.get("avg_user_utility"),
                    "active_ues": metric.get("active_ues"),
                }
            )
            if self._should_flush_db():
                await self._flush_db()

    def _should_flush_db(self) -> bool:
        """Check if SQLite metrics buffer should be flushed."""
        return (
            len(self.metrics_db_buffer) >= self.metrics_db_batch_size
            or time.time() - self.last_db_flush > self.metrics_db_flush_interval
        )

    async def _flush_db(self) -> None:
        """Flush metrics to SQLite only."""
        from services.database import append_metrics_batch

        if not self.metrics_db_buffer:
            self.last_db_flush = time.time()
            return

        try:
            await append_metrics_batch(self.exp_id, self.metrics_db_buffer)
            self.metrics_db_buffer.clear()
        except Exception as e:
            msg = str(e).lower()
            is_lock = (
                "database is locked" in msg
                or "database table is locked" in msg
                or "database schema is locked" in msg
            )
            if self.sqlite_metrics_mode == "strict" or not is_lock:
                raise
            # best-effort mode: keep running, drop the buffered metrics batch on lock.
            self._append_host_log_line(
                f"METRICS_DB_WARN lock contention while flushing SQLite metrics; "
                f"dropping {len(self.metrics_db_buffer)} buffered points"
            )
            self.metrics_db_buffer.clear()
        self.last_db_flush = time.time()

    async def flush_final(self) -> None:
        """Final flush - ensures all SQLite metrics are written."""
        await self._flush_db()


def _prepare_config(payload: Dict[str, Any]):
    """
    Parse and validate the payload using ConfigAdapter.
    """
    from services.config_adapter import ConfigAdapter

    is_valid, error = ConfigAdapter.validate(payload)
    if not is_valid:
        raise ValueError(f"Invalid configuration: {error}")
    return ConfigAdapter.from_dict(payload)


def _get_legacy_payload(config) -> Dict[str, Any]:
    """
    Convert SimConfig back to legacy format for compatibility.
    """
    from services.config_adapter import ConfigAdapter

    return ConfigAdapter.to_legacy_dict(config)


async def _run_simulation_job_async(
    experiment_id: str, payload: Dict[str, Any]
) -> None:
    """Internal async implementation of the simulation job."""
    from services import metrics_streamer, docker_runner
    from services.configuration_resolver import resolve_configuration
    from services.database import (
        get_experiment,
        update_experiment_status,
        update_experiment_output_dirs,
        update_experiment_container_id,
    )

    cpu_limit: Optional[float] = payload.get("cpu_limit")
    mem_limit_mb: Optional[int] = payload.get("mem_limit_mb")

    # Mark job as running
    await update_experiment_status(experiment_id, "running")
    local_runtime = os.getenv("CES_LOCAL_RUNTIME", "docker").strip().lower()
    runtime_label = (
        "OpenShift" if local_runtime in {"openshift", "kubernetes", "k8s"} else "Docker"
    )
    await metrics_streamer.publish_log(
        experiment_id, {"message": f"Starting simulation ({runtime_label})..."}
    )

    # Setup simulation config (JSON)
    await metrics_streamer.publish_log(
        experiment_id, {"message": "Generating JSON configuration..."}
    )

    seed = payload.get("seed", 42)

    random.seed(seed)
    np.random.seed(seed)

    # Resolve through the same deterministic pipeline used by the pre-run
    # review endpoint. Named sites, per-region WAN links, Cloud carbon/price,
    # and seeded server classes therefore cannot drift after confirmation.
    resolved = resolve_configuration(payload)
    expected_sha = str(
        payload.get("reviewed_config_sha256")
        or payload.get("expected_config_sha256")
        or ""
    )
    if expected_sha and not hmac.compare_digest(expected_sha, resolved.sha256):
        raise ValueError(
            "Resolved configuration no longer matches the reviewed SHA-256; "
            "the simulator was not started"
        )
    config = resolved.config
    config_json = resolved.canonical_json
    payload["config_sha256"] = resolved.sha256
    payload["CES_CONFIG_JSON"] = config_json

    # Detailed logging for visibility
    await metrics_streamer.publish_log(
        experiment_id,
        {"message": f"Simulation Logic: Pricing Model set to '{config.pricing.model}'"},
    )
    if config.loadPattern.multipliers and config.loadPattern.intervals:
        await metrics_streamer.publish_log(
            experiment_id,
            {
                "message": (
                    "Simulation Logic: Load pattern "
                    f"'{config.loadPattern.pattern}' with multipliers={config.loadPattern.multipliers} "
                    f"and intervals={config.loadPattern.intervals}"
                )
            },
        )
    server_classes = [
        node.serverClass for node in config.infrastructure.nodes if node.serverClass
    ]
    if server_classes:
        unique_classes = set(server_classes)
        await metrics_streamer.publish_log(
            experiment_id,
            {
                "message": f"Simulation Logic: Server classes assigned: {', '.join(unique_classes)}"
            },
        )
    else:
        await metrics_streamer.publish_log(
            experiment_id,
            {
                "message": "Simulation Logic: No server classes provided. Using default baseline servers."
            },
        )

    # Persist config.json in both temp (for Docker mount) and artifacts dir (for download)
    config_json_path = os.path.join(
        tempfile.gettempdir(), f"ces_config_{experiment_id}.json"
    )
    with open(config_json_path, "w") as f:
        f.write(config_json)

    # Also save a durable copy in the artifacts directory
    art_dir = _host_artifacts_dir(experiment_id)
    durable_config_path = os.path.join(art_dir, "experiment_config.json")
    with open(durable_config_path, "w") as f:
        f.write(config_json)

    await metrics_streamer.publish_log(
        experiment_id,
        {
            "message": "Simulation Logic: Final JSON configuration generated successfully."
        },
    )

    # Base directory for data files
    repo_root = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "..")
    )

    # Setup output tracking paths with readable hierarchy:
    # ces_output/revision/<experiment>/<campaign>/<case_id>/run_<hash>/{output,models}
    path_info = _result_paths(repo_root, payload, experiment_id)
    desc_prefix = path_info["case_id"]
    out_dir = path_info["output_dir"]
    model_dir = path_info["model_dir"]
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(model_dir, exist_ok=True)
    payload["_output_dir_hint"] = out_dir
    payload["_model_dir_hint"] = model_dir
    _write_local_run_metadata(path_info["run_root"], payload, experiment_id)
    await metrics_streamer.publish_log(
        experiment_id,
        {
            "message": (
                f"Run labeling: experiment={path_info['experiment_name']} "
                f"phase={path_info['campaign_name']} "
                f"case={path_info['case_id']} run={os.path.basename(path_info['run_root'])}"
            )
        },
    )
    # Keep output_dirs shape consistent with queue_manager:
    # [train_or_placeholder, eval_output, model_dir]
    await update_experiment_output_dirs(experiment_id, [out_dir, out_dir, model_dir])
    _write_artifacts_manifest(
        experiment_id,
        output_dir=out_dir,
        model_dir=model_dir,
        config_json_path=config_json_path,
        desc_prefix=desc_prefix,
        campaign_name=path_info["campaign_name"],
        experiment_name=path_info["experiment_name"],
        case_id=path_info["case_id"],
        execution_mode=payload.get("execution_mode"),
        iterations=payload.get("iterations"),
        seed=payload.get("seed"),
    )

    target = payload.get("target", "local")
    await metrics_streamer.publish_log(
        experiment_id, {"message": f"Trace: Selected target is {target}"}
    )

    if target == "remote":
        await metrics_streamer.publish_log(
            experiment_id, {"message": "Trace: Initiating remote simulation flow"}
        )
        await _run_remote_simulation(experiment_id, payload, repo_root)
    else:
        _maybe_attach_local_pretrained_model(payload)
        await metrics_streamer.publish_log(
            experiment_id, {"message": "Trace: Initiating local simulation flow"}
        )
        if local_runtime in {"openshift", "kubernetes", "k8s"}:
            await _run_local_openshift_simulation(
                experiment_id, payload, repo_root, out_dir, model_dir
            )
        else:
            await _run_local_docker_simulation(
                experiment_id, payload, repo_root, out_dir
            )

    # Derive publication evidence only after a successful run and after remote
    # outputs have been synchronized. Detached Slurm jobs are finalized by the
    # queue monitor when their result synchronization completes.
    completed = await get_experiment(experiment_id)
    if completed and str(completed.get("status", "")).lower() == "completed":
        from services.queue_telemetry import finalize_experiment_queue_telemetry

        output_dirs = completed.get("output_dirs") or [out_dir]
        try:
            evidence = await finalize_experiment_queue_telemetry(
                experiment_id,
                output_dirs,
                config_file=durable_config_path,
            )
            await metrics_streamer.publish_log(
                experiment_id,
                {
                    "message": f"Publication evidence: verified {len(evidence)} queue telemetry artifact(s)."
                },
            )
        except Exception as exc:
            if _truthy(payload.get("publication_evidence_required", False)):
                await update_experiment_status(experiment_id, "failed")
                await metrics_streamer.publish_state(
                    experiment_id,
                    {"status": "failed", "reason": f"PUBLICATION_EVIDENCE: {exc}"},
                )
                raise RuntimeError(
                    f"required publication queue evidence is unavailable: {exc}"
                ) from exc
            await metrics_streamer.publish_log(
                experiment_id,
                {"message": f"Publication evidence warning: {exc}"},
            )

        from services.run_provenance import finalize_run_provenance

        try:
            provenance_path = finalize_run_provenance(
                experiment_id=experiment_id,
                output_dirs=output_dirs,
                config_file=durable_config_path,
                payload=payload,
                repo_root=repo_root,
                destination=os.path.join(path_info["run_root"], "provenance.json"),
                publication_strict=_truthy(
                    payload.get("publication_evidence_required", False)
                ),
            )
            await metrics_streamer.publish_log(
                experiment_id,
                {"message": f"Publication provenance: {provenance_path}"},
            )
        except Exception as exc:
            if _truthy(payload.get("publication_evidence_required", False)):
                await update_experiment_status(experiment_id, "failed")
                await metrics_streamer.publish_state(
                    experiment_id,
                    {"status": "failed", "reason": f"PUBLICATION_PROVENANCE: {exc}"},
                )
                raise RuntimeError(
                    f"required publication provenance is unavailable: {exc}"
                ) from exc
            await metrics_streamer.publish_log(
                experiment_id,
                {"message": f"Publication provenance warning: {exc}"},
            )

    # Set TTL on streams for automatic cleanup after 24 hours
    await metrics_streamer.set_stream_ttl(experiment_id)


def _maybe_attach_local_pretrained_model(payload: Dict[str, Any]) -> None:
    if payload.get("pretrained_model_path"):
        return
    if str(payload.get("pricing_model", "")).strip().upper() != "DDPG":
        return
    if str(payload.get("execution_mode", "")).strip().lower() != "eval":
        return
    seed = int(payload.get("seed", 42))
    key = f"{_pretrained_config_key(payload)}_seed{seed}"
    root = (
        os.getenv("CES_LOCAL_TRAINED_MODEL_ROOT")
        or os.getenv("EISIM_LOCAL_TRAINED_MODEL_ROOT")
        or "/opt/eisim/gui/backend/data/trained/ddpg_eval_grid_seed42_final"
    )
    candidate = os.path.join(root, key, "models", "checkpoint")
    if os.path.isdir(candidate):
        try:
            actor = next(
                os.path.join(dirpath, name)
                for dirpath, _dirnames, filenames in os.walk(candidate)
                for name in filenames
                if name == "actor.zip"
            )
        except StopIteration:
            actor = ""
        if actor:
            payload["pretrained_model_path"] = candidate


async def _wait_for_local_resources(
    experiment_id: str, mem_mb_req: int, timeout_sec: int = 1800
):
    """
    Wait until the local host has enough available RAM for the simulation.
    Java simulations are RAM-intensive; this prevents OOM on the host.
    """
    from services import metrics_streamer

    start_time = time.time()
    # Required = requested limit + 512MB system buffer
    required_mb = mem_mb_req + 512
    required_bytes = required_mb * 1024 * 1024

    last_log_time = 0
    while time.time() - start_time < timeout_sec:
        mem = psutil.virtual_memory()
        if mem.available >= required_bytes:
            if last_log_time > 0:
                await metrics_streamer.publish_log(
                    experiment_id,
                    {"message": "Resources available. Starting simulation..."},
                )
            return True

        if time.time() - last_log_time >= 60:
            last_log_time = time.time()
            await metrics_streamer.publish_log(
                experiment_id,
                {
                    "message": f"RESOURCE DELAY: Host is low on memory. Available={mem.available // (1024*1024)}MB, Required={required_mb}MB. Waiting..."
                },
            )

        await asyncio.sleep(15)

    return False


async def _run_local_docker_simulation(
    experiment_id: str, payload: Dict[str, Any], repo_root: str, out_dir: str
):
    """Run simulation in a local Docker container."""
    from services import docker_runner, metrics_streamer
    from services.database import (
        update_experiment_status,
        update_experiment_container_id,
    )

    cpu_limit = payload.get("cpu_limit")
    mem_limit_mb = payload.get("mem_limit_mb")

    buffer = LogBuffer(experiment_id)
    await buffer.add_log(f"Host container log file: {buffer.host_log_path}")

    container = None
    try:

        # TODO: check this
        container = docker_runner.create_and_start_container(
            experiment_id=experiment_id,
            config=payload,
            cpu_limit=cpu_limit,
            mem_limit_mb=mem_limit_mb,
        )

        await update_experiment_container_id(experiment_id, container.id)

        # Emit initial progress state
        await metrics_streamer.publish_state(
            experiment_id, {"status": "RUNNING", "progress": 0.0}
        )

        duration_mins = payload.get("duration", 60)
        duration_secs = max(1.0, duration_mins * 60)
        start_time = time.time()
        last_progress_sent = -1.0
        last_progress_ts = 0.0

        log_buffer_str = ""
        for raw in container.logs(stream=True, follow=True):
            now = time.time()
            est_progress = min(99.9, (now - start_time) / duration_secs * 100.0)
            if (est_progress - last_progress_sent >= 1.0) or (
                now - last_progress_ts >= 5.0
            ):
                last_progress_sent = est_progress
                last_progress_ts = now
                await metrics_streamer.publish_metrics(
                    experiment_id,
                    {"type": "metrics", "progress": round(est_progress, 1)},
                )
                await metrics_streamer.publish_state(
                    experiment_id,
                    {"status": "RUNNING", "progress": round(est_progress, 1)},
                )

            chunk = raw.decode("utf-8", errors="replace")
            log_buffer_str += chunk

            while "\n" in log_buffer_str:
                line, log_buffer_str = log_buffer_str.split("\n", 1)
                line = line.rstrip()
                if not line:
                    continue

                # Clean up Docker multiplexing headers if TTY was not enabled or for robustness
                line = re.sub(r"^[\x00-\x08\x0B\x0C\x0E-\x1F].{7}", "", line)
                line = re.sub(r"^\[[a-f0-9]+\]\s+", "", line)
                line = _normalize_log_line(line)

                if "METRICS " in line:
                    try:
                        idx = line.find("METRICS ")
                        payload_str = line[idx + len("METRICS ") :].strip()
                        metrics_obj = json.loads(payload_str)
                        # Stream metric immediately to Redis; batch SQLite writes
                        await buffer.add_metric(metrics_obj)
                        continue
                    except Exception:
                        pass

                # Stream log immediately to Redis
                await buffer.add_log(line)

        # Process any remaining content in the buffer
        if log_buffer_str.strip():
            line = log_buffer_str.strip()
            await buffer.add_log(line)

        # Final flush to ensure all data is written
        await buffer.flush_final()

        exit_status = container.wait()
        status_code = exit_status.get("StatusCode")
        clamped = _clamp_stress_csv_times(out_dir, payload.get("duration", 60))
        if clamped > 0:
            await buffer.add_log(
                f"Post-processing: clamped SimTime to duration in {clamped} stress CSV file(s)."
            )
        if status_code == 0:
            await update_experiment_status(experiment_id, "completed")
            await metrics_streamer.publish_state(
                experiment_id, {"status": "completed", "progress": 100.0}
            )
        else:
            reason = f"EXIT_{status_code}"
            try:
                container.reload()
                oom_killed = bool(container.attrs.get("State", {}).get("OOMKilled"))
            except Exception:
                oom_killed = False
            if oom_killed:
                reason = "OOM_KILLED"
                await buffer.add_log(
                    "CRITICAL ERROR: Docker reported OOMKilled for the simulation container."
                )
            elif status_code == 137:
                await buffer.add_log(
                    "Simulation exited with code 137 (SIGKILL); memory exhaustion is not confirmed."
                )
            await buffer.flush_final()

            await update_experiment_status(experiment_id, "failed")
            await metrics_streamer.publish_state(
                experiment_id, {"status": "failed", "reason": reason}
            )
    finally:
        # Ensure buffer is flushed even on error
        await buffer.flush_final()
        if container:
            docker_runner.stop_and_remove_container(container.id)


async def _run_local_openshift_simulation(
    experiment_id: str,
    payload: Dict[str, Any],
    repo_root: str,
    out_dir: str,
    model_dir: str,
):
    """Run simulation as an OpenShift Job using the Rahti-built simulation image."""
    from services import metrics_streamer, openshift_runner
    from services.database import update_experiment_status

    buffer = LogBuffer(experiment_id)
    await buffer.add_log(f"Host container log file: {buffer.host_log_path}")
    await metrics_streamer.publish_state(
        experiment_id, {"status": "RUNNING", "progress": 0.0}
    )

    loop = asyncio.get_running_loop()

    async def _handle_line(line: str) -> None:
        line = _normalize_log_line(line)
        # Route economic telemetry to the metrics stream so the live charts
        # update; everything else is streamed as a log line. Without this the
        # frontend keeps showing "Awaiting economic telemetry..." because the
        # METRICS payloads only reach the console log, not the metrics channel.
        if "METRICS " in line:
            try:
                idx = line.find("METRICS ")
                payload_str = line[idx + len("METRICS ") :].strip()
                metrics_obj = json.loads(payload_str)
                await buffer.add_metric(metrics_obj)
                progress = metrics_obj.get("progress")
                if progress is not None:
                    await metrics_streamer.publish_state(
                        experiment_id,
                        {"status": "RUNNING", "progress": round(float(progress), 1)},
                    )
                return
            except Exception:
                pass
        await buffer.add_log(line)

    def emit(line: str) -> None:
        future = asyncio.run_coroutine_threadsafe(_handle_line(line), loop)
        try:
            future.result(timeout=10)
        except Exception:
            pass

    try:
        exit_code = await asyncio.to_thread(
            openshift_runner.run_job,
            experiment_id=experiment_id,
            config=payload,
            output_dir=out_dir,
            model_dir=model_dir,
            log=emit,
        )
        await buffer.flush_final()
        clamped = _clamp_stress_csv_times(out_dir, payload.get("duration", 60))
        if clamped > 0:
            await buffer.add_log(
                f"Post-processing: clamped SimTime to duration in {clamped} stress CSV file(s)."
            )
        if exit_code == 0:
            await update_experiment_status(experiment_id, "completed")
            await metrics_streamer.publish_state(
                experiment_id, {"status": "completed", "progress": 100.0}
            )
        else:
            await buffer.add_log(
                f"OpenShift simulation Job exited with code {exit_code}"
            )
            await update_experiment_status(experiment_id, "failed")
            await metrics_streamer.publish_state(
                experiment_id,
                {"status": "failed", "reason": f"OpenShift Job exit code {exit_code}"},
            )
    except Exception as exc:
        await buffer.add_log(f"OpenShift simulation failed before completion: {exc}")
        await buffer.flush_final()
        await update_experiment_status(experiment_id, "failed")
        await metrics_streamer.publish_state(
            experiment_id,
            {"status": "failed", "reason": str(exc)},
        )
        raise
    finally:
        await buffer.flush_final()


def _get_remote_config(payload: Dict[str, Any], key: str, default: Any = None) -> Any:
    """Get config value from payload or backend_target (supports both snake_case and camelCase)."""
    val = payload.get(key)
    if val is not None and val != "":
        return val
    bt = payload.get("backend_target") or {}
    if not isinstance(bt, dict):
        return default
    # Try snake_case then camelCase - use explicit None checks to handle False values correctly
    snake_key = "".join(
        w if i == 0 else w.capitalize() for i, w in enumerate(key.split("_"))
    )
    snake_val = bt.get(key)
    if snake_val is not None and snake_val != "":
        return snake_val
    camel_val = bt.get(snake_key)
    if camel_val is not None and camel_val != "":
        return camel_val
    return default


async def _run_remote_simulation(
    experiment_id: str, payload: Dict[str, Any], repo_root: str
):
    """Run simulation on a remote host via SSH using Docker or Apptainer."""
    from services import metrics_streamer, docker_runner
    from services.docker_runner import MIN_MEMORY_MB, MAX_MEMORY_MB, MIN_CPU, MAX_CPU
    from services.database import (
        update_experiment_status,
        update_experiment_output_dirs,
        update_experiment_container_id,
    )

    await metrics_streamer.publish_log(
        experiment_id, {"message": "Trace: _run_remote_simulation entering"}
    )

    # Create log buffer for efficient batching
    buffer = LogBuffer(experiment_id)
    await buffer.add_log(f"Host container log file: {buffer.host_log_path}")

    # Get resource limits from payload or auto-estimate
    await metrics_streamer.publish_log(
        experiment_id, {"message": "Trace: estimating resource limits"}
    )
    cpu_limit, mem_limit_mb = docker_runner.get_resource_limits_from_config(payload)

    # Apply bounds consistently
    if mem_limit_mb is not None:
        mem_limit_mb = max(MIN_MEMORY_MB, min(MAX_MEMORY_MB, mem_limit_mb))
    else:
        mem_limit_mb = MIN_MEMORY_MB

    if cpu_limit is not None:
        cpu_limit = max(MIN_CPU, min(MAX_CPU, cpu_limit))
    else:
        cpu_limit = MIN_CPU

    # Calculate JVM heap size (75% of container memory)
    heap_size_mb = int(mem_limit_mb * 0.75)
    java_opts = f"-Xmx{heap_size_mb}m"

    try:
        await metrics_streamer.publish_log(
            experiment_id, {"message": "Trace: parsing remote config"}
        )
        # Merge from backend_target when top-level is missing
        use_ssh_config = _get_remote_config(payload, "use_ssh_config") or False
        target_host = _get_remote_config(payload, "target_host")
        target_user = _get_remote_config(payload, "target_user") or ""
        if not use_ssh_config and not target_user:
            raise ValueError("target_user is required unless use_ssh_config is enabled")
        bastion_host_raw = _get_remote_config(payload, "bastion_host")
        bastion_host = bastion_host_raw if bastion_host_raw is not None else ""
        bastion_port = _get_remote_config(payload, "bastion_port") or 22
        bastion_user = _get_remote_config(payload, "bastion_user") or ""
        ssh_key_path = _get_remote_config(payload, "ssh_key_path") or "~/.ssh/id_ed25519"
        remote_dir = _get_remote_config(payload, "remote_dir")
        container_runtime = (
            str(_get_remote_config(payload, "container_runtime", "docker") or "docker")
            .strip()
            .lower()
        )
        if container_runtime not in {"docker", "apptainer"}:
            await buffer.add_log(
                f"Warning: unknown container_runtime='{container_runtime}', defaulting to docker"
            )
            container_runtime = "docker"

        container_image = (
            _get_remote_config(payload, "container_image")
            or _get_remote_config(payload, "docker_image")
            or payload.get("container_image")
            or payload.get("docker_image")
            or ""
        )
        # For Apptainer with a pre-staged SIF, container_image should stay empty
        # so the run script skips the pull step.  Only apply the Docker default
        # when actually running Docker.
        if not container_image and container_runtime == "docker":
            container_image = get_default_docker_image()
        container_digest = _get_remote_config(payload, "container_digest") or ""
        publication_required = _truthy(
            payload.get("publication_evidence_required", False)
        )
        if container_runtime == "docker":
            container_image, resolved_container_digest = resolve_docker_reference(
                str(container_image), container_digest
            )
            container_digest = (
                f"sha256:{resolved_container_digest}"
                if resolved_container_digest
                else ""
            )
            payload["container_image"] = container_image
            payload["docker_image"] = container_image
            if container_digest:
                payload["container_digest"] = container_digest
            if publication_required and not resolved_container_digest:
                raise RuntimeArtifactError(
                    "publication Docker runs require container_digest or an @sha256 image reference"
                )
        docker_image = container_image  # backward-compatible naming for existing paths
        apptainer_sif_path = _get_remote_config(payload, "apptainer_sif_path")
        apptainer_sif_sha256 = _get_remote_config(payload, "apptainer_sif_sha256") or ""
        apptainer_cache_dir = _get_remote_config(payload, "apptainer_cache_dir")
        apptainer_tmp_dir = _get_remote_config(payload, "apptainer_tmp_dir")
        runtime_artifact_cache_dir = (
            _get_remote_config(payload, "runtime_artifact_cache_dir") or ""
        )
        runtime_artifact_allow_mutable = _truthy(
            _get_remote_config(payload, "runtime_artifact_allow_mutable", False)
        )
        apptainer_authfile = _get_remote_config(payload, "apptainer_authfile") or ""
        apptainer_executable = _get_remote_config(payload, "apptainer_executable") or ""
        apptainer_registry_username = _get_remote_config(
            payload, "apptainer_registry_username"
        ) or _env_with_legacy(
            "CES_APPTAINER_REGISTRY_USERNAME",
            "EISIM_APPTAINER_REGISTRY_USERNAME",
            "",
        )
        apptainer_registry_password = _get_remote_config(
            payload, "apptainer_registry_password"
        ) or _env_with_legacy(
            "CES_APPTAINER_REGISTRY_PASSWORD",
            "EISIM_APPTAINER_REGISTRY_PASSWORD",
            "",
        )
        if (
            apptainer_registry_username or apptainer_registry_password
        ) and not apptainer_authfile:
            raise RuntimeArtifactError(
                "inline Apptainer registry credentials are no longer written into job scripts; "
                "configure apptainer_authfile on the target instead"
            )
        remote_scheduler = (
            str(_get_remote_config(payload, "remote_scheduler", "") or "")
            .strip()
            .lower()
        )
        if remote_scheduler not in {"", "direct", "slurm"}:
            await buffer.add_log(
                f"Warning: unknown remote_scheduler='{remote_scheduler}', defaulting to direct"
            )
            remote_scheduler = "direct"
        if not remote_scheduler:
            if container_runtime == "apptainer" and any(
                cluster in (target_host or "").lower()
                for cluster in ("puhti", "mahti", "roihu")
            ):
                remote_scheduler = "slurm"
            else:
                remote_scheduler = "direct"
        detach_remote_dispatch = bool(
            _get_remote_config(payload, "detach_remote_dispatch", True)
        )

        slurm_account = str(_get_remote_config(payload, "slurm_account") or "").strip()
        slurm_partition = str(_get_remote_config(payload, "slurm_partition") or "gpu").strip()
        slurm_time = str(_get_remote_config(payload, "slurm_time") or "08:00:00").strip()
        slurm_workdir = str(_get_remote_config(payload, "slurm_workdir") or f"/users/{target_user}/ces").strip()
        
        # Only use v100:1 as a fallback if the config is completely missing (None)
        # An empty string "" should be preserved to allow CPU-only jobs.
        slurm_gres_gpu_raw = _get_remote_config(payload, "slurm_gres_gpu")
        if slurm_gres_gpu_raw is None:
            slurm_gres_gpu = "v100:1"
        else:
            slurm_gres_gpu = str(slurm_gres_gpu_raw).strip()

        # SAFETY GUARD: Partitions without GPUs must never request GPU gres.
        # On Puhti, 'small' and 'interactive' partitions have NO GPUs.
        # Requesting gpu gres on these partitions causes immediate job failure.
        gpu_incompatible_partitions = {"small", "interactive", "test", "longrun"}
        if slurm_partition.lower() in gpu_incompatible_partitions and slurm_gres_gpu:
            await buffer.add_log(
                f"Safety guard: stripping GPU gres '{slurm_gres_gpu}' "
                f"because partition '{slurm_partition}' does not have GPUs."
            )
            slurm_gres_gpu = ""

        slurm_nvme_gb = int(_get_remote_config(payload, "slurm_nvme_gb", 0) or 0)
        requested_scratch_environment = (
            str(
                _get_remote_config(payload, "slurm_scratch_environment", "auto")
                or "auto"
            )
            .strip()
            .lower()
        )
        if requested_scratch_environment not in {
            "auto",
            "tmpdir",
            "local_scratch",
            "shared",
        }:
            raise ValueError(
                "slurm_scratch_environment must be auto, tmpdir, local_scratch, or shared"
            )
        is_roihu = "roihu" in (target_host or "").lower()
        scratch_environment = (
            "tmpdir"
            if requested_scratch_environment == "auto" and is_roihu
            else (
                "local_scratch"
                if requested_scratch_environment == "auto"
                else requested_scratch_environment
            )
        )
        if is_roihu and slurm_nvme_gb > 0 and slurm_partition.lower() != "hugemem":
            await buffer.add_log(
                "Safety guard: Roihu normal CPU/GPU nodes expose $TMPDIR without an "
                "nvme GRES request; stripping slurm_nvme_gb."
            )
            slurm_nvme_gb = 0

        # NVMe boost for heavy DDPG jobs: D topology with s100+ servers and
        # high iteration counts accumulate large model snapshots that can
        # exceed the default 50GB NVMe allocation.
        pricing_model = str(payload.get("pricing_model", "")).strip().upper()
        topology = str(payload.get("topology", "")).strip().upper()
        server_count_val = int(payload.get("server_count", 0) or 0)
        iterations_val = int(payload.get("iterations", 0) or 0)
        if (
            pricing_model == "DDPG"
            and topology == "D"
            and server_count_val >= 100
            and iterations_val >= 60
            and slurm_nvme_gb < 100
            and not is_roihu
        ):
            old_nvme = slurm_nvme_gb
            slurm_nvme_gb = 100
            await buffer.add_log(
                f"NVMe boost: increased from {old_nvme}GB to {slurm_nvme_gb}GB "
                f"for heavy DDPG job (D topology, s{server_count_val}, it{iterations_val})"
            )
        slurm_cpus = int(_get_remote_config(payload, "slurm_cpus", 0) or 0)
        slurm_mem_mb = int(_get_remote_config(payload, "slurm_mem_mb", 0) or 0)
        slurm_use_local_scratch = bool(
            _get_remote_config(payload, "slurm_use_local_scratch", True)
        )
        scratch_shell_expression = {
            "tmpdir": "${TMPDIR:-}",
            "local_scratch": "${LOCAL_SCRATCH:-}",
            "shared": "",
        }[scratch_environment]
        scratch_label = {
            "tmpdir": "TMPDIR",
            "local_scratch": "LOCAL_SCRATCH",
            "shared": "shared storage",
        }[scratch_environment]
        use_sudo = _get_remote_config(payload, "use_sudo")
        if use_sudo is None:
            use_sudo = payload.get("use_sudo", True)
        legacy_sudo_secret_key = "sudo" + "_" + "password"
        if _get_remote_config(payload, legacy_sudo_secret_key):
            await buffer.add_log(
                "SECURITY ERROR: password-based sudo is not supported. "
                "Configure rootless Docker, docker-group access, passwordless sudo for the container runtime command, "
                "Apptainer, or a constrained SSH runner account."
            )
            await buffer.flush_final()
            await update_experiment_status(experiment_id, "failed")
            return

        if not target_host:
            await buffer.add_log("Error: target_host is required for remote execution")
            await buffer.flush_final()
            await update_experiment_status(experiment_id, "failed")
            return

        await buffer.add_log(
            f"Trace: Remote execution target_host={target_host}, user={_get_remote_config(payload, 'target_user')}"
        )
        await buffer.add_log(
            f"Target is Remote: {target_host} "
            f"(runtime={container_runtime}, scheduler={remote_scheduler}, detached_dispatch={detach_remote_dispatch})"
        )
        await buffer.add_log(
            f"Remote container image/source: {container_image or '(none)'}"
        )
        if container_runtime == "docker":
            await buffer.add_log(
                "Docker privilege mode: "
                + (
                    "passwordless sudo (-n)"
                    if use_sudo
                    else "rootless/docker-group/direct"
                )
            )
        else:
            await buffer.add_log("Apptainer runtime selected (sudo not required).")
        await buffer.add_log(
            f"Resource allocation: {mem_limit_mb}MB RAM, {cpu_limit} CPU cores, JVM heap {heap_size_mb}MB"
        )

        # Reuse SSH connections aggressively to reduce bastion handshake pressure.
        # Use /tmp explicitly to avoid macOS unix_listener socket path length limits (104 chars)
        ssh_control_path = os.path.join("/tmp", "ces-ssh-%C")
        ssh_common_opts = [
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=20",
            "-o",
            "ConnectionAttempts=3",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            "ServerAliveInterval=60",
            "-o",
            "ServerAliveCountMax=10",
            "-o",
            "ControlMaster=auto",
            "-o",
            "ControlPersist=120",
            "-o",
            f"ControlPath={ssh_control_path}",
        ]

        # ServerAliveInterval keeps long-running tail -f from dropping over ProxyJump
        use_bastion = str(bastion_host).strip().lower() not in {
            "",
            "none",
            "direct",
            "false",
            "0",
        }
        if use_ssh_config:
            ssh_prefix = ["ssh", *ssh_common_opts, target_host]
            target_ssh = target_host
            rsync_ssh = " ".join(shlex.quote(x) for x in ["ssh", *ssh_common_opts])
        elif use_bastion:
            proxy_jump = f"{bastion_user}@{bastion_host}:{bastion_port}"
            target_ssh = f"{target_user}@{target_host}"
            ssh_key_abs = os.path.expanduser(ssh_key_path)
            ssh_prefix = [
                "ssh",
                *ssh_common_opts,
                "-J",
                proxy_jump,
                "-i",
                ssh_key_abs,
                target_ssh,
            ]
            rsync_ssh = " ".join(
                shlex.quote(x)
                for x in ["ssh", *ssh_common_opts, "-J", proxy_jump, "-i", ssh_key_abs]
            )
        else:
            target_ssh = f"{target_user}@{target_host}"
            ssh_key_abs = os.path.expanduser(ssh_key_path)
            ssh_prefix = ["ssh", *ssh_common_opts, "-i", ssh_key_abs, target_ssh]
            rsync_ssh = " ".join(
                shlex.quote(x) for x in ["ssh", *ssh_common_opts, "-i", ssh_key_abs]
            )

        await buffer.add_log(
            f"SSH connection reuse enabled: ControlPath={ssh_control_path}"
        )

        def _is_transient_ssh_error(msg: str) -> bool:
            s = (msg or "").lower()
            return any(
                k in s
                for k in (
                    "connection closed by",
                    "kex_exchange_identification",
                    "connection reset by peer",
                    "broken pipe",
                    "connection timed out",
                    "operation timed out",
                    "resource temporarily unavailable",
                    "ssh_exchange_identification",
                    "undefined error: 0",
                    "banner exchange",
                    "connection closed by unknown port",
                )
            )

        async def _run_remote_cmd_with_retry(
            args: List[str],
            label: str,
            stdin_bytes: Optional[bytes] = None,
            attempts: int = 6,
        ):
            last_out = b""
            last_err = b""
            for attempt in range(1, attempts + 1):
                proc = await asyncio.create_subprocess_exec(
                    *args,
                    stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else None,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                out, err = await proc.communicate(input=stdin_bytes)
                last_out, last_err = out, err
                if proc.returncode == 0:
                    return proc.returncode, out, err
                err_msg = err.decode().strip() or out.decode().strip()
                if _is_transient_ssh_error(err_msg) and attempt < attempts:
                    backoff = min(30.0, float(2**attempt)) + random.uniform(0.0, 1.5)
                    await buffer.add_log(
                        f"Transient SSH error during {label} (attempt {attempt}/{attempts}): {err_msg}"
                    )
                    await asyncio.sleep(backoff)
                    continue
            return proc.returncode, last_out, last_err

        pricing_model_upper = str(payload.get("pricing_model", "")).strip().upper()
        is_learning_model = _is_learning_pricing_model(pricing_model_upper)
        remote_pretrained_path = None
        check_rc = 1
        nearby_legacy_candidates = []

        if not is_learning_model:
            ignored_fields = []
            for key in (
                "pretrained_model_path",
                "pretrained_model_remote_path",
                "resume_run_remote_path",
                "resume_run_local_path",
            ):
                if payload.get(key):
                    ignored_fields.append(key)
                    payload.pop(key, None)
            if ignored_fields:
                await buffer.add_log(
                    "Ignoring pretrained/resume model inputs for non-learning pricing model "
                    f"{pricing_model_upper or 'UNKNOWN'}: {', '.join(ignored_fields)}"
                )
        else:
            # Auto-inject remote pretrained model path if it exists for this configuration.
            topology = str(payload.get("topology", "C")).strip().upper()
            servers = int(payload.get("server_count", 20))
            devices = int(payload.get("device_count", 1000))

            # Look up the synced configuration by checkpoint metadata first.
            # Folder names are still useful as a legacy fallback, but the metadata
            # is the source of truth for matching a simulation config to a bundle.
            pretrained_base = get_remote_model_library_root()
            exact_key = _pretrained_config_key(payload)
            exact_path = f"{pretrained_base}/{exact_key}"
            prefix = f"t{topology}_s{servers}_d{devices}_"

            metadata_lookup = {
                "topology": topology,
                "server_count": servers,
                "device_count": devices,
                "heterogeneous": _payload_heterogeneous(payload),
                "load_pattern": str(payload.get("load_pattern", "steady")).strip()
                or "steady",
            }
            metadata_lookup_b64 = base64.b64encode(
                json.dumps(metadata_lookup, sort_keys=True).encode()
            ).decode()
            metadata_cmd = ssh_prefix + [
                "bash",
                "-lc",
                (
                    "python3 - <<'PY'\n"
                    "import base64, json\n"
                    "from pathlib import Path\n"
                    f"root = Path({exact_path!r}).parent\n"
                    f"wanted = json.loads(base64.b64decode({metadata_lookup_b64!r}).decode())\n"
                    "matches = []\n"
                    "for meta_path in sorted(root.glob('*/checkpoint/checkpoint_metadata.json')):\n"
                    "    try:\n"
                    "        meta = json.loads(meta_path.read_text(encoding='utf-8'))\n"
                    "    except Exception:\n"
                    "        continue\n"
                    "    if (\n"
                    "        str(meta.get('topology', '')).strip().upper() == wanted['topology']\n"
                    "        and int(meta.get('server_count', -1)) == wanted['server_count']\n"
                    "        and int(meta.get('device_count', -1)) == wanted['device_count']\n"
                    "        and bool(meta.get('heterogeneous', False)) == wanted['heterogeneous']\n"
                    "        and str(meta.get('load_pattern', '')).strip() == wanted['load_pattern']\n"
                    "    ):\n"
                    "        matches.append(str(meta_path.parent.parent))\n"
                    "print('\\n'.join(matches))\n"
                    "PY"
                ),
            ]
            metadata_rc, metadata_out, _ = await _run_remote_cmd_with_retry(
                metadata_cmd,
                "resolve pretrained model path from metadata",
                attempts=1,
            )

            metadata_matches = []
            if metadata_rc == 0:
                metadata_matches = [
                    line.strip()
                    for line in metadata_out.decode().splitlines()
                    if line.strip()
                ]

            if len(metadata_matches) == 1:
                remote_pretrained_path = metadata_matches[0]
                check_rc = 0
                await buffer.add_log(
                    f"Found pretrained models from checkpoint metadata for config {exact_key}: "
                    f"{remote_pretrained_path}"
                )
            elif len(metadata_matches) > 1:
                await buffer.add_log(
                    f"Ambiguous checkpoint metadata matches for config {exact_key}: "
                    f"{len(metadata_matches)} candidate bundles. Falling back to legacy path resolution."
                )
            else:
                exact_cmd = ssh_prefix + [
                    "bash",
                    "-lc",
                    (
                        f"if [ -d {shlex.quote(exact_path)} ]; then "
                        f'printf "%s\\n" {shlex.quote(exact_path)}; '
                        "fi"
                    ),
                ]
                exact_rc, exact_out, _ = await _run_remote_cmd_with_retry(
                    exact_cmd,
                    "resolve exact pretrained model path",
                    attempts=1,
                )
                if exact_rc == 0 and exact_out.strip():
                    remote_pretrained_path = exact_out.decode().strip()
                    check_rc = 0
                    await buffer.add_log(
                        f"Checkpoint metadata not found; using exact legacy config folder {remote_pretrained_path}"
                    )
                else:
                    find_cmd = ssh_prefix + [
                        "bash",
                        "-lc",
                        f'find {shlex.quote(pretrained_base)} -mindepth 1 -maxdepth 1 -type d -name "{prefix}*" | sort',
                    ]
                    find_rc, find_out, _ = await _run_remote_cmd_with_retry(
                        find_cmd,
                        "resolve compatible pretrained model paths",
                        attempts=1,
                    )
                    candidate_paths = []
                    if find_rc == 0:
                        candidate_paths = [
                            line.strip()
                            for line in find_out.decode().splitlines()
                            if line.strip()
                        ]
                        nearby_legacy_candidates = [
                            os.path.basename(path.rstrip("/"))
                            for path in candidate_paths
                        ]

                    if len(candidate_paths) > 0:
                        await buffer.add_log(
                            "No exact pretrained config folder matched the simulation config. "
                            f"Expected {exact_key}; nearby legacy candidates: {', '.join(nearby_legacy_candidates)}"
                        )

            auto_pretrained_requested = (
                not payload.get("pretrained_model_path")
                and not payload.get("pretrained_model_remote_path")
                and not payload.get("resume_run_remote_path")
                and not payload.get("resume_run_local_path")
            )

            if (
                auto_pretrained_requested
                and str(payload.get("execution_mode", "")).strip().lower() == "eval"
                and check_rc != 0
            ):
                nearby = (
                    f" Nearby candidates: {', '.join(nearby_legacy_candidates)}."
                    if nearby_legacy_candidates
                    else ""
                )
                await buffer.add_log(
                    "Error: no exact pretrained DDPG bundle found for eval-only run. "
                    f"Expected config key: {exact_key}.{nearby}"
                )
                await buffer.flush_final()
                raise Exception(
                    f"Missing exact pretrained DDPG bundle for eval-only run: {exact_key}.{nearby}"
                )

            if check_rc == 0 and auto_pretrained_requested:
                payload["pretrained_model_remote_path"] = remote_pretrained_path
                await buffer.add_log(
                    f"Auto-injecting remote pretrained model path: {remote_pretrained_path}"
                )

        # Descriptive naming + stable local paths for post-run sync
        path_info = _result_paths(repo_root, payload, experiment_id)
        desc_prefix = path_info["case_id"]
        out_eval_path = path_info["output_dir"]
        model_path = path_info["model_dir"]

        campaign_slug = _safe_path_component(
            payload.get("campaign_name") or "manual", max_len=96
        )
        experiment_slug = _safe_path_component(
            payload.get("experiment_name") or payload.get("experiment"), max_len=64
        )
        case_slug = _safe_path_component(
            payload.get("case_id") or desc_prefix, max_len=120
        )
        short_hash = experiment_id.split("-")[0]

        # For Docker: always use /tmp for the real runtime path to avoid permission
        # and daemon mount issues, but create a readable alias tree under remote_dir.
        # For Apptainer: remote_dir can be used directly since execution is user-space.
        if container_runtime == "docker":
            remote_base = f"{get_remote_job_root()}/{experiment_id}"
            remote_alias_root = ""
            remote_readable_alias = ""
            if remote_dir and remote_dir != "":
                await buffer.add_log(
                    f"Note: Using /tmp instead of {remote_dir} (Docker NFS mount workaround)"
                )
                remote_root = remote_dir.rstrip("/")
                remote_alias_root = f"{remote_root}/jobs/by_id"
                remote_readable_alias = f"{remote_root}/jobs/{experiment_slug}/{campaign_slug}/{case_slug}/run_{short_hash}"
        else:
            remote_root = (remote_dir or get_remote_job_root()).rstrip("/")
            remote_base = f"{remote_root}/jobs/{experiment_slug}/{campaign_slug}/{case_slug}/run_{short_hash}"
            remote_alias_root = f"{remote_root}/jobs/by_id"
            remote_readable_alias = ""

        remote_output_parent = f"{remote_base}/output"
        resolved_apptainer_artifact: Optional[ApptainerArtifact] = None
        if container_runtime == "apptainer":
            resolved_apptainer_artifact = resolve_apptainer_artifact(
                remote_root=remote_root,
                source=container_image,
                requested_sif_path=apptainer_sif_path,
                expected_sif_sha256=apptainer_sif_sha256,
                artifact_cache_dir=runtime_artifact_cache_dir,
                apptainer_cache_dir=apptainer_cache_dir,
                apptainer_tmp_dir=apptainer_tmp_dir,
                authfile=apptainer_authfile,
                allow_mutable_source=runtime_artifact_allow_mutable,
            )
            apptainer_sif_path = resolved_apptainer_artifact.sif_path
            apptainer_cache_dir = resolved_apptainer_artifact.apptainer_cache_dir
            apptainer_tmp_dir = resolved_apptainer_artifact.apptainer_tmp_dir
            container_image = resolved_apptainer_artifact.source
            payload["container_image"] = container_image
            payload["apptainer_sif_path"] = apptainer_sif_path
            payload["runtime_artifact_cache_dir"] = (
                resolved_apptainer_artifact.artifact_cache_dir
            )
            if resolved_apptainer_artifact.expected_sif_sha256:
                payload["apptainer_sif_sha256"] = (
                    resolved_apptainer_artifact.expected_sif_sha256
                )
            if (
                publication_required
                and not resolved_apptainer_artifact.expected_sif_sha256
            ):
                raise RuntimeArtifactError(
                    "publication Apptainer runs require apptainer_sif_sha256"
                )
            await buffer.add_log(
                "Resolved shared Apptainer artifact: "
                f"{resolved_apptainer_artifact.artifact_key} -> {apptainer_sif_path}"
            )

        # Mount the remote pretrained folder directly if provided to avoid copying/rsync disk space issues
        pretrained_model_remote_path = payload.get("pretrained_model_remote_path")
        resume_run_remote_path = payload.get("resume_run_remote_path")
        resume_run_local_path = payload.get("resume_run_local_path")
        pretrained_model_path = payload.get("pretrained_model_path")
        if (
            pretrained_model_remote_path
            and not resume_run_remote_path
            and not resume_run_local_path
            and not pretrained_model_path
        ):
            remote_model_parent = pretrained_model_remote_path
        else:
            remote_model_parent = f"{remote_base}/models"

        # For eval-only DDPG runs that mount a remote pretrained bundle directly,
        # fail before container start if the target host does not actually have
        # that bundle or if it lacks actor.zip.
        if (
            str(payload.get("pricing_model", "")).strip().upper() == "DDPG"
            and str(payload.get("execution_mode", "")).strip().lower() == "eval"
            and pretrained_model_remote_path
            and not resume_run_remote_path
            and not resume_run_local_path
            and not pretrained_model_path
        ):
            verify_pretrained_cmd = (
                "set -euo pipefail; "
                f"MODEL_DIR={shlex.quote(remote_model_parent)}; "
                'if [ ! -d "$MODEL_DIR" ]; then echo "missing-dir:$MODEL_DIR"; exit 41; fi; '
                'ACTOR=$(find "$MODEL_DIR" -name actor.zip -print -quit || true); '
                'if [ -z "$ACTOR" ]; then echo "missing-actor:$MODEL_DIR"; exit 42; fi; '
                'printf "%s\\n" "$ACTOR"'
            )
            verify_rc, verify_out, verify_err = await _run_remote_cmd_with_retry(
                ssh_prefix + ["bash", "-lc", verify_pretrained_cmd],
                "remote pretrained bundle verification",
                attempts=1,
            )
            if verify_rc != 0:
                err_msg = verify_err.decode().strip() or verify_out.decode().strip()
                await buffer.add_log(
                    "Error: target host does not have a usable pretrained DDPG bundle for eval-only run. "
                    f"host={target_host} path={remote_model_parent} detail={err_msg}"
                )
                if remote_model_parent.startswith("/tmp/"):
                    await buffer.add_log(
                        "Note: the configured pretrained path is under /tmp, which is host-local. "
                        "A bundle synced to one GPU node will not be visible on another node."
                    )
                await buffer.flush_final()
                raise Exception(
                    f"Remote pretrained verification failed on host {target_host}: {err_msg}"
                )
            await buffer.add_log(
                f"Verified remote pretrained actor on host {target_host}: {verify_out.decode().strip()}"
            )

        await buffer.add_log("Verification: Creating remote directories...")
        mkdir_rc, stdout, stderr = await _run_remote_cmd_with_retry(
            ssh_prefix + [f"mkdir -p {remote_output_parent} {remote_model_parent}"],
            "remote mkdir",
        )
        if mkdir_rc != 0:
            err_msg = stderr.decode().strip() or stdout.decode().strip()
            await buffer.add_log(f"Error creating remote directories: {err_msg}")
            await buffer.flush_final()
            raise Exception(f"Remote mkdir failed: {err_msg}")

        # Create compact by-id aliases and, for Docker targets, a readable
        # experiment/campaign/case alias that points to the real /tmp runtime dir.
        if remote_alias_root:
            short_hash = experiment_id.split("-")[0]
            alias_dir = remote_alias_root
            alias_path_full = f"{alias_dir}/{experiment_id}"
            alias_path_short = f"{alias_dir}/{short_hash}"
            alias_parts = [f"mkdir -p {alias_dir}"]
            if remote_readable_alias:
                readable_parent = os.path.dirname(remote_readable_alias)
                alias_parts.append(f"mkdir -p {readable_parent}")
                alias_parts.append(f"ln -sfn {remote_base} {remote_readable_alias}")
            alias_parts.append(f"ln -sfn {remote_base} {alias_path_full}")
            alias_parts.append(f"ln -sfn {remote_base} {alias_path_short}")
            alias_cmd = " && ".join(alias_parts)
            alias_rc, alias_out, alias_err = await _run_remote_cmd_with_retry(
                ssh_prefix + ["bash", "-lc", alias_cmd],
                "remote alias creation",
                attempts=2,
            )
            if alias_rc == 0:
                if remote_readable_alias:
                    await buffer.add_log(
                        "Remote aliases created: "
                        f"{remote_readable_alias}, {alias_path_full}, {alias_path_short} -> {remote_base}"
                    )
                else:
                    await buffer.add_log(
                        f"Remote aliases created: {alias_path_full}, {alias_path_short} -> {remote_base}"
                    )
            else:
                err_msg = alias_err.decode().strip() or alias_out.decode().strip()
                await buffer.add_log(f"Warning: could not create alias path: {err_msg}")

        # Optional: preload pretrained DDPG model checkpoints.
        # Preference order:
        # 0) remote full run path (resume_run_remote_path) copied remote->remote
        # 1) local full run path (resume_run_local_path) synced local->remote
        # 2) local path (pretrained_model_path) synced to remote via rsync
        # 3) remote path (pretrained_model_remote_path) copied remote->remote
        resume_run_remote_path = payload.get("resume_run_remote_path")
        resume_run_local_path = payload.get("resume_run_local_path")
        pretrained_model_path = payload.get("pretrained_model_path")
        pretrained_model_remote_path = payload.get("pretrained_model_remote_path")
        did_sync_pretrained = False
        resume_start_round_env = str(
            payload.get("CES_RESUME_START_ROUND")
            or payload.get("EISIM_RESUME_START_ROUND")
            or payload.get("resume_start_round")
            or "1"
        )

        async def _refresh_resume_start_round_from_remote_outputs() -> None:
            nonlocal resume_start_round_env
            detect_cmd = (
                "set -euo pipefail; "
                f"OUT={shlex.quote(remote_output_parent)}; "
                'if [ ! -d "$OUT" ]; then echo 0; exit 0; fi; '
                'mapfile -t ROUNDS < <(find "$OUT" -type f -name Sequential_simulation.csv '
                "| sed -n 's#.*train_round_\\([0-9][0-9][0-9]\\)/.*#\\1#p' "
                "| sort -n | uniq); "
                "EXPECTED=1; "
                'for R in "${ROUNDS[@]}"; do '
                "  N=$((10#$R)); "
                '  if [ "$N" -eq "$EXPECTED" ]; then EXPECTED=$((EXPECTED+1)); '
                '  elif [ "$N" -gt "$EXPECTED" ]; then break; '
                "  fi; "
                "done; "
                "echo $((EXPECTED-1))"
            )
            det_rc, det_out, det_err = await _run_remote_cmd_with_retry(
                ssh_prefix + ["bash", "-lc", detect_cmd],
                "remote resume round detection",
                attempts=2,
            )
            if det_rc != 0:
                err_msg = det_err.decode().strip() or det_out.decode().strip()
                await buffer.add_log(
                    f"Warning: could not detect completed resume rounds: {err_msg}"
                )
                return
            raw = det_out.decode().strip()
            if not raw:
                return
            try:
                max_completed_round = int(raw)
            except ValueError:
                await buffer.add_log(
                    f"Warning: unexpected resume round detection output: {raw!r}"
                )
                return
            if max_completed_round > 0:
                resume_start_round_env = str(max_completed_round + 1)
                await buffer.add_log(
                    f"Resume guard: highest completed round={max_completed_round}; "
                    f"CES_RESUME_START_ROUND={resume_start_round_env}"
                )

        async def _normalize_pretrained_aliases() -> None:
            # Build compatibility aliases: dcN -> server-(N-1), server-default-(N-1)
            # so both old and new naming conventions resolve.
            normalize_script = r"""#!/usr/bin/env bash
set -euo pipefail
ROOT="$1"
if [ ! -d "$ROOT" ]; then
  exit 0
fi
mapfile -d '' SCENARIO_DIRS < <(find "$ROOT" -mindepth 1 -maxdepth 1 -type d -name 'scenario_*' -print0 | sort -z)
if [ "${#SCENARIO_DIRS[@]}" -eq 0 ]; then
  SCENARIO_DIRS=("$ROOT")
fi
for SC in "${SCENARIO_DIRS[@]}"; do
  mapfile -d '' SUBDIRS < <(find "$SC" -mindepth 1 -maxdepth 1 -type d -print0 | sort -z)
  if [ "${#SUBDIRS[@]}" -eq 0 ]; then
    continue
  fi
  for D in "${SUBDIRS[@]}"; do
    B="$(basename "$D")"
    if [[ "$B" =~ ^dc([0-9]+)$ ]]; then
      IDX=$((BASH_REMATCH[1]-1))
      if [ "$IDX" -ge 0 ]; then
        for A in "server-$IDX" "server-default-$IDX"; do
          T="$SC/$A"
          if [ ! -e "$T" ]; then
            ln -s "$B" "$T" 2>/dev/null || true
          fi
        done
      fi
    fi
  done
  if [ "${#SUBDIRS[@]}" -eq 1 ]; then
    OB="$(basename "${SUBDIRS[0]}")"
    for A in "server-0" "server-default-0"; do
      T="$SC/$A"
      if [ ! -e "$T" ]; then
        ln -s "$OB" "$T" 2>/dev/null || true
      fi
    done
  fi
done
"""
            normalize_proc = await asyncio.create_subprocess_exec(
                *ssh_prefix,
                "bash",
                "-s",
                remote_model_parent,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            normalize_proc.stdin.write(normalize_script.encode())
            normalize_proc.stdin.close()
            norm_out, norm_err = await normalize_proc.communicate()
            if normalize_proc.returncode != 0:
                err_msg = norm_err.decode().strip() or norm_out.decode().strip()
                await buffer.add_log(
                    f"Warning: pretrained alias normalization failed: {err_msg}"
                )
            else:
                await buffer.add_log(
                    "Pretrained model sync complete (with server-name compatibility aliases)."
                )

        if resume_run_remote_path:
            remote_src = os.path.expanduser(str(resume_run_remote_path)).rstrip("/")
            await buffer.add_log(
                f"Syncing full resume run state from remote path: {remote_src}"
            )
            copy_cmd = (
                "set -euo pipefail; "
                f"SRC={shlex.quote(remote_src)}; "
                f"DST_OUT={shlex.quote(remote_output_parent)}; "
                f"DST_MODELS={shlex.quote(remote_model_parent)}; "
                'if [ ! -d "$SRC" ]; then echo "missing-run:$SRC"; exit 44; fi; '
                'if [ -d "$SRC/output" ]; then mkdir -p "$DST_OUT"; rsync -a "$SRC/output/" "$DST_OUT/"; fi; '
                'if [ -d "$SRC/models" ]; then mkdir -p "$DST_MODELS"; rsync -a "$SRC/models/" "$DST_MODELS/"; else echo "missing-models:$SRC/models"; exit 45; fi; '
                'find "$DST_MODELS" -name actor.zip -print -quit | grep -q . || { echo "no-actor-in-resumed-models"; exit 46; }'
            )
            cp_rc, cp_out, cp_err = await _run_remote_cmd_with_retry(
                ssh_prefix + ["bash", "-lc", copy_cmd],
                "remote full-run resume copy",
                attempts=2,
            )
            if cp_rc != 0:
                err_msg = cp_err.decode().strip() or cp_out.decode().strip()
                await buffer.add_log(
                    f"Error syncing remote full resume run state: {err_msg}"
                )
                raise Exception(f"Failed syncing full resume run state: {err_msg}")
            did_sync_pretrained = True
            await _refresh_resume_start_round_from_remote_outputs()

        if (not did_sync_pretrained) and resume_run_local_path:
            local_src = os.path.expanduser(str(resume_run_local_path)).rstrip("/")
            local_output_src = os.path.join(local_src, "output")
            local_models_src = os.path.join(local_src, "models")
            await buffer.add_log(
                f"Syncing full resume run state from local path: {local_src}"
            )

            if not os.path.isdir(local_src):
                await buffer.add_log(
                    f"Warning: resume_run_local_path not found locally: {local_src}"
                )
            elif not os.path.isdir(local_models_src):
                raise Exception(
                    f"resume_run_local_path missing models dir: {local_models_src}"
                )
            else:
                models_sync_cmd = [
                    "rsync",
                    "-avz",
                    "-e",
                    rsync_ssh,
                    f"{local_models_src}/",
                    f"{target_ssh}:{remote_model_parent}/",
                ]
                models_sync_proc = await asyncio.create_subprocess_exec(
                    *models_sync_cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                models_out, models_err = await models_sync_proc.communicate()
                if models_sync_proc.returncode != 0:
                    err_msg = models_err.decode().strip() or models_out.decode().strip()
                    await buffer.add_log(
                        f"Error syncing local resume models: {err_msg}"
                    )
                    raise Exception(f"Failed syncing local resume models: {err_msg}")

                if os.path.isdir(local_output_src):
                    output_sync_cmd = [
                        "rsync",
                        "-avz",
                        "-e",
                        rsync_ssh,
                        f"{local_output_src}/",
                        f"{target_ssh}:{remote_output_parent}/",
                    ]
                    output_sync_proc = await asyncio.create_subprocess_exec(
                        *output_sync_cmd,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    out_out, out_err = await output_sync_proc.communicate()
                    if output_sync_proc.returncode != 0:
                        err_msg = out_err.decode().strip() or out_out.decode().strip()
                        await buffer.add_log(
                            f"Error syncing local resume outputs: {err_msg}"
                        )
                        raise Exception(
                            f"Failed syncing local resume outputs: {err_msg}"
                        )
                else:
                    await buffer.add_log(
                        f"Warning: local resume output dir not found (round skipping may be limited): {local_output_src}"
                    )
                did_sync_pretrained = True
                await _refresh_resume_start_round_from_remote_outputs()

        if (not did_sync_pretrained) and pretrained_model_path:
            pretrained_model_path = os.path.expanduser(str(pretrained_model_path))
            if os.path.exists(pretrained_model_path):
                await buffer.add_log(
                    f"Syncing pretrained models from local path: {pretrained_model_path}"
                )
                path_basename = os.path.basename(pretrained_model_path.rstrip("/"))

                if path_basename.startswith("scenario_"):
                    remote_pretrained_dir = f"{remote_model_parent}/{path_basename}"
                    mk_pretrained_dir = await asyncio.create_subprocess_exec(
                        *ssh_prefix,
                        f"mkdir -p {remote_pretrained_dir}",
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    mk_out, mk_err = await mk_pretrained_dir.communicate()
                    if mk_pretrained_dir.returncode != 0:
                        err_msg = mk_err.decode().strip() or mk_out.decode().strip()
                        await buffer.add_log(
                            f"Error preparing remote pretrained dir: {err_msg}"
                        )
                        raise Exception(
                            f"Failed creating pretrained model dir: {err_msg}"
                        )

                    pretrained_sync_cmd = [
                        "rsync",
                        "-avz",
                        "-e",
                        rsync_ssh,
                        f"{pretrained_model_path}/",
                        f"{target_ssh}:{remote_pretrained_dir}/",
                    ]
                else:
                    pretrained_sync_cmd = [
                        "rsync",
                        "-avz",
                        "-e",
                        rsync_ssh,
                        f"{pretrained_model_path}/",
                        f"{target_ssh}:{remote_model_parent}/",
                    ]

                pretrained_sync_proc = await asyncio.create_subprocess_exec(
                    *pretrained_sync_cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                pre_out, pre_err = await pretrained_sync_proc.communicate()
                if pretrained_sync_proc.returncode != 0:
                    err_msg = pre_err.decode().strip() or pre_out.decode().strip()
                    await buffer.add_log(f"Error syncing pretrained models: {err_msg}")
                    raise Exception(f"Failed syncing pretrained models: {err_msg}")
                did_sync_pretrained = True
            else:
                await buffer.add_log(
                    f"Warning: pretrained_model_path not found locally: {pretrained_model_path}"
                )

        if did_sync_pretrained:
            await _normalize_pretrained_aliases()

        # Archive the same resolved JSON passed to the simulation container.
        config_json_for_java = payload.get("CES_CONFIG_JSON") or json.dumps(payload)
        config_b64_for_runtime = base64.b64encode(
            config_json_for_java.encode()
        ).decode()
        config_file_remote = f"{remote_base}/config.json"
        entrypoint_file_remote = f"{remote_root}/docker/entrypoint.py"
        local_entrypoint_file = os.path.join(repo_root, "docker", "entrypoint.py")
        script_file_remote = f"{remote_base}/run_{experiment_id}.sh"
        sbatch_file_remote = f"{remote_base}/sbatch_{experiment_id}.sh"
        log_file = f"{remote_base}/runtime_{experiment_id}.log"
        slurm_out_file = f"{remote_base}/slurm_{experiment_id}.out"
        slurm_err_file = f"{remote_base}/slurm_{experiment_id}.err"
        runtime_artifact_receipt = f"{remote_output_parent}/runtime_artifact.json"
        tmux_session = f"ces_{experiment_id}_{int(time.time())}"

        await buffer.add_log("Uploading config to remote...")
        cfg_rc, stdout, stderr = await _run_remote_cmd_with_retry(
            ssh_prefix + [f"cat > {shlex.quote(config_file_remote)}"],
            "remote config upload",
            stdin_bytes=config_json_for_java.encode("utf-8"),
        )
        if cfg_rc != 0:
            err_msg = stderr.decode().strip() or stdout.decode().strip()
            await buffer.add_log(f"Error writing config to remote: {err_msg}")
            await buffer.flush_final()
            raise Exception(f"Failed to write config: {err_msg}")

        # Upload the local repo entrypoint so container runs always use the latest
        # resume/storage fixes, independent of how/when the image was built.
        if os.path.exists(local_entrypoint_file):
            ep_parent_remote = os.path.dirname(entrypoint_file_remote)
            mk_ep_rc, mk_ep_out, mk_ep_err = await _run_remote_cmd_with_retry(
                ssh_prefix
                + ["bash", "-lc", f"mkdir -p {shlex.quote(ep_parent_remote)}"],
                "remote entrypoint dir mkdir",
            )
            if mk_ep_rc != 0:
                err_msg = mk_ep_err.decode().strip() or mk_ep_out.decode().strip()
                await buffer.add_log(
                    f"Warning: failed to prepare remote entrypoint directory ({ep_parent_remote}): {err_msg}"
                )
            else:
                try:
                    with open(local_entrypoint_file, "rb") as epf:
                        entrypoint_b64 = base64.b64encode(epf.read())
                    ep_rc, ep_out, ep_err = await _run_remote_cmd_with_retry(
                        ssh_prefix
                        + [
                            "bash",
                            "-c",
                            f"base64 -d > {entrypoint_file_remote} && chmod 0644 {entrypoint_file_remote}",
                        ],
                        "remote entrypoint upload",
                        stdin_bytes=entrypoint_b64,
                    )
                    if ep_rc == 0:
                        await buffer.add_log(
                            f"Entrypoint override uploaded: {entrypoint_file_remote}"
                        )
                    else:
                        err_msg = ep_err.decode().strip() or ep_out.decode().strip()
                        await buffer.add_log(
                            f"Warning: failed to upload remote entrypoint override: {err_msg}"
                        )
                except Exception as ep_exc:
                    await buffer.add_log(
                        f"Warning: local entrypoint read/upload failed: {ep_exc}"
                    )
        else:
            await buffer.add_log(
                f"Warning: local entrypoint not found at {local_entrypoint_file}; image default will be used."
            )

        # Persist run metadata next to runtime artifacts for easier post-hoc analysis.
        run_meta = {
            "experiment_id": experiment_id,
            "campaign_name": payload.get("campaign_name"),
            "experiment_name": payload.get("experiment_name")
            or payload.get("experiment"),
            "case_id": payload.get("case_id"),
            "pricing_model": payload.get("pricing_model"),
            "topology": payload.get("topology"),
            "server_count": payload.get("server_count"),
            "device_count": payload.get("device_count"),
            "heterogeneous": payload.get("heterogeneous"),
            "load_pattern": payload.get("load_pattern"),
            "duration": payload.get("duration"),
            "iterations": payload.get("iterations"),
            "execution_mode": payload.get("execution_mode"),
            "seed": payload.get("seed"),
            "target_name": payload.get("target_name"),
            "remote_base": remote_base,
            "remote_readable_alias": remote_readable_alias,
            "resume_start_round": resume_start_round_env,
        }
        run_meta_b64 = base64.b64encode(
            json.dumps(run_meta, sort_keys=True).encode()
        ).decode()
        meta_file_remote = f"{remote_base}/run_metadata.json"
        meta_rc, meta_out, meta_err = await _run_remote_cmd_with_retry(
            ssh_prefix + ["bash", "-c", f"base64 -d > {meta_file_remote}"],
            "remote metadata upload",
            stdin_bytes=run_meta_b64.encode(),
            attempts=2,
        )
        if meta_rc != 0:
            err_msg = meta_err.decode().strip() or meta_out.decode().strip()
            await buffer.add_log(f"Warning: failed to write run metadata: {err_msg}")

        # Build remote runtime command
        sudo_pfx = "sudo -n " if use_sudo else ""

        # Script: write start marker immediately, run runtime, append exit code
        if container_runtime == "docker":
            docker_volume_flags = _docker_volume_flags(
                remote_output_parent,
                remote_model_parent,
            )
            container_data_root = get_container_data_root()
            docker_artifact_script = build_remote_docker_ensure_script(
                docker_command=f"{sudo_pfx}docker",
                image_reference=str(docker_image),
                receipt_path=runtime_artifact_receipt,
            )
            run_script = f"""#!/bin/bash
set -euo pipefail
LOG="{log_file}"

# Error handler for critical failures
trap 'echo "CES_REMOTE_SCRIPT_ERROR: line $LINENO" >> "$LOG"' ERR

echo "CES_REMOTE_START" | tee "$LOG"

# Pre-flight checks
if ! {sudo_pfx}docker --version >/dev/null 2>&1; then
    echo "ERROR: Docker not found or non-interactive runtime privilege failed. Configure rootless Docker, docker group access, passwordless sudo for docker, Apptainer, or a constrained SSH runner account." | tee -a "$LOG"
    exit 1
fi

{docker_artifact_script}

echo "Verifying mount directories..." | tee -a "$LOG"
for d in "{remote_output_parent}" "{remote_model_parent}"; do
    if [ ! -d "$d" ]; then
        echo "ERROR: Directory $d does not exist" | tee -a "$LOG"
        exit 1
    fi
done

# Memory check for remote target (as per user request)
echo "Checking remote host memory..." | tee -a "$LOG"
REQ_MB={mem_limit_mb}
REQ_KB=$(( (REQ_MB + 512) * 1024 ))
while true; do
    AVAIL_KB=$(awk '/MemAvailable/ {{print $2}}' /proc/meminfo 2>/dev/null || echo 9999999)
    if [ "$AVAIL_KB" -ge "$REQ_KB" ]; then
        break
    fi
    echo "RESOURCE DELAY: Host is low on memory. Available=$((AVAIL_KB/1024))MB, Required=$((REQ_KB/1024))MB. Waiting..." | tee -a "$LOG"
    sleep 30
done

echo "Starting Docker container..." | tee -a "$LOG"
set +e
CONFIG_JSON=$(base64 -d <<'CES_B64_EOF'
{config_b64_for_runtime}
CES_B64_EOF
)
{sudo_pfx}docker run --rm --name ces_{experiment_id} \\
  --memory={mem_limit_mb}m --cpus={cpu_limit} \\
  -e "JAVA_OPTS={java_opts}" \\
  -e "CES_CONTAINER_DATA_ROOT={container_data_root}" \\
  -e "CES_CONFIG_JSON=$CONFIG_JSON" \\
  -e "CES_KEEP_ALL_OUTPUTS=${{CES_KEEP_ALL_OUTPUTS:-1}}" \\
{docker_volume_flags}
  "$CES_DOCKER_IMAGE" 2>&1 | tee -a "$LOG"

EXIT=${{PIPESTATUS[0]}}
set -e
echo "CES_FINISHED_$EXIT" >> "$LOG"
exit $EXIT
"""
        else:
            if resolved_apptainer_artifact is None:
                raise RuntimeArtifactError(
                    "Apptainer artifact was not resolved before script generation"
                )
            appt_cmd_quoted = str(apptainer_executable or "").replace('"', '\\"')
            apptainer_bind_flags = _apptainer_bind_flags(
                '"$RUNTIME_OUTPUT_PARENT"',
                '"$RUNTIME_MODEL_PARENT"',
            )
            container_data_root = get_container_data_root()
            apptainer_artifact_script = build_apptainer_ensure_script(
                resolved_apptainer_artifact,
                receipt_path=runtime_artifact_receipt,
            )

            run_script = f"""#!/bin/bash
set -euo pipefail
LOG="{log_file}"
trap 'echo "CES_REMOTE_SCRIPT_ERROR: line $LINENO" >> "$LOG"' ERR

echo "CES_REMOTE_START" | tee "$LOG"

APPTAINER_CMD="{appt_cmd_quoted}"
if [ -n "$APPTAINER_CMD" ] && ! command -v "$APPTAINER_CMD" >/dev/null 2>&1; then
    echo "WARNING: configured runtime '$APPTAINER_CMD' not found in PATH; falling back to auto-detect" | tee -a "$LOG"
    APPTAINER_CMD=""
fi

if [ -z "$APPTAINER_CMD" ]; then
    for c in apptainer singularity appcontainer; do
        if command -v "$c" >/dev/null 2>&1; then
            APPTAINER_CMD="$c"
            break
        fi
    done
fi

if [ -z "$APPTAINER_CMD" ]; then
    echo "ERROR: no apptainer-compatible runtime found (tried: apptainer, singularity, appcontainer)" | tee -a "$LOG"
    exit 1
fi

if ! "$APPTAINER_CMD" --version >/dev/null 2>&1; then
    # Try one fallback pass in case configured binary exists but is not executable here.
    for c in apptainer singularity appcontainer; do
        if [ "$c" != "$APPTAINER_CMD" ] && command -v "$c" >/dev/null 2>&1 && "$c" --version >/dev/null 2>&1; then
            echo "WARNING: runtime '$APPTAINER_CMD' is not executable; switching to '$c'" | tee -a "$LOG"
            APPTAINER_CMD="$c"
            break
        fi
    done
fi

if ! "$APPTAINER_CMD" --version >/dev/null 2>&1; then
    echo "ERROR: runtime command '$APPTAINER_CMD' is not executable" | tee -a "$LOG"
    exit 1
fi
echo "Using runtime command: $APPTAINER_CMD" | tee -a "$LOG"

echo "Verifying mount directories..." | tee -a "$LOG"
for d in "{remote_output_parent}" "{remote_model_parent}"; do
    if [ ! -d "$d" ]; then
        echo "ERROR: Directory $d does not exist" | tee -a "$LOG"
        exit 1
    fi
done

unset APPTAINER_BIND
unset APPTAINER_BINDPATH
unset SINGULARITY_BIND
unset SINGULARITY_BINDPATH

{apptainer_artifact_script}
SIF_PATH="$CES_SIF_PATH"

echo "Checking remote host memory..." | tee -a "$LOG"
REQ_MB={mem_limit_mb}
REQ_KB=$(( (REQ_MB + 512) * 1024 ))
while true; do
    AVAIL_KB=$(awk '/MemAvailable/ {{print $2}}' /proc/meminfo 2>/dev/null || echo 9999999)
    if [ "$AVAIL_KB" -ge "$REQ_KB" ]; then
        break
    fi
    echo "RESOURCE DELAY: Host is low on memory. Available=$((AVAIL_KB/1024))MB, Required=$((REQ_KB/1024))MB. Waiting..." | tee -a "$LOG"
    sleep 30
done

APPTAINER_GPU_FLAG=""
if "$APPTAINER_CMD" help exec 2>/dev/null | grep -q -- '--nv'; then
    APPTAINER_GPU_FLAG="--nv"
    echo "Enabling GPU passthrough flag: --nv" | tee -a "$LOG"
elif "$APPTAINER_CMD" help exec 2>/dev/null | grep -q -- '--nvccli'; then
    APPTAINER_GPU_FLAG="--nvccli"
    echo "Enabling GPU passthrough flag: --nvccli" | tee -a "$LOG"
else
    echo "WARNING: runtime '$APPTAINER_CMD' does not advertise --nv/--nvccli support; CUDA libs may be unavailable" | tee -a "$LOG"
fi

# Some HPC environments expose libcuda via --nv but not libcudart.so.11.0.
# Detect host cudart and bind its directory into container as a fallback.
HOST_CUDART=""
HOST_CUDART=$(ldconfig -p 2>/dev/null | awk '/libcudart\\.so\\.11\\.0/{{print $NF; exit}}')
if [ -z "$HOST_CUDART" ]; then
    for d in /usr/local/cuda/lib64 /usr/lib64 /usr/lib/x86_64-linux-gnu /appl /opt; do
        if [ -d "$d" ]; then
            CAND=$(find "$d" -maxdepth 5 -type f -name 'libcudart.so.11.0' 2>/dev/null | head -n1 || true)
            if [ -n "$CAND" ]; then
                HOST_CUDART="$CAND"
                break
            fi
        fi
    done
fi

APPTAINER_GPU_ARGS=()
if [ -n "$APPTAINER_GPU_FLAG" ]; then
    APPTAINER_GPU_ARGS+=("$APPTAINER_GPU_FLAG")
fi

ENTRYPOINT_BIND_ARGS=()
if [ -f "{entrypoint_file_remote}" ]; then
    ENTRYPOINT_BIND_ARGS+=(--bind "{entrypoint_file_remote}:/app/entrypoint.py")
    echo "Using repo entrypoint override: {entrypoint_file_remote}" | tee -a "$LOG"
else
    echo "WARNING: repo entrypoint override not found at {entrypoint_file_remote}; using image default" | tee -a "$LOG"
fi

# Build LD_LIBRARY_PATH for inside the container.
# Must include: container-bundled CUDA libs, --nv injected libs, and host cudart fallback.
CONTAINER_LD_PATH="/usr/local/cuda/lib64:/usr/local/cuda/targets/x86_64-linux/lib:/.singularity.d/libs"

APPTAINER_BIND_ARGS=()
if [ -n "$HOST_CUDART" ]; then
    HOST_CUDART_DIR="$(dirname "$HOST_CUDART")"
    APPTAINER_BIND_ARGS+=(--bind "$HOST_CUDART_DIR:/tmp/host_cuda_libs")
    CONTAINER_LD_PATH="${{CONTAINER_LD_PATH}}:/tmp/host_cuda_libs"
    echo "Bound host CUDA runtime dir: $HOST_CUDART_DIR -> /tmp/host_cuda_libs" | tee -a "$LOG"
else
    echo "WARNING: could not locate host libcudart.so.11.0; relying on container-bundled CUDA libs." | tee -a "$LOG"
fi

# Resolve GPU device visibility from Slurm allocation or host env.
RESOLVED_NVIDIA_VISIBLE="${{NVIDIA_VISIBLE_DEVICES:-all}}"
RESOLVED_CUDA_VISIBLE="${{CUDA_VISIBLE_DEVICES:-${{SLURM_JOB_GPUS:-${{GPU_DEVICE_ORDINAL:-all}}}}}}"

# Capture the target-specific scratch directory before --cleanenv strips it.
# Roihu exposes ordinary node-local storage through TMPDIR; Puhti/Mahti used
# LOCAL_SCRATCH after an explicit NVMe GRES reservation.
SCRATCH="{scratch_shell_expression}"
JAVACPP_OPTS=""
USE_LOCAL_SCRATCH_IO=0
SCRATCH_SYNC_DONE=0
HOST_OUTPUT_PARENT="{remote_output_parent}"
HOST_MODEL_PARENT="{remote_model_parent}"
RUNTIME_OUTPUT_PARENT="$HOST_OUTPUT_PARENT"
RUNTIME_MODEL_PARENT="$HOST_MODEL_PARENT"
if [ -n "$SCRATCH" ] && [ -d "$SCRATCH" ]; then
    JAVACPP_CACHE="$SCRATCH/javacpp_cache"
    JAVA_TMPDIR="$SCRATCH/java_tmp"
    mkdir -p "$JAVACPP_CACHE" "$JAVA_TMPDIR"
    JAVACPP_OPTS="-Djava.io.tmpdir=$JAVA_TMPDIR -Dorg.bytedeco.javacpp.cachedir=$JAVACPP_CACHE"
    APPTAINER_BIND_ARGS+=(--bind "$SCRATCH:$SCRATCH")
    echo "Using {scratch_label} for JavaCPP cache: $JAVACPP_CACHE" | tee -a "$LOG"
    echo "java.io.tmpdir=$JAVA_TMPDIR" | tee -a "$LOG"
    if [ "{'1' if slurm_use_local_scratch else '0'}" = "1" ]; then
        USE_LOCAL_SCRATCH_IO=1
        RUNTIME_ROOT="$SCRATCH/eisim_${{SLURM_JOB_ID:-manual}}_{experiment_id}"
        RUNTIME_OUTPUT_PARENT="$RUNTIME_ROOT/output"
        RUNTIME_MODEL_PARENT="$RUNTIME_ROOT/models"
        mkdir -p "$RUNTIME_OUTPUT_PARENT" "$RUNTIME_MODEL_PARENT"
        echo "Using {scratch_label} for CES output/models: $RUNTIME_ROOT" | tee -a "$LOG"
        echo "Staging existing output/models from Lustre to local scratch..." | tee -a "$LOG"
        rsync -a "$HOST_OUTPUT_PARENT/" "$RUNTIME_OUTPUT_PARENT/" 2>&1 | tee -a "$LOG"
        rsync -a "$HOST_MODEL_PARENT/" "$RUNTIME_MODEL_PARENT/" 2>&1 | tee -a "$LOG"
    fi
else
    # Fallback: use job directory on shared filesystem (slower but has space)
    JAVACPP_CACHE="{remote_base}/javacpp_cache"
    JAVA_TMPDIR="{remote_base}/java_tmp"
    mkdir -p "$JAVACPP_CACHE" "$JAVA_TMPDIR"
    JAVACPP_OPTS="-Djava.io.tmpdir=$JAVA_TMPDIR -Dorg.bytedeco.javacpp.cachedir=$JAVACPP_CACHE"
    echo "WARNING: {scratch_label} is unavailable; using shared filesystem for JavaCPP cache: $JAVACPP_CACHE" | tee -a "$LOG"
fi
FULL_JAVA_OPTS="{java_opts} $JAVACPP_OPTS"
echo "JAVA_OPTS=$FULL_JAVA_OPTS" | tee -a "$LOG"

sync_local_scratch_back() {{
    if [ "$USE_LOCAL_SCRATCH_IO" != "1" ] || [ "$SCRATCH_SYNC_DONE" = "1" ]; then
        return 0
    fi
    echo "Syncing output/models from local scratch back to Lustre..." | tee -a "$LOG"
    mkdir -p "$HOST_OUTPUT_PARENT" "$HOST_MODEL_PARENT"
    local sync_rc=0
    rsync -a "$RUNTIME_OUTPUT_PARENT/" "$HOST_OUTPUT_PARENT/" 2>&1 | tee -a "$LOG" || sync_rc=$?
    rsync -a "$RUNTIME_MODEL_PARENT/" "$HOST_MODEL_PARENT/" 2>&1 | tee -a "$LOG" || sync_rc=$?
    SCRATCH_SYNC_DONE=1
    if [ "$sync_rc" -eq 0 ]; then
        echo "Local scratch sync-back complete." | tee -a "$LOG"
    else
        echo "ERROR: local scratch sync-back failed with code $sync_rc" | tee -a "$LOG"
    fi
    return "$sync_rc"
}}

on_exit_sync_local_scratch() {{
    status=$?
    trap - EXIT
    sync_local_scratch_back
    sync_rc=$?
    if [ "$sync_rc" -ne 0 ]; then
        status="$sync_rc"
    fi
    exit "$status"
}}
trap on_exit_sync_local_scratch EXIT
trap 'exit 143' TERM INT

# Start periodic sync daemon in background to prevent data loss on Slurm timeout
(
    while true; do
        sleep 600
        echo "--- Periodic background sync-back starting ---" | tee -a "$LOG"
        SCRATCH_SYNC_DONE=0
        sync_local_scratch_back || true
        SCRATCH_SYNC_DONE=0
    done
) &
SYNC_PID=$!

echo "Starting Apptainer container..." | tee -a "$LOG"
echo "GPU env: NVIDIA_VISIBLE_DEVICES=$RESOLVED_NVIDIA_VISIBLE, CUDA_VISIBLE_DEVICES=$RESOLVED_CUDA_VISIBLE" | tee -a "$LOG"
echo "Container LD_LIBRARY_PATH=$CONTAINER_LD_PATH" | tee -a "$LOG"
CONFIG_JSON=$(base64 -d <<'CES_B64_EOF'
{config_b64_for_runtime}
CES_B64_EOF
)
echo "Container GPU probe (nvidia-smi)..." | tee -a "$LOG"
"$APPTAINER_CMD" exec "${{APPTAINER_GPU_ARGS[@]}}" --no-mount bind-paths "${{APPTAINER_BIND_ARGS[@]}}" "$SIF_PATH" nvidia-smi 2>&1 | tee -a "$LOG" || \
  echo "WARNING: nvidia-smi probe failed inside container context" | tee -a "$LOG"
# Bind outputs and models under the configured container data root.
set +e
"$APPTAINER_CMD" exec "${{APPTAINER_GPU_ARGS[@]}}" --cleanenv --writable-tmpfs --no-mount bind-paths \\
  "${{ENTRYPOINT_BIND_ARGS[@]}}" \\
  "${{APPTAINER_BIND_ARGS[@]}}" \\
{apptainer_bind_flags}
  --env LD_LIBRARY_PATH="$CONTAINER_LD_PATH" \\
  --env NVIDIA_VISIBLE_DEVICES="$RESOLVED_NVIDIA_VISIBLE" \\
  --env CUDA_VISIBLE_DEVICES="$RESOLVED_CUDA_VISIBLE" \\
  --env JAVA_OPTS="$FULL_JAVA_OPTS" \\
  --env CES_CONTAINER_DATA_ROOT="{container_data_root}" \\
  --env CES_CONFIG_JSON="$CONFIG_JSON" \\
  --env CES_ROUND_MODEL_SNAPSHOTS="${{CES_ROUND_MODEL_SNAPSHOTS:-final}}" \\
  --env CES_KEEP_ALL_OUTPUTS="${{CES_KEEP_ALL_OUTPUTS:-1}}" \\
  --env CES_RESUME_START_ROUND="{resume_start_round_env}" \\
  --env PYTHONUNBUFFERED=1 \\
  "$SIF_PATH" /bin/bash -lc 'cd /app && python3 /app/entrypoint.py' 2>&1 | tee -a "$LOG"

EXIT=${{PIPESTATUS[0]}}
set -e
kill "$SYNC_PID" 2>/dev/null || true
wait "$SYNC_PID" 2>/dev/null || true
SCRATCH_SYNC_DONE=0
SYNC_RC=0
sync_local_scratch_back || SYNC_RC=$?
if [ "$EXIT" -eq 0 ] && [ "$SYNC_RC" -ne 0 ]; then
    EXIT="$SYNC_RC"
fi
echo "CES_FINISHED_$EXIT" >> "$LOG"
trap - EXIT
exit $EXIT
"""
        # Pipe script via stdin to avoid quoting issues
        script_rc, stdout, stderr = await _run_remote_cmd_with_retry(
            ssh_prefix
            + [
                "bash",
                "-c",
                f"cat > {script_file_remote} && chmod +x {script_file_remote}",
            ],
            "remote run-script upload",
            stdin_bytes=run_script.encode(),
        )
        if script_rc != 0:
            err_msg = stderr.decode().strip() or stdout.decode().strip()
            await buffer.add_log(f"Error writing run script to remote: {err_msg}")
            await buffer.flush_final()
            raise Exception(f"Failed to write run script: {err_msg}")

        start_time = time.time()
        remote_run_succeeded = False
        duration_mins = payload.get("duration", 60)
        duration_secs = max(1, duration_mins * 60)
        await metrics_streamer.publish_state(
            experiment_id, {"status": "RUNNING", "progress": 0.0}
        )

        if remote_scheduler == "slurm":
            if slurm_use_local_scratch:
                await buffer.add_log(
                    "Info: slurm_use_local_scratch=true (job will execute under SLURM allocation; shared output paths remain authoritative)."
                )

            slurm_cpus_eff = (
                slurm_cpus if slurm_cpus > 0 else max(1, int(round(cpu_limit)))
            )
            slurm_mem_eff = slurm_mem_mb if slurm_mem_mb > 0 else int(mem_limit_mb)

            gres_parts = []
            # Final safety: only add GPU gres if the partition actually supports GPUs
            if slurm_gres_gpu and slurm_partition.lower() not in {
                "small",
                "interactive",
                "test",
                "longrun",
            }:
                gres_parts.append(
                    slurm_gres_gpu
                    if slurm_gres_gpu.startswith("gpu:")
                    else f"gpu:{slurm_gres_gpu}"
                )
            if slurm_nvme_gb > 0:
                gres_parts.append(f"nvme:{slurm_nvme_gb}")
            slurm_gres_line = (
                f"#SBATCH --gres={','.join(gres_parts)}" if gres_parts else ""
            )
            slurm_account_line = (
                f"#SBATCH --account={slurm_account}" if slurm_account else ""
            )
            slurm_job_name = _slurm_job_name(payload, experiment_id)

            sbatch_script = f"""#!/bin/bash
{slurm_account_line}
#SBATCH --partition={slurm_partition}
#SBATCH --job-name={slurm_job_name}
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task={slurm_cpus_eff}
#SBATCH --mem={slurm_mem_eff}M
#SBATCH --time={slurm_time}
{slurm_gres_line}
#SBATCH --chdir={slurm_workdir}
#SBATCH --output={slurm_out_file}
#SBATCH --error={slurm_err_file}
set -euo pipefail
echo "HOST=$(hostname)"
echo "SLURM_JOB_ID=${{SLURM_JOB_ID:-unknown}}"
echo "LOCAL_SCRATCH=${{LOCAL_SCRATCH:-unset}}"
echo "TMPDIR=${{TMPDIR:-unset}}"
bash {script_file_remote}
"""

            sb_rc, sb_out, sb_err = await _run_remote_cmd_with_retry(
                ssh_prefix
                + [
                    "bash",
                    "-c",
                    f"cat > {sbatch_file_remote} && chmod +x {sbatch_file_remote}",
                ],
                "remote sbatch-script upload",
                stdin_bytes=sbatch_script.encode(),
            )
            if sb_rc != 0:
                err_msg = sb_err.decode().strip() or sb_out.decode().strip()
                await buffer.add_log(f"Error writing sbatch script: {err_msg}")
                await buffer.flush_final()
                raise Exception(f"Failed to write sbatch script: {err_msg}")

            await buffer.add_log(f"Submitting remote SLURM job on {target_host}...")
            max_submit_attempts = 4
            sub_out = b""
            sub_err = b""
            submit_rc = 1
            for submit_attempt in range(1, max_submit_attempts + 1):
                submit_proc = await asyncio.create_subprocess_exec(
                    *ssh_prefix,
                    "bash",
                    "-lc",
                    f'SBATCH_BIN="$(command -v sbatch || true)"; '
                    f'if [ -z "$SBATCH_BIN" ]; then '
                    f"  for p in /usr/bin/sbatch /usr/local/bin/sbatch /opt/slurm/bin/sbatch /appl/slurm/bin/sbatch; do "
                    f'    [ -x "$p" ] && SBATCH_BIN="$p" && break; '
                    f"  done; "
                    f"fi; "
                    f'[ -n "$SBATCH_BIN" ] || {{ echo "sbatch not found in PATH"; exit 127; }}; '
                    f'"$SBATCH_BIN" --parsable {sbatch_file_remote}',
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                sub_out, sub_err = await submit_proc.communicate()
                submit_rc = submit_proc.returncode
                if submit_rc == 0:
                    break

                err_msg = sub_err.decode().strip() or sub_out.decode().strip()
                err_lower = err_msg.lower()
                transient = (
                    "connection closed by" in err_lower
                    or "kex_exchange_identification" in err_lower
                    or "broken pipe" in err_lower
                    or "connection reset by peer" in err_lower
                )
                if transient and submit_attempt < max_submit_attempts:
                    await buffer.add_log(
                        f"Transient SSH/SLURM submit error (attempt {submit_attempt}/{max_submit_attempts}): {err_msg}"
                    )
                    await asyncio.sleep(min(8, submit_attempt * 2))
                    continue
                await buffer.add_log(f"SLURM submission failed: {err_msg}")
                await buffer.flush_final()
                raise Exception(f"SLURM submission failed: {err_msg}")

            slurm_job_id = sub_out.decode().strip().split(";")[0].strip()
            if not slurm_job_id:
                raise Exception(
                    f"Could not parse SLURM job id from: {sub_out.decode().strip()}"
                )
            await buffer.add_log(f"SLURM job submitted: {slurm_job_id}")

            if detach_remote_dispatch:
                await update_experiment_container_id(
                    experiment_id, f"slurm:{slurm_job_id}"
                )
                await buffer.add_log(
                    "Detached dispatch enabled: remote SLURM job submitted and local worker is releasing queue slot now."
                )
                await metrics_streamer.publish_state(
                    experiment_id,
                    {
                        "status": "RUNNING",
                        "progress": 1.0,
                        "remote_state": "PENDING",
                        "remote_job_id": slurm_job_id,
                    },
                )
                await buffer.flush_final()
                return

            terminal_states = {
                "COMPLETED",
                "FAILED",
                "CANCELLED",
                "TIMEOUT",
                "OUT_OF_MEMORY",
                "NODE_FAIL",
                "PREEMPTED",
                "BOOT_FAIL",
            }
            last_state = ""
            last_tail = ""
            rc = None

            async def _emit_remote_tail(
                label: str, remote_path: str, lines: int = 120
            ) -> None:
                tail_rc, tail_out, tail_err = await _run_remote_cmd_with_retry(
                    ssh_prefix
                    + [
                        "bash",
                        "-lc",
                        f"if [ -f {remote_path} ]; then tail -n {lines} {remote_path}; fi",
                    ],
                    f"fetch {label} tail",
                    attempts=2,
                )
                if tail_rc != 0:
                    err_msg = tail_err.decode().strip() or tail_out.decode().strip()
                    if err_msg:
                        await buffer.add_log(f"{label} tail fetch error: {err_msg}")
                    return
                text = tail_out.decode("utf-8", errors="replace").strip()
                if not text:
                    return
                await buffer.add_log(f"--- {label} (last {lines} lines) ---")
                for ln in text.splitlines():
                    if ln.strip():
                        await buffer.add_log(ln.rstrip())

            async def _emit_slurm_accounting() -> None:
                acct_rc, acct_out, acct_err = await _run_remote_cmd_with_retry(
                    ssh_prefix
                    + [
                        "bash",
                        "-lc",
                        (
                            f'SACCT_BIN="$(command -v sacct || true)"; '
                            f'if [ -z "$SACCT_BIN" ]; then '
                            f"  for p in /usr/bin /usr/local/bin /opt/slurm/bin /appl/slurm/bin; do "
                            f'    [ -x "$p/sacct" ] && SACCT_BIN="$p/sacct" && break; '
                            f"  done; "
                            f"fi; "
                            f'if [ -n "$SACCT_BIN" ]; then '
                            f'  "$SACCT_BIN" -n -X -j {slurm_job_id} -o JobIDRaw,State,ExitCode,Elapsed,NodeList,Reason 2>/dev/null | sed "/^$/d"; '
                            f"fi"
                        ),
                    ],
                    "fetch slurm accounting",
                    attempts=2,
                )
                if acct_rc != 0:
                    err_msg = acct_err.decode().strip() or acct_out.decode().strip()
                    if err_msg:
                        await buffer.add_log(f"SLURM accounting fetch error: {err_msg}")
                    return
                text = acct_out.decode("utf-8", errors="replace").strip()
                if text:
                    await buffer.add_log("--- SLURM accounting ---")
                    for ln in text.splitlines():
                        if ln.strip():
                            await buffer.add_log(ln.rstrip())

            while True:
                marker_proc = await asyncio.create_subprocess_exec(
                    *ssh_prefix,
                    "bash",
                    "-lc",
                    f"if [ -f {log_file} ]; then grep -Eo 'CES_FINISHED_[0-9]+' {log_file} | tail -n 1; fi",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                m_out, _ = await marker_proc.communicate()
                marker = m_out.decode().strip()
                if marker.startswith("CES_FINISHED_"):
                    try:
                        rc = int(marker.split("CES_FINISHED_")[1])
                    except Exception:
                        rc = 1
                    await buffer.add_log(f"SLURM run marker detected: {marker}")
                    break

                state_proc = await asyncio.create_subprocess_exec(
                    *ssh_prefix,
                    "bash",
                    "-lc",
                    f'SQUEUE_BIN="$(command -v squeue || true)"; '
                    f'SACCT_BIN="$(command -v sacct || true)"; '
                    f'if [ -z "$SQUEUE_BIN" ] || [ -z "$SACCT_BIN" ]; then '
                    f"  for p in /usr/bin /usr/local/bin /opt/slurm/bin /appl/slurm/bin; do "
                    f'    [ -z "$SQUEUE_BIN" ] && [ -x "$p/squeue" ] && SQUEUE_BIN="$p/squeue"; '
                    f'    [ -z "$SACCT_BIN" ] && [ -x "$p/sacct" ] && SACCT_BIN="$p/sacct"; '
                    f"  done; "
                    f"fi; "
                    f'STATE=""; '
                    f'if [ -n "$SQUEUE_BIN" ]; then STATE=$("$SQUEUE_BIN" -h -j {slurm_job_id} -o %T 2>/dev/null | head -n1); fi; '
                    f'if [ -n "$STATE" ]; then echo "$STATE"; '
                    f'elif [ -n "$SACCT_BIN" ]; then "$SACCT_BIN" -n -X -j {slurm_job_id} -o State 2>/dev/null | head -n1 | awk \'{{print $1}}\'; '
                    f"fi",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                s_out, _ = await state_proc.communicate()
                from services.queue_manager import normalize_slurm_state

                state = normalize_slurm_state(s_out.decode())
                if state and state != last_state:
                    await buffer.add_log(f"SLURM state: {state}")
                    last_state = state

                tail_proc = await asyncio.create_subprocess_exec(
                    *ssh_prefix,
                    "bash",
                    "-lc",
                    f"if [ -f {log_file} ]; then tail -n 40 {log_file}; fi",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                t_out, _ = await tail_proc.communicate()
                tail_text = t_out.decode("utf-8", errors="replace")
                if tail_text and tail_text != last_tail:
                    new_lines = [
                        _normalize_log_line(ln.rstrip())
                        for ln in tail_text.splitlines()
                        if ln.strip()
                    ]
                    for ln in new_lines[-15:]:
                        if "METRICS " in ln:
                            try:
                                import re

                                clean_line = re.sub(r"^\[[a-f0-9]+\]\s+", "", ln)
                                idx = clean_line.find("METRICS ")
                                m_obj = json.loads(clean_line[idx + 8 :].strip())
                                await buffer.add_metric(m_obj)
                            except Exception:
                                pass
                        else:
                            await buffer.add_log(ln)
                    last_tail = tail_text

                if state in terminal_states and rc is None:
                    rc = 0 if state == "COMPLETED" else 1
                    await buffer.add_log(
                        f"SLURM reached terminal state without finish marker: {state} (interpreted rc={rc})"
                    )
                    break

                prog = min(99.9, (time.time() - start_time) / duration_secs * 100.0)
                await metrics_streamer.publish_state(
                    experiment_id, {"status": "RUNNING", "progress": round(prog, 1)}
                )
                await asyncio.sleep(10)

            if rc == 0:
                remote_run_succeeded = True
                await metrics_streamer.publish_state(
                    experiment_id,
                    {
                        "status": "RUNNING",
                        "progress": 99.9,
                        "remote_state": "COMPLETED",
                    },
                )
            else:
                await _emit_slurm_accounting()
                await _emit_remote_tail("SLURM stderr", slurm_err_file, lines=160)
                await _emit_remote_tail("SLURM stdout", slurm_out_file, lines=160)
                await _emit_remote_tail("Runtime log", log_file, lines=160)
                await update_experiment_status(experiment_id, "failed")
                await metrics_streamer.publish_state(
                    experiment_id, {"status": "failed", "reason": f"EXIT_{rc}"}
                )

        else:
            await buffer.add_log(
                f"Starting remote {container_runtime} simulation in tmux: {tmux_session}"
            )
            start_tmux = ssh_prefix + [
                _tmux_start_session_command(tmux_session, script_file_remote)
            ]
            tmux_proc = await asyncio.create_subprocess_exec(
                *start_tmux,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await tmux_proc.communicate()
            if tmux_proc.returncode != 0:
                err_msg = stderr.decode().strip() or stdout.decode().strip()
                await buffer.add_log(f"Error starting tmux session: {err_msg}")
                await buffer.flush_final()
                raise Exception(f"tmux startup failed: {err_msg}")

            verify_proc = await asyncio.create_subprocess_exec(
                *ssh_prefix,
                "tmux",
                "list-sessions",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            vout, verr = await verify_proc.communicate()
            if tmux_session not in vout.decode():
                await buffer.add_log(
                    f"Warning: tmux session {tmux_session} not found after start"
                )

            await asyncio.sleep(1)
            tail_cmd = ssh_prefix + ["tail", "-f", "-n", "+1", log_file]
            tail_proc = await asyncio.create_subprocess_exec(
                *tail_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )

            first_line_timeout = 30.0
            seen_remote_start = False

            async def _readline():
                if seen_remote_start:
                    return await tail_proc.stdout.readline()
                return await asyncio.wait_for(
                    tail_proc.stdout.readline(), timeout=first_line_timeout
                )

            try:
                while True:
                    try:
                        line_bytes = await _readline()
                    except asyncio.TimeoutError:
                        if not seen_remote_start:
                            await buffer.add_log(
                                "No log output after 30s; capturing tmux pane for diagnostics..."
                            )
                            diag_proc = await asyncio.create_subprocess_exec(
                                *ssh_prefix,
                                "tmux",
                                "capture-pane",
                                "-t",
                                tmux_session,
                                "-p",
                                stdout=asyncio.subprocess.PIPE,
                                stderr=asyncio.subprocess.PIPE,
                            )
                            dout, derr = await diag_proc.communicate()
                            if dout:
                                for ln in dout.decode().splitlines():
                                    if ln.strip():
                                        await buffer.add_log(f"[tmux] {ln}")
                            else:
                                await buffer.add_log(
                                    "[tmux] session gone. Checking remote log file..."
                                )
                                cat_proc = await asyncio.create_subprocess_exec(
                                    *ssh_prefix,
                                    "cat",
                                    log_file,
                                    stdout=asyncio.subprocess.PIPE,
                                    stderr=asyncio.subprocess.PIPE,
                                )
                                cout, cerr = await cat_proc.communicate()
                                if cout:
                                    for ln in cout.decode().splitlines():
                                        if ln.strip():
                                            await buffer.add_log(f"[remote-log] {ln}")
                                else:
                                    await buffer.add_log(
                                        f"[remote-log] Empty or not found ({cerr.decode().strip()})"
                                    )
                                if container_runtime == "docker":
                                    await buffer.add_log(
                                        "Ensure Docker image exists on remote: docker images | grep ces"
                                    )
                                else:
                                    await buffer.add_log(
                                        "Ensure Apptainer image is available or pullable (SIF path / registry credentials)."
                                    )
                            raise Exception(
                                f"Remote {container_runtime} simulation produced no output. See logs above for details."
                            )
                        raise
                    if not line_bytes:
                        break
                    line = line_bytes.decode("utf-8", errors="replace").rstrip()
                    line = _normalize_log_line(line)
                    if "CES_REMOTE_START" in line:
                        seen_remote_start = True

                    if "CES_FINISHED_" in line:
                        rc_parts = line.split("CES_FINISHED_")
                        rc = 0
                        if len(rc_parts) > 1 and rc_parts[1].isdigit():
                            rc = int(rc_parts[1])
                        await buffer.flush_final()
                        if rc == 0:
                            remote_run_succeeded = True
                            await metrics_streamer.publish_state(
                                experiment_id,
                                {
                                    "status": "RUNNING",
                                    "progress": 99.9,
                                    "remote_state": "COMPLETED",
                                },
                            )
                        else:
                            await update_experiment_status(experiment_id, "failed")
                            await metrics_streamer.publish_state(
                                experiment_id,
                                {"status": "failed", "reason": f"EXIT_{rc}"},
                            )
                        break

                    if "METRICS " in line:
                        try:
                            import re

                            clean_line = re.sub(r"^\[[a-f0-9]+\]\s+", "", line)
                            idx = clean_line.find("METRICS ")
                            m_obj = json.loads(clean_line[idx + 8 :].strip())
                            await buffer.add_metric(m_obj)
                        except Exception:
                            pass
                    else:
                        await buffer.add_log(line)

                    prog = min(99.9, (time.time() - start_time) / duration_secs * 100.0)
                    await metrics_streamer.publish_state(
                        experiment_id, {"status": "RUNNING", "progress": round(prog, 1)}
                    )
            finally:
                if tail_proc.returncode is None:
                    try:
                        tail_proc.terminate()
                    except Exception:
                        pass

        # Final flush
        await buffer.flush_final()

        # 4. Pull results back from remote
        await metrics_streamer.publish_log(
            experiment_id,
            {"message": "Finalizing: pulling results from remote host..."},
        )
        os.makedirs(out_eval_path, exist_ok=True)
        os.makedirs(model_path, exist_ok=True)

        pull_output_cmd = [
            "rsync",
            "-avz",
            "-e",
            rsync_ssh,
            f"{target_ssh}:{remote_output_parent}/",
            f"{out_eval_path}/",
        ]
        pull_output_proc = await asyncio.create_subprocess_exec(
            *pull_output_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        pull_output_log, _ = await pull_output_proc.communicate()

        pull_model_cmd = [
            "rsync",
            "-avz",
            "-e",
            rsync_ssh,
            f"{target_ssh}:{remote_model_parent}/",
            f"{model_path}/",
        ]
        pull_model_proc = await asyncio.create_subprocess_exec(
            *pull_model_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        pull_model_log, _ = await pull_model_proc.communicate()

        try:
            _validate_remote_sync_return_codes(
                int(pull_output_proc.returncode or 0),
                int(pull_model_proc.returncode or 0),
                publication_required=publication_required,
            )
        except RuntimeError as exc:
            output_detail = (
                (pull_output_log or b"").decode("utf-8", errors="replace").strip()
            )
            model_detail = (
                (pull_model_log or b"").decode("utf-8", errors="replace").strip()
            )
            detail = output_detail or model_detail
            raise RuntimeError(f"{exc}: {detail}" if detail else str(exc)) from exc

        if pull_output_proc.returncode == 0:
            clamped = _clamp_stress_csv_times(
                out_eval_path, payload.get("duration", 60)
            )
            if clamped > 0:
                await metrics_streamer.publish_log(
                    experiment_id,
                    {
                        "message": f"Post-processing: clamped SimTime to duration in {clamped} stress CSV file(s)."
                    },
                )
            await metrics_streamer.publish_log(
                experiment_id, {"message": "Outputs synced successfully."}
            )
            await update_experiment_output_dirs(
                experiment_id, [out_eval_path, out_eval_path, model_path]
            )
            if pull_model_proc.returncode != 0:
                await metrics_streamer.publish_log(
                    experiment_id,
                    {
                        "message": f"Warning: model rsync returned code {pull_model_proc.returncode}"
                    },
                )
            if remote_run_succeeded:
                await update_experiment_status(experiment_id, "completed")
                await metrics_streamer.publish_state(
                    experiment_id, {"status": "completed", "progress": 100.0}
                )
            else:
                current = await get_experiment(experiment_id)
                if not current or str(current.get("status", "")).lower() != "failed":
                    await update_experiment_status(experiment_id, "failed")
                    await metrics_streamer.publish_state(
                        experiment_id,
                        {"status": "failed", "reason": "REMOTE_FINISH_MARKER_MISSING"},
                    )

    except Exception as e:
        import traceback

        err_detail = traceback.format_exc()
        await buffer.flush_final()
        await metrics_streamer.publish_log(
            experiment_id, {"message": f"Remote Simulation Error: {str(e)}"}
        )
        print(f"ERROR in _run_remote_simulation: {err_detail}")
        await update_experiment_status(experiment_id, "failed")
        await metrics_streamer.publish_state(
            experiment_id, {"status": "failed", "reason": str(e)}
        )


# Main worker entry point


def run_simulation_job(experiment_id: str, payload: Dict[str, Any]) -> None:
    """
    Main worker function.
    Consolidates async operations into a single event loop to avoid loop mismatch errors.
    """
    import anyio
    import traceback

    try:
        anyio.run(_run_simulation_job_async, experiment_id, payload)
    except Exception as e:
        # Fallback logging if the async loop itself fails
        print(f"FATAL WORKER ERROR: {str(e)}")
        traceback.print_exc()
        # Attempt to mark as failed in DB
        try:
            from services.database import update_experiment_status
            from services import metrics_streamer

            anyio.run(update_experiment_status, experiment_id, "failed")
            from services.diagnostics import capture_failure_safely

            anyio.run(capture_failure_safely, experiment_id, str(e))
            anyio.run(
                metrics_streamer.publish_log,
                experiment_id,
                {"message": f"Worker crashed: {str(e)}"},
            )
            anyio.run(
                metrics_streamer.publish_state,
                experiment_id,
                {"status": "failed", "reason": str(e)},
            )
        except Exception:
            pass
        raise e
