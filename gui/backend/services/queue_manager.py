import asyncio
import os
import uuid
import sqlite3
import re
import shlex
from typing import Dict, List, Any, Set, Optional
import subprocess
import psutil
import glob
import pandas as pd
from datetime import datetime, timezone
from services.database import (
    experiment_cache,
    create_experiment,
    get_experiment,
    get_all_experiments as db_get_all_experiments,
    update_experiment_status,
    update_experiment_output_dirs,
    update_experiment_tmux_session,
    get_running_experiment_ids,
    get_experiments_summary,
    cleanup_stale_running_experiments,
    close_connection,
)
from services.metrics_manager import metrics_manager
from services.config_loader import get_remote_job_root
from services import task_queue
from services import metrics_streamer
from services.subprocess_utils import communicate_with_timeout

# Experiment queue for pending jobs
experiment_queue: asyncio.Queue = asyncio.Queue()

# WebSocket tracking
connected_websockets: Set = set()
# Map WebSocket to set of experiment IDs it's watching
websocket_experiments: Dict[Any, Set[str]] = {}
# Map experiment ID to its tmux session name
experiment_tmux_sessions: Dict[str, str] = {}
# Track active experiments for cleanup tracking
experiment_tasks: Dict[str, asyncio.Task] = {}
# Track process handles for running experiments
experiment_processes: Dict[str, asyncio.subprocess.Process] = {}
# Track background live metrics readers
live_metrics_tasks: Dict[str, asyncio.Task] = {}


def _env_with_legacy(name: str, legacy_name: str, default: str) -> str:
    value = os.getenv(name)
    if value is not None:
        return value
    return os.getenv(legacy_name, default)


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return bool(value)


# SQLite contention handling (backend + workers can write concurrently)
_DB_OP_RETRIES = int(_env_with_legacy("CES_DB_OP_RETRIES", "EISIM_DB_OP_RETRIES", "20"))
_DB_OP_RETRY_BASE_SEC = float(
    _env_with_legacy("CES_DB_OP_RETRY_BASE_SEC", "EISIM_DB_OP_RETRY_BASE_SEC", "0.5")
)
_RQ_MISSING_GRACE_SEC = int(
    _env_with_legacy("CES_RQ_MISSING_GRACE_SEC", "EISIM_RQ_MISSING_GRACE_SEC", "300")
)
_ACTIVE_SYNC_LIMIT = int(
    _env_with_legacy("CES_ACTIVE_SYNC_LIMIT", "EISIM_ACTIVE_SYNC_LIMIT", "5000")
)
_MANUAL_CAMPAIGN_PREFIX = _env_with_legacy(
    "CES_MANUAL_CAMPAIGN_PREFIX", "EISIM_MANUAL_CAMPAIGN_PREFIX", "manual"
)
_DETACHED_REMOTE_MONITOR_SEC = int(
    _env_with_legacy(
        "CES_DETACHED_REMOTE_MONITOR_SEC", "EISIM_DETACHED_REMOTE_MONITOR_SEC", "20"
    )
)
_DETACHED_REMOTE_SYNC_RETRIES = int(
    _env_with_legacy(
        "CES_DETACHED_REMOTE_SYNC_RETRIES", "EISIM_DETACHED_REMOTE_SYNC_RETRIES", "6"
    )
)
_EXP5_CASE_RE = re.compile(r"^t[CHD]_s\d+_d1000_hetero_\d+m_it\d+_seed\d+_both_DDPG$")

_detached_remote_last_poll: Dict[str, float] = {}
_detached_remote_last_state: Dict[str, str] = {}
_detached_remote_sync_attempts: Dict[str, int] = {}


def _is_db_lock_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "database is locked" in msg
        or "database table is locked" in msg
        or "database schema is locked" in msg
        or "database is busy" in msg
    )


async def _with_db_retry(label: str, fn):
    """Retry an async database operation when SQLite reports transient lock contention."""
    last_exc: Optional[Exception] = None
    for attempt in range(1, _DB_OP_RETRIES + 1):
        try:
            return await fn()
        except (sqlite3.OperationalError, Exception) as exc:
            if not _is_db_lock_error(exc) or attempt == _DB_OP_RETRIES:
                raise
            last_exc = exc
            wait_s = min(5.0, _DB_OP_RETRY_BASE_SEC * attempt)
            print(
                f"[DBRetry] {label} locked (attempt {attempt}/{_DB_OP_RETRIES}); retrying in {wait_s:.2f}s",
                flush=True,
            )
            await asyncio.sleep(wait_s)
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"{label} failed unexpectedly")


def _safe_path_component(value: Any, max_len: int = 120) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "").strip())
    s = re.sub(r"-{2,}", "-", s).strip("-_.")
    if not s:
        s = "na"
    return s[:max_len]


def _default_case_id(config: Dict[str, Any]) -> str:
    topo = _safe_path_component(str(config.get("topology", "C")).upper(), max_len=8)
    servers = int(config.get("server_count", 20) or 20)
    model = _safe_path_component(config.get("pricing_model", "na"), max_len=24)
    devices = int(config.get("device_count", 1000) or 1000)
    duration = int(config.get("duration", 60) or 60)
    iterations = int(config.get("iterations", 1) or 1)
    seed = config.get("seed")
    seed = 42 if seed is None else int(seed)
    mode = _safe_path_component(config.get("execution_mode", "eval"), max_len=16)
    hetero = "hetero" if bool(config.get("heterogeneous")) else "homo"
    return f"t{topo}_s{servers}_d{devices}_{hetero}_{duration}m_it{iterations}_seed{seed}_{mode}_{model}"


def _infer_experiment_name(config: Dict[str, Any], case_id: str) -> str:
    """
    Resolve a stable experiment label for paths/job names.

    Priority:
    1) explicit `experiment_name` / `experiment` when not manual fallback
    2) top5-style case_id prefix before "__"
    3) known legacy exp5 case-id pattern
    4) manual_run
    """
    explicit = str(
        config.get("experiment_name") or config.get("experiment") or ""
    ).strip()
    if explicit and explicit != "manual_run":
        return explicit

    if "__" in case_id:
        prefix = case_id.split("__", 1)[0].strip()
        if prefix:
            return prefix

    if _EXP5_CASE_RE.match(case_id):
        return "exp5_ddpg_training_efficiency"

    return explicit or "manual_run"


def _normalize_submission_labels(config: Dict[str, Any]) -> Dict[str, Any]:
    """
    Ensure all runs have stable labeling fields.

    This avoids legacy ad_hoc/na paths when jobs are submitted directly
    from the UI or via ad-hoc API calls.
    """
    out = dict(config)
    campaign = str(out.get("campaign_name") or "").strip()
    if not campaign:
        day = datetime.now(timezone.utc).strftime("%Y%m%d")
        campaign = f"{_MANUAL_CAMPAIGN_PREFIX}_{day}"
    case_id = str(out.get("case_id") or "").strip() or _default_case_id(out)
    experiment_name = _infer_experiment_name(out, case_id)
    out["campaign_name"] = _safe_path_component(campaign, max_len=96)
    out["experiment_name"] = _safe_path_component(experiment_name, max_len=64)
    out["case_id"] = _safe_path_component(case_id, max_len=180)
    return out


def _build_result_paths(
    local_outputs: str, config: Dict[str, Any], exp_id: str
) -> Dict[str, str]:
    """
    Build canonical output paths:
      ces_output/revision/<experiment>/<campaign>/<case_id>/run_<hash>/{output,models}
    """
    short_hash = exp_id.split("-")[0]
    experiment_name = _safe_path_component(config.get("experiment_name"), max_len=64)
    campaign_name = _safe_path_component(config.get("campaign_name"), max_len=96)
    case_id = _safe_path_component(config.get("case_id"), max_len=180)
    run_root = os.path.join(
        local_outputs, experiment_name, campaign_name, case_id, f"run_{short_hash}"
    )
    return {
        "run_root": run_root,
        "output_dir": os.path.join(run_root, "output"),
        "model_dir": os.path.join(run_root, "models"),
    }


def _parse_db_timestamp(raw: Any) -> Optional[datetime]:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _get_remote_config_value(
    config: Dict[str, Any], key: str, default: Any = None
) -> Any:
    """Get remote config from top-level config or nested backend_target."""
    val = config.get(key)
    if val is not None and val != "":
        return val
    bt = config.get("backend_target") or {}
    if not isinstance(bt, dict):
        return default
    camel_key = "".join(
        w if i == 0 else w.capitalize() for i, w in enumerate(key.split("_"))
    )
    snake_val = bt.get(key)
    if snake_val is not None:
        return snake_val
    camel_val = bt.get(camel_key)
    if camel_val is not None:
        return camel_val
    return default


def _build_remote_paths(config: Dict[str, Any], exp_id: str) -> Dict[str, str]:
    container_runtime = (
        str(_get_remote_config_value(config, "container_runtime", "docker") or "docker")
        .strip()
        .lower()
    )
    remote_dir = _get_remote_config_value(config, "remote_dir")
    if container_runtime == "docker":
        remote_base = f"{get_remote_job_root()}/{exp_id}"
    else:
        remote_root = (remote_dir or get_remote_job_root()).rstrip("/")
        campaign_slug = _safe_path_component(
            config.get("campaign_name") or "manual", max_len=96
        )
        experiment_slug = _safe_path_component(
            config.get("experiment_name") or config.get("experiment"), max_len=64
        )
        case_slug = _safe_path_component(
            config.get("case_id") or _default_case_id(config), max_len=120
        )
        short_hash = exp_id.split("-")[0]
        remote_base = f"{remote_root}/jobs/{experiment_slug}/{campaign_slug}/{case_slug}/run_{short_hash}"
    return {
        "remote_base": remote_base,
        "remote_output_dir": f"{remote_base}/output",
        "remote_model_dir": f"{remote_base}/models",
    }


def _build_remote_ssh(config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    target_host = _get_remote_config_value(config, "target_host")
    if not target_host:
        return None
    target_user = _get_remote_config_value(config, "target_user") or ""
    use_ssh_config = bool(_get_remote_config_value(config, "use_ssh_config") or False)

    if use_ssh_config:
        return {
            "ssh_prefix": [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=15",
                "-o",
                "StrictHostKeyChecking=accept-new",
                target_host,
            ],
            "rsync_ssh": "ssh -o BatchMode=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new",
            "target_ssh": target_host,
        }

    if not target_user:
        raise ValueError("target_user is required unless use_ssh_config is enabled")

    bastion_host_raw = _get_remote_config_value(config, "bastion_host")
    bastion_host = bastion_host_raw if bastion_host_raw is not None else ""
    bastion_port = int(_get_remote_config_value(config, "bastion_port") or 22)
    bastion_user = _get_remote_config_value(config, "bastion_user") or ""
    ssh_key_path = os.path.expanduser(str(_get_remote_config_value(config, "ssh_key_path") or "~/.ssh/id_ed25519"))
    target_ssh = f"{target_user}@{target_host}"
    use_bastion = str(bastion_host).strip().lower() not in {
        "",
        "none",
        "direct",
        "false",
        "0",
    }
    if not use_bastion:
        return {
            "ssh_prefix": [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=15",
                "-o",
                "StrictHostKeyChecking=accept-new",
                "-i",
                ssh_key_path,
                target_ssh,
            ],
            "rsync_ssh": (
                f"ssh -i {ssh_key_path} "
                f"-o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new"
            ),
            "target_ssh": target_ssh,
        }

    proxy_jump = f"{bastion_user}@{bastion_host}:{bastion_port}"
    return {
        "ssh_prefix": [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=15",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-J",
            proxy_jump,
            "-i",
            ssh_key_path,
            target_ssh,
        ],
        "rsync_ssh": (
            f"ssh -J {proxy_jump} -i {ssh_key_path} "
            f"-o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new"
        ),
        "target_ssh": target_ssh,
    }


def _is_detached_remote_job(exp: Dict[str, Any]) -> bool:
    config = exp.get("config") or {}
    if str(config.get("target", "")).lower() != "remote":
        return False
    cid = str(exp.get("container_id") or "")
    return cid.startswith("slurm:")


async def _run_remote_cmd(
    args: List[str], timeout_sec: float = 90.0
) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await communicate_with_timeout(proc, timeout=timeout_sec)
    except asyncio.TimeoutError:
        return 1, "", "command timed out"
    return (
        proc.returncode,
        out.decode("utf-8", errors="replace"),
        err.decode("utf-8", errors="replace"),
    )


def normalize_slurm_state(value: str) -> str:
    """Strip sacct truncation markers and cancellation annotations."""
    parts = str(value or "").strip().upper().split()
    return parts[0].rstrip("+") if parts else ""


async def _check_remote_slurm_state(exp: Dict[str, Any], slurm_job_id: str) -> str:
    config = exp.get("config") or {}
    ssh = _build_remote_ssh(config)
    if not ssh:
        return ""
    cmd = (
        'SQUEUE_BIN="$(command -v squeue || true)"; '
        'SACCT_BIN="$(command -v sacct || true)"; '
        'if [ -z "$SQUEUE_BIN" ] || [ -z "$SACCT_BIN" ]; then '
        "  for p in /usr/bin /usr/local/bin /opt/slurm/bin /appl/slurm/bin; do "
        '    [ -z "$SQUEUE_BIN" ] && [ -x "$p/squeue" ] && SQUEUE_BIN="$p/squeue"; '
        '    [ -z "$SACCT_BIN" ] && [ -x "$p/sacct" ] && SACCT_BIN="$p/sacct"; '
        "  done; "
        "fi; "
        'STATE=""; '
        f'if [ -n "$SQUEUE_BIN" ]; then STATE=$("$SQUEUE_BIN" -h -j {slurm_job_id} -o %T 2>/dev/null | head -n1); fi; '
        'if [ -n "$STATE" ]; then echo "$STATE"; '
        f'elif [ -n "$SACCT_BIN" ]; then "$SACCT_BIN" -n -X -j {slurm_job_id} -o State 2>/dev/null | head -n1 | awk \'{{print $1}}\'; '
        "fi"
    )
    rc, out, err = await _run_remote_cmd(
        ssh["ssh_prefix"] + ["bash -lc " + shlex.quote(cmd)], timeout_sec=45.0
    )
    if rc != 0:
        return ""
    return normalize_slurm_state(out)


async def _sync_remote_results_for_detached(exp: Dict[str, Any]) -> tuple[bool, str]:
    exp_id = exp.get("id")
    if not exp_id:
        return False, "missing experiment id"
    config = exp.get("config") or {}
    ssh = _build_remote_ssh(config)
    if not ssh:
        return False, "missing remote SSH target configuration"

    out_dirs = exp.get("output_dirs") or []
    out_eval = out_dirs[1] if len(out_dirs) > 1 else (out_dirs[0] if out_dirs else "")
    model_dir = out_dirs[2] if len(out_dirs) > 2 else ""
    if not out_eval or not model_dir:
        return False, "missing local output/model directories"

    os.makedirs(out_eval, exist_ok=True)
    os.makedirs(model_dir, exist_ok=True)
    remote_paths = _build_remote_paths(config, str(exp_id))

    out_cmd = [
        "rsync",
        "-avz",
        "-e",
        ssh["rsync_ssh"],
        f"{ssh['target_ssh']}:{remote_paths['remote_output_dir']}/",
        f"{out_eval}/",
    ]
    rc_out, _, err_out = await _run_remote_cmd(out_cmd, timeout_sec=900.0)
    if rc_out != 0:
        return False, f"output rsync failed: {err_out.strip()}"

    model_cmd = [
        "rsync",
        "-avz",
        "-e",
        ssh["rsync_ssh"],
        f"{ssh['target_ssh']}:{remote_paths['remote_model_dir']}/",
        f"{model_dir}/",
    ]
    rc_model, _, err_model = await _run_remote_cmd(model_cmd, timeout_sec=900.0)
    if rc_model != 0:
        return False, f"model rsync failed: {err_model.strip()}"
    return True, "ok"


async def _cancel_remote_slurm_if_needed(exp: Dict[str, Any]) -> None:
    if not _is_detached_remote_job(exp):
        return
    exp_id = str(exp.get("id") or "")
    cid = str(exp.get("container_id") or "")
    slurm_job_id = cid.split("slurm:", 1)[1].strip() if cid.startswith("slurm:") else ""
    if not slurm_job_id or not slurm_job_id.isdigit():
        return
    ssh = _build_remote_ssh(exp.get("config") or {})
    if not ssh:
        return
    rc, out, err = await _run_remote_cmd(
        ssh["ssh_prefix"] + ["bash -lc " + shlex.quote(f"scancel {slurm_job_id}")],
        timeout_sec=30.0,
    )
    if rc == 0:
        await metrics_streamer.publish_log(
            exp_id, {"message": f"Remote SLURM job {slurm_job_id} cancelled."}
        )
    else:
        msg = (err or out).strip()
        if msg:
            await metrics_streamer.publish_log(
                exp_id,
                {
                    "message": f"Warning: failed to cancel SLURM job {slurm_job_id}: {msg}"
                },
            )


async def _monitor_detached_remote_jobs(db_experiments: List[Dict[str, Any]]) -> None:
    now_ts = datetime.now(timezone.utc).timestamp()

    # 1. Identify all active detached remote experiments and their job IDs
    active_remote_exps = []
    for exp in db_experiments:
        exp_id = str(exp.get("id") or "")
        if not exp_id or not _is_detached_remote_job(exp):
            continue

        cid = str(exp.get("container_id") or "")
        slurm_job_id = (
            cid.split("slurm:", 1)[1].strip() if cid.startswith("slurm:") else ""
        )
        if not slurm_job_id or not slurm_job_id.isdigit():
            continue

        active_remote_exps.append((exp, slurm_job_id))

    if not active_remote_exps:
        return

    # 2. Group experiments by target_host
    grouped_hosts = {}
    for exp, jid in active_remote_exps:
        config = exp.get("config") or {}
        ssh = _build_remote_ssh(config)
        if not ssh:
            continue
        target_host = _get_remote_config_value(config, "target_host")
        if not target_host:
            continue

        if target_host not in grouped_hosts:
            grouped_hosts[target_host] = {"ssh": ssh, "jobs": []}
        grouped_hosts[target_host]["jobs"].append((exp, jid))

    # 3. Process each host in a batched manner
    for target_host, host_data in grouped_hosts.items():
        # Check if we should poll this host (rate limit)
        if now_ts - _detached_remote_last_poll.get(target_host, 0.0) < max(
            5, _DETACHED_REMOTE_MONITOR_SEC
        ):
            continue
        _detached_remote_last_poll[target_host] = now_ts

        ssh = host_data["ssh"]
        jobs_list = host_data["jobs"]

        # Query active jobs using squeue in a single command
        squeue_cmd = ssh["ssh_prefix"] + [
            "bash -lc " + shlex.quote("squeue -u $(whoami) -h -o '%i|%t'")
        ]
        rc, out, err = await _run_remote_cmd(squeue_cmd, timeout_sec=45.0)

        active_states = {}
        if rc == 0:
            for line in out.splitlines():
                line = line.strip()
                if "|" in line:
                    jid, state = line.split("|", 1)
                    active_states[jid.strip()] = normalize_slurm_state(state)
        else:
            print(
                f"[QueueMonitor] Warning: squeue failed on {target_host}: {err.strip()}",
                flush=True,
            )
            # If squeue failed (SSH timeout or connection drop), do not transition jobs
            # to avoid false cancellations. We will retry on the next cycle.
            continue

        # For jobs NOT returned by squeue, query sacct in a batch
        missing_jobs = [jid for exp, jid in jobs_list if jid not in active_states]
        sacct_states = {}
        if missing_jobs:
            jids_str = ",".join(missing_jobs)
            sacct_cmd = ssh["ssh_prefix"] + [
                "bash -lc "
                + shlex.quote(f"sacct -n -X -p -j {jids_str} --format=JobID,State")
            ]
            rc_acct, out_acct, err_acct = await _run_remote_cmd(
                sacct_cmd, timeout_sec=45.0
            )
            if rc_acct == 0:
                for line in out_acct.splitlines():
                    line = line.strip()
                    if "|" in line:
                        parts = line.split("|")
                        if len(parts) >= 2:
                            jid, state = parts[0].strip(), normalize_slurm_state(
                                parts[1]
                            )
                            if state.startswith("CANCEL"):
                                state = "CANCELLED"
                            sacct_states[jid] = state

        # Now map and reconcile status for each experiment on this host
        failed_states = {
            "FAILED",
            "TIMEOUT",
            "OUT_OF_MEMORY",
            "NODE_FAIL",
            "PREEMPTED",
            "BOOT_FAIL",
            "F",
            "TO",
            "NF",
        }
        cancelled_states = {"CANCELLED", "CA"}

        for exp, jid in jobs_list:
            exp_id = exp["id"]

            # Determine state: squeue -> sacct -> fallback
            if jid in active_states:
                state = active_states[jid]
            elif jid in sacct_states:
                state = sacct_states[jid]
            else:
                # Slurm accounting can lag immediately after sbatch returns.
                # Keep the current DB state until the next poll rather than
                # falsely cancelling a detached job that is still starting.
                state = "UNKNOWN"

            last_state = _detached_remote_last_state.get(exp_id, "")
            if state != last_state:
                _detached_remote_last_state[exp_id] = state
                await metrics_streamer.publish_log(
                    exp_id, {"message": f"SLURM state: {state}"}
                )

            is_running = state in {"RUNNING", "R", "COMPLETING", "CG"}
            is_queued = state in {
                "PENDING",
                "PD",
                "CONFIGURING",
                "CF",
                "SUSPENDED",
                "S",
            }
            is_completed = state in {"COMPLETED", "CD"}
            is_failed = state in failed_states
            is_cancelled = state in cancelled_states

            if state == "UNKNOWN":
                await metrics_streamer.publish_state(
                    exp_id,
                    {
                        "status": str(exp.get("status") or "queued").upper(),
                        "progress": 1.0,
                        "remote_state": state,
                    },
                )
                continue

            if is_running:
                if str(exp.get("status") or "").lower() != "running":
                    await _with_db_retry(
                        f"detached_remote_running:{exp_id}",
                        lambda eid=exp_id: update_experiment_status(eid, "running"),
                    )
                    exp["status"] = "running"
                await metrics_streamer.publish_state(
                    exp_id,
                    {"status": "RUNNING", "progress": 1.0, "remote_state": state},
                )

            elif is_queued:
                if str(exp.get("status") or "").lower() != "queued":
                    await _with_db_retry(
                        f"detached_remote_queued:{exp_id}",
                        lambda eid=exp_id: update_experiment_status(eid, "queued"),
                    )
                    exp["status"] = "queued"
                await metrics_streamer.publish_state(
                    exp_id, {"status": "QUEUED", "progress": 0.0, "remote_state": state}
                )

            elif is_completed:
                ok, msg = await _sync_remote_results_for_detached(exp)
                if ok:
                    from services.queue_telemetry import (
                        finalize_experiment_queue_telemetry,
                    )

                    config_path = os.path.join(
                        os.path.dirname(os.path.dirname(__file__)),
                        "data",
                        "simulations",
                        exp_id,
                        "experiment_config.json",
                    )
                    try:
                        evidence = await finalize_experiment_queue_telemetry(
                            exp_id,
                            exp.get("output_dirs") or [],
                            config_file=(
                                config_path if os.path.isfile(config_path) else None
                            ),
                        )
                        await metrics_streamer.publish_log(
                            exp_id,
                            {
                                "message": f"Publication evidence: verified {len(evidence)} queue telemetry artifact(s)."
                            },
                        )
                    except Exception as exc:
                        if _truthy(
                            (exp.get("config") or {}).get(
                                "publication_evidence_required", False
                            )
                        ):
                            ok = False
                            msg = f"required publication queue evidence is unavailable: {exc}"
                        else:
                            await metrics_streamer.publish_log(
                                exp_id,
                                {"message": f"Publication evidence warning: {exc}"},
                            )
                    if ok:
                        from services.run_provenance import finalize_run_provenance

                        output_dirs = exp.get("output_dirs") or []
                        first_output = next(
                            (
                                os.path.abspath(path)
                                for path in output_dirs
                                if path and os.path.isdir(path)
                            ),
                            None,
                        )
                        destination_root = (
                            os.path.dirname(first_output)
                            if first_output
                            else os.path.dirname(config_path)
                        )
                        try:
                            provenance_path = finalize_run_provenance(
                                experiment_id=exp_id,
                                output_dirs=output_dirs,
                                config_file=config_path,
                                payload=exp.get("config") or {},
                                repo_root=os.path.abspath(
                                    os.path.join(
                                        os.path.dirname(__file__), "..", "..", ".."
                                    )
                                ),
                                destination=os.path.join(
                                    destination_root, "provenance.json"
                                ),
                                publication_strict=_truthy(
                                    (exp.get("config") or {}).get(
                                        "publication_evidence_required", False
                                    )
                                ),
                            )
                            await metrics_streamer.publish_log(
                                exp_id,
                                {
                                    "message": f"Publication provenance: {provenance_path}"
                                },
                            )
                        except Exception as exc:
                            if _truthy(
                                (exp.get("config") or {}).get(
                                    "publication_evidence_required", False
                                )
                            ):
                                ok = False
                                msg = f"required publication provenance is unavailable: {exc}"
                            else:
                                await metrics_streamer.publish_log(
                                    exp_id,
                                    {
                                        "message": f"Publication provenance warning: {exc}"
                                    },
                                )
                if ok:
                    await _with_db_retry(
                        f"detached_remote_complete:{exp_id}",
                        lambda eid=exp_id: update_experiment_status(eid, "completed"),
                    )
                    exp["status"] = "completed"
                    await metrics_streamer.publish_log(
                        exp_id, {"message": "Remote outputs synced successfully."}
                    )
                    await metrics_streamer.publish_state(
                        exp_id, {"status": "completed", "progress": 100.0}
                    )
                    _detached_remote_sync_attempts.pop(exp_id, None)
                else:
                    attempt = _detached_remote_sync_attempts.get(exp_id, 0) + 1
                    _detached_remote_sync_attempts[exp_id] = attempt
                    await metrics_streamer.publish_log(
                        exp_id,
                        {
                            "message": f"Warning: remote result sync not ready (attempt {attempt}/{_DETACHED_REMOTE_SYNC_RETRIES}): {msg}"
                        },
                    )
                    if attempt >= max(1, _DETACHED_REMOTE_SYNC_RETRIES):
                        await _with_db_retry(
                            f"detached_remote_sync_failed:{exp_id}",
                            lambda eid=exp_id: update_experiment_status(eid, "failed"),
                        )
                        exp["status"] = "failed"
                        await metrics_streamer.publish_state(
                            exp_id,
                            {"status": "failed", "reason": "REMOTE_SYNC_FAILED"},
                        )

            elif is_cancelled:
                await _with_db_retry(
                    f"detached_remote_cancelled:{exp_id}",
                    lambda eid=exp_id: update_experiment_status(eid, "cancelled"),
                )
                exp["status"] = "cancelled"
                await metrics_streamer.publish_state(
                    exp_id, {"status": "cancelled", "reason": f"SLURM_{state}"}
                )

            elif is_failed:
                await _with_db_retry(
                    f"detached_remote_failed:{exp_id}",
                    lambda eid=exp_id, reason=f"SLURM_{state}": update_experiment_status(
                        eid, "failed", failure_reason=reason
                    ),
                )
                exp["status"] = "failed"
                await metrics_streamer.publish_state(
                    exp_id, {"status": "failed", "reason": f"SLURM_{state}"}
                )


def _load_stress_metrics_file(
    file_path: str, max_sim_time_sec: Optional[float] = None
) -> List[Dict[str, Any]]:
    """Load stress_test_metrics CSV into a list of dicts."""
    try:
        if not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
            return []
        df = pd.read_csv(file_path)
        if df.empty:
            return []
        # Defensive cap: never surface SimTime past configured simulation duration.
        if max_sim_time_sec is not None and "SimTime" in df.columns:
            try:
                max_t = float(max_sim_time_sec)
                if max_t > 0:
                    df["SimTime"] = (
                        pd.to_numeric(df["SimTime"], errors="coerce")
                        .fillna(0.0)
                        .clip(upper=max_t)
                    )
            except Exception:
                pass
        return df.to_dict(orient="records")
    except Exception:
        return []


def _sum_total_tasks(metrics_list: List[Dict[str, Any]]) -> int:
    """Compute total tasks from a metrics list."""
    total = 0
    for row in metrics_list:
        try:
            total += int(row.get("TotalTasks", 0))
        except Exception:
            continue
    return total


async def _poll_live_metrics(exp_id: str, out_eval: str) -> None:
    """Poll stress_test_metrics files and update metrics manager during runs."""
    last_path = None
    last_mtime = 0.0

    while True:
        exp = await experiment_cache.get(exp_id)
        if not exp or exp.get("status") != "running":
            break

        if not out_eval or not os.path.exists(out_eval):
            await asyncio.sleep(2)
            continue

        csv_files = [
            f
            for f in glob.glob(
                os.path.join(out_eval, "**", "stress_test_metrics_*.csv"),
                recursive=True,
            )
            if not os.path.basename(f).startswith("tmp_checkpoint_")
        ]
        if not csv_files:
            await asyncio.sleep(2)
            continue

        latest_csv = max(csv_files, key=os.path.getmtime)
        try:
            mtime = os.path.getmtime(latest_csv)
            if latest_csv == last_path and mtime <= last_mtime:
                await asyncio.sleep(2)
                continue

            max_sim_time_sec = None
            try:
                duration_min = exp.get("duration")
                if duration_min is not None:
                    max_sim_time_sec = float(duration_min) * 60.0
            except Exception:
                max_sim_time_sec = None

            metrics_list = _load_stress_metrics_file(
                latest_csv, max_sim_time_sec=max_sim_time_sec
            )
            if not metrics_list:
                await asyncio.sleep(2)
                continue

            current = metrics_manager.get_summary(exp_id)
            current_total = current.get("totalTasks", 0) if current else 0
            new_total = _sum_total_tasks(metrics_list)
            if new_total < current_total:
                await asyncio.sleep(2)
                continue

            metrics_manager.update_metrics(exp_id, metrics_list)
            last_path = latest_csv
            last_mtime = mtime
        except Exception:
            pass

        await asyncio.sleep(2)


async def broadcast_log(exp_id: str, line: str):
    """Broadcast log line to WebSocket clients and store in database."""
    message = f"[{exp_id}] {line}"
    print(message, flush=True)  # Always log to backend console

    # Store in database
    await experiment_cache.append_log(exp_id, line)

    # Broadcast to connected WebSockets
    for ws in list(connected_websockets):
        try:
            await ws.send_text(message)
        except Exception:
            connected_websockets.discard(ws)


def register_websocket(ws) -> None:
    """Register a new WebSocket connection."""
    connected_websockets.add(ws)
    websocket_experiments[ws] = set()


async def unregister_websocket(ws) -> None:
    """Unregister WebSocket and cleanup associated experiments."""
    connected_websockets.discard(ws)

    # Get experiments this websocket was watching
    watched_experiments = websocket_experiments.pop(ws, set())

    # Check if any running experiments should be stopped
    # Only stop if this was the last websocket watching
    for exp_id in watched_experiments:
        exp = await experiment_cache.get(exp_id)
        if exp and exp.get("status") == "running":
            # Check if any other websocket is still watching this experiment
            still_watched = any(
                exp_id in exps for other_ws, exps in websocket_experiments.items()
            )
            if not still_watched:
                print(
                    f"[{exp_id}] Last watcher disconnected, stopping experiment...",
                    flush=True,
                )
                await cancel_experiment(exp_id, reason="browser_disconnect")


def associate_websocket_with_experiment(ws, exp_id: str) -> None:
    """Associate a WebSocket with an experiment for cleanup tracking."""
    if ws in websocket_experiments:
        websocket_experiments[ws].add(exp_id)


async def _cleanup_simulation_processes(
    is_remote: bool = False, config: dict = None, tmux_session: str = None
) -> None:
    """Kill simulation processes. If tmux_session is provided, try to be specific."""
    try:
        if is_remote and config:
            bt = config.get("backend_target") or {}
            use_ssh_config = config.get("use_ssh_config") or bt.get(
                "use_ssh_config", False
            )
            target_host = config.get("target_host") or bt.get("target_host")
            target_pattern = tmux_session if tmux_session else "CES"
            kill_cmd = (
                f"pkill -9 -f '{target_pattern}' 2>/dev/null || true; "
                f"pkill -9 -f 'java.*{target_pattern}' 2>/dev/null || true; "
                f"pkill -9 -f 'mvn.*{target_pattern}' 2>/dev/null || true"
            )
            if use_ssh_config and target_host:
                force_kill_cmd = [
                    "ssh",
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    "-o",
                    "ConnectTimeout=10",
                    target_host,
                    kill_cmd,
                ]
            else:
                bastion_host = config.get("bastion_host")
                bastion_port = config.get("bastion_port")
                bastion_user = config.get("bastion_user")
                target_user = config.get("target_user")
                ssh_key_path = config.get("ssh_key_path")
                proxy_jump = f"{bastion_user}@{bastion_host}:{bastion_port}"
                target_ssh = f"{target_user}@{target_host}"
                ssh_key_abs_path = os.path.expanduser(ssh_key_path)
                force_kill_cmd = [
                    "ssh",
                    "-J",
                    proxy_jump,
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    "-o",
                    "ConnectTimeout=5",
                    "-i",
                    ssh_key_abs_path,
                    target_ssh,
                    kill_cmd,
                ]
            proc = await asyncio.create_subprocess_exec(*force_kill_cmd)
            await asyncio.wait_for(proc.wait(), timeout=10.0)
        else:
            # Local simulation processes
            target_pattern = tmux_session if tmux_session else "CES"
            proc = await asyncio.create_subprocess_shell(
                f"pkill -f '{target_pattern}' 2>/dev/null || true; "
                f"pkill -f 'java.*{target_pattern}' 2>/dev/null || true; "
                f"pkill -f 'mvn.*{target_pattern}' 2>/dev/null || true"
            )
            await asyncio.wait_for(proc.wait(), timeout=5.0)
    except asyncio.TimeoutError:
        print("Timeout killing simulation processes", flush=True)
    except Exception as e:
        print(f"Error killing simulation processes: {e}", flush=True)


def _cleanup_log_file(exp_id: str) -> None:
    """Remove temporary log file for an experiment."""
    log_file = f"/tmp/eisim_{exp_id}.log"
    try:
        if os.path.exists(log_file):
            os.remove(log_file)
    except Exception as e:
        print(f"Warning: Could not remove log file {log_file}: {e}", flush=True)


async def start_queue_worker():
    """Start-up logic for experiment management."""
    # Cleanup any stale experiments from previous crashes
    cleaned = await cleanup_stale_running_experiments()
    if cleaned > 0:
        print(
            f"Cleaned up {cleaned} stale running experiment(s) from previous session",
            flush=True,
        )

    # Load any running experiments into cache
    await experiment_cache.load_running_experiments()

    # Start background task to monitor database for updates from workers
    asyncio.create_task(_monitor_database_for_updates())


async def _monitor_database_for_updates():
    """
    Periodically poll the database for all active experiments (running or queued).
    Ensures the backend's in-memory cache stays in sync with changes made by workers.
    """
    from services.database import get_experiments_by_statuses

    while True:
        try:
            # Fetch all potentially active experiments from the DB.
            # Keep this high enough for large campaign submissions.
            db_experiments = await get_experiments_by_statuses(
                ["running", "queued"], limit=max(100, _ACTIVE_SYNC_LIMIT)
            )
            db_active_ids = {exp["id"] for exp in db_experiments if exp.get("id")}

            now_utc = datetime.now(timezone.utc)
            for db_exp in db_experiments:
                exp_id = db_exp.get("id")
                if not exp_id:
                    continue
                db_status = str(db_exp.get("status") or "").strip().lower()
                rq_status = (task_queue.get_job_status(exp_id) or "").strip().lower()
                is_detached_remote = _is_detached_remote_job(db_exp)

                created_at = _parse_db_timestamp(db_exp.get("created_at"))
                started_at = _parse_db_timestamp(db_exp.get("started_at"))
                age_sec = (now_utc - created_at).total_seconds() if created_at else None
                run_age_sec = (
                    (now_utc - started_at).total_seconds() if started_at else age_sec
                )

                reconciled_status: Optional[str] = None
                if db_status == "queued":
                    if rq_status == "started":
                        reconciled_status = "running"
                    elif rq_status in {"failed"}:
                        reconciled_status = "failed"
                    elif rq_status in {"cancelled", "canceled", "stopped"}:
                        reconciled_status = "cancelled"
                    elif rq_status == "finished":
                        # Defensive reconciliation for stale DB status.
                        reconciled_status = "completed"
                    elif (
                        not is_detached_remote
                        and not rq_status
                        and age_sec is not None
                        and age_sec > _RQ_MISSING_GRACE_SEC
                    ):
                        reconciled_status = "failed"
                elif db_status == "running":
                    if not is_detached_remote:
                        if rq_status in {"failed"}:
                            reconciled_status = "failed"
                        elif rq_status in {"cancelled", "canceled", "stopped"}:
                            reconciled_status = "cancelled"
                        elif rq_status == "finished":
                            reconciled_status = "completed"
                        elif rq_status == "queued":
                            # Rare but possible after worker restart.
                            reconciled_status = "queued"
                        elif (
                            not rq_status
                            and run_age_sec is not None
                            and run_age_sec > _RQ_MISSING_GRACE_SEC
                        ):
                            reconciled_status = "failed"

                if reconciled_status and reconciled_status != db_status:
                    await _with_db_retry(
                        f"reconcile_status:{exp_id}:{db_status}->{reconciled_status}",
                        lambda eid=exp_id, st=reconciled_status: update_experiment_status(
                            eid, st
                        ),
                    )
                    db_exp["status"] = reconciled_status
                    if reconciled_status == "failed":
                        await metrics_streamer.publish_state(
                            exp_id,
                            {
                                "status": "failed",
                                "reason": (
                                    "RQ_JOB_FAILED"
                                    if rq_status == "failed"
                                    else "RQ_JOB_MISSING"
                                ),
                            },
                        )

            # For detached remote SLURM jobs, monitor/sync status independently of RQ.
            await _monitor_detached_remote_jobs(db_experiments)

            async with experiment_cache._get_lock():
                for db_exp in db_experiments:
                    exp_id = db_exp["id"]
                    cached = experiment_cache._cache.get(exp_id)

                    if not cached:
                        # If it's running but not in cache, the worker likely picked up a job
                        # after a backend restart. Add it to cache.
                        experiment_cache._cache[exp_id] = db_exp
                    else:
                        # Sync status and output_dirs
                        if db_exp.get("status") != cached.get("status"):
                            cached["status"] = db_exp.get("status")
                        if db_exp.get("output_dirs") != cached.get("output_dirs"):
                            cached["output_dirs"] = db_exp.get("output_dirs")
                        if db_exp.get("container_id") != cached.get("container_id"):
                            cached["container_id"] = db_exp.get("container_id")

                # Drop stale cached "active" entries that are no longer active in DB.
                stale_ids = [
                    exp_id
                    for exp_id, cached in experiment_cache._cache.items()
                    if cached.get("status") in ("running", "queued")
                    and exp_id not in db_active_ids
                ]
                for exp_id in stale_ids:
                    experiment_cache._cache.pop(exp_id, None)
                    _detached_remote_last_poll.pop(exp_id, None)
                    _detached_remote_last_state.pop(exp_id, None)
                    _detached_remote_sync_attempts.pop(exp_id, None)

        except Exception as e:
            print(f"Error in _monitor_database_for_updates: {e}", flush=True)

        await asyncio.sleep(5)


async def shutdown():
    """Cleanup on server shutdown."""
    # Cancel all running experiments
    await cleanup_all_running_experiments(reason="shutdown")
    # Close database connection
    await close_connection()


async def enqueue_experiment(config: dict) -> str:
    """Enqueue a new experiment for execution via Redis/Docker."""
    exp_id = str(uuid.uuid4())
    normalized_config = _normalize_submission_labels(config)

    # Create in database (retry under cross-process SQLite contention)
    experiment = await _with_db_retry(
        f"create_experiment:{exp_id}",
        lambda: create_experiment(exp_id, normalized_config),
    )
    await experiment_cache.add(exp_id, experiment)

    # Setup canonical output tracking paths early for live monitoring.
    local_base = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    )
    local_outputs = os.path.join(local_base, "ces_output", "revision")
    path_info = _build_result_paths(local_outputs, normalized_config, exp_id)
    os.makedirs(path_info["output_dir"], exist_ok=True)
    os.makedirs(path_info["model_dir"], exist_ok=True)
    output_dirs = [
        path_info["output_dir"],
        path_info["output_dir"],
        path_info["model_dir"],
    ]
    # experiment_cache.update_output_dirs already persists to DB.
    await _with_db_retry(
        f"update_output_dirs:{exp_id}",
        lambda: experiment_cache.update_output_dirs(exp_id, output_dirs),
    )

    # Initialize metrics manager with output directory for checkpointing
    metrics_manager.create_experiment(exp_id, output_dir=path_info["output_dir"])

    # Use task_queue for execution (Redis/RQ -> Docker).
    try:
        task_queue.enqueue_simulation_job(exp_id, normalized_config)
    except Exception as redis_err:
        err_text = str(redis_err)
        print(
            f"WARN: Could not enqueue job {exp_id} to Redis — "
            f"marking experiment failed: {err_text}",
            flush=True,
        )
        await _with_db_retry(
            f"mark_dispatch_failed:{exp_id}",
            lambda: update_experiment_status(exp_id, "failed"),
        )
        try:
            await metrics_streamer.publish_log(
                exp_id, {"message": f"Queue dispatch failed: {err_text}"}
            )
            await metrics_streamer.publish_state(
                exp_id, {"status": "failed", "reason": "QUEUE_DISPATCH_FAILED"}
            )
        except Exception:
            pass

    return exp_id


async def get_experiment_status(exp_id: str) -> Optional[dict]:
    """Get experiment status and data."""
    exp = await experiment_cache.get(exp_id)
    if exp:
        # Get logs from Redis Streams (not SQLite)
        if "logs" not in exp or not exp["logs"]:
            exp["logs"] = await metrics_streamer.get_logs_for_experiment(exp_id)
        return exp

    # Fall back to database
    exp = await get_experiment(exp_id)
    if exp:
        # Get logs from Redis Streams
        exp["logs"] = await metrics_streamer.get_logs_for_experiment(exp_id)
    return exp


def get_experiment_status_sync(exp_id: str) -> Optional[dict]:
    """Synchronous wrapper for get_experiment_status (for non-async endpoints)."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # Create a new task and return a placeholder
            # This is a fallback - prefer using async version
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(asyncio.run, get_experiment_status(exp_id))
                return future.result(timeout=5.0)
        else:
            return loop.run_until_complete(get_experiment_status(exp_id))
    except Exception as e:
        print(f"Error in get_experiment_status_sync: {e}", flush=True)
        return None


async def get_all_experiments() -> List[dict]:
    """Get all experiments."""
    experiments = await db_get_all_experiments(limit=500)
    # Optionally add logs for recent experiments
    for exp in experiments:
        if exp.get("status") in ("running", "queued"):
            exp["logs"] = await metrics_streamer.get_logs_for_experiment(
                exp["id"], limit=100
            )
    return experiments


def get_all_experiments_sync() -> List[dict]:
    """Synchronous wrapper for get_all_experiments."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(asyncio.run, get_all_experiments())
                return future.result(timeout=10.0)
        else:
            return loop.run_until_complete(get_all_experiments())
    except Exception as e:
        print(f"Error in get_all_experiments_sync: {e}", flush=True)
        return []


def get_running_experiments() -> List[str]:
    """Get list of currently running experiment IDs."""
    return experiment_cache.get_running_ids()


async def cancel_experiment(exp_id: str, reason: str = "user_request") -> bool:
    """
    Cancel a running experiment and cleanup all resources.

    Args:
        exp_id: The experiment ID to cancel
        reason: Why the experiment is being cancelled ('user_request', 'browser_disconnect', 'shutdown')

    Returns:
        True if experiment was cancelled, False otherwise
    """
    exp = await experiment_cache.get(exp_id)
    if not exp or exp["status"] not in ("running", "queued"):
        return False

    config = exp.get("config", {})
    is_remote = config.get("target") == "remote"

    # Mark as cancelled immediately to stop the worker loop
    await experiment_cache.update_status(exp_id, "cancelled")

    # Detached remote SLURM jobs may no longer have a live local worker process.
    # Cancel the remote scheduler job explicitly when available.
    try:
        if not str(exp.get("container_id") or "").startswith("slurm:"):
            refreshed = await get_experiment(exp_id)
            if refreshed:
                exp = refreshed
        await _cancel_remote_slurm_if_needed(exp)
    except Exception as e:
        print(f"[{exp_id}] Warning cancelling remote SLURM job: {e}", flush=True)

    # 1. Kill the tail process first
    proc = experiment_processes.get(exp_id)
    if proc:
        try:
            parent = psutil.Process(proc.pid)
            for child in parent.children(recursive=True):
                try:
                    child.terminate()
                except psutil.NoSuchProcess:
                    pass

            try:
                parent.terminate()
            except psutil.NoSuchProcess:
                pass

            await asyncio.sleep(0.3)

            for child in parent.children(recursive=True):
                try:
                    child.kill()
                except psutil.NoSuchProcess:
                    pass
            try:
                parent.kill()
            except psutil.NoSuchProcess:
                pass
        except psutil.NoSuchProcess:
            pass
        except Exception as e:
            print(f"[{exp_id}] Warning during tail process cleanup: {e}", flush=True)

    # 2. Cancel the asyncio task if it's still running
    task = experiment_tasks.get(exp_id)
    if task and not task.done():
        task.cancel()
        experiment_tasks.pop(exp_id, None)

    # 3. Kill the tmux session
    tmux_session = exp.get("tmux_session") or experiment_tmux_sessions.get(exp_id)
    if tmux_session:
        await _cleanup_tmux_session(tmux_session, is_remote, config)
        experiment_tmux_sessions.pop(exp_id, None)

    # 4. Kill simulation processes (experiment specific if possible)
    await _cleanup_simulation_processes(is_remote, config, tmux_session)

    # 5. Cleanup log file
    _cleanup_log_file(exp_id)

    # Log the cancellation
    reason_msg = {
        "user_request": "Simulation stopped by user.",
        "browser_disconnect": "Simulation stopped due to browser disconnect.",
        "shutdown": "Simulation stopped due to server shutdown.",
    }.get(reason, f"Simulation stopped ({reason}).")

    await broadcast_log(exp_id, reason_msg)

    return True


async def cleanup_all_running_experiments(reason: str = "shutdown") -> int:
    """
    Cancel all running experiments. Called on server shutdown.

    Returns:
        Number of experiments cancelled
    """
    running_ids = get_running_experiments()
    cancelled_count = 0

    for exp_id in running_ids:
        try:
            if await cancel_experiment(exp_id, reason=reason):
                cancelled_count += 1
        except Exception as e:
            print(f"Error cancelling experiment {exp_id}: {e}", flush=True)

    return cancelled_count


async def get_resource_status() -> dict:
    """Get current resource usage status for monitoring/debugging."""
    running_experiments = get_running_experiments()
    summary = await get_experiments_summary()

    # Count tmux sessions
    tmux_sessions = len(experiment_tmux_sessions)

    # Count websockets
    ws_count = len(connected_websockets)

    # Count related processes
    related_processes = 0
    try:
        for proc in psutil.process_iter(["name", "cmdline"]):
            try:
                cmdline = " ".join(proc.info.get("cmdline") or [])
                if "ces" in cmdline.lower() or "eisim" in cmdline.lower():
                    related_processes += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except Exception:
        pass

    return {
        "running_experiments": len(running_experiments),
        "running_experiment_ids": running_experiments,
        "tmux_sessions": tmux_sessions,
        "websocket_connections": ws_count,
        "related_processes": related_processes,
        "total_experiments": summary.get("total", 0),
        "experiments_by_status": summary,
    }


async def clear_pending_experiments() -> dict:
    """
    Clear all pending (queued) experiments from the queue.
    This is an optimized bulk operation.
    """
    from services.database import bulk_update_experiment_status

    # 1. Clear the RQ queue in one operation
    cleared_count = task_queue.clear_all_queued_jobs()

    # 2. Update all statuses in database in one transaction
    db_count = await _with_db_retry(
        "bulk_update_experiment_status:queued->cancelled",
        lambda: bulk_update_experiment_status("cancelled", ["queued"]),
    )

    # 3. Clear cache - we can just reload running ones or clear all and let them lazy load
    # For pending ones, we just remove them.
    async with experiment_cache._get_lock():
        to_remove = [
            eid
            for eid, exp in experiment_cache._cache.items()
            if exp.get("status") == "queued"
        ]
        for eid in to_remove:
            experiment_cache._cache.pop(eid, None)

    return {"cleared": db_count, "rq_cleared": cleared_count, "status": "success"}


async def clear_all_incomplete_experiments() -> dict:
    """
    Clear all incomplete experiments (both pending and running) using bulk operations.
    """
    from services.database import bulk_update_experiment_status

    # 1. Clear all queued jobs from RQ first
    pending_result = await clear_pending_experiments()

    # 2. Identify running experiments
    running_ids = get_running_experiments()
    running_cancelled = 0

    # 3. Cancel running experiments (these still require individual cleanup for tmux/docker)
    # However, we can do them in parallel
    if running_ids:
        tasks = [cancel_experiment(eid, reason="bulk_clear") for eid in running_ids]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        running_cancelled = sum(1 for r in results if r is True)

    return {
        "pending_cleared": pending_result["cleared"],
        "running_cancelled": running_cancelled,
        "total_cleared": pending_result["cleared"] + running_cancelled,
        "status": "success",
    }


async def get_queue_stats() -> dict:
    """
    Get statistics about the current queue state.

    Returns:
        Dictionary with queue statistics
    """
    from services.database import get_experiments_summary

    summary = await get_experiments_summary()
    rq_queue_length = task_queue.get_queue_length()
    rq_active_workers = task_queue.count_active_workers()

    return {
        "rq_queue_length": rq_queue_length,
        "rq_active_workers": rq_active_workers,
        "queued_in_db": summary.get("queued", 0),
        "running": summary.get("running", 0),
        "completed": summary.get("completed", 0),
        "failed": summary.get("failed", 0),
        "cancelled": summary.get("cancelled", 0),
        "total": summary.get("total", 0),
    }
