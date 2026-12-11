from __future__ import annotations

import os
import json
import subprocess
import sys
import tempfile
import time as _time
import shutil
import errno
import csv
import re
import hashlib
import uuid
from copy import deepcopy
from pathlib import Path

JAVA_CLASSPATH = "/app/ces.jar:/app/lib/*"


CONTAINER_DATA_ROOT = (
    os.getenv("CES_CONTAINER_DATA_ROOT", "/tmp/ces").strip().rstrip("/") or "/tmp/ces"
)
ENTRYPOINT_VERSION = "2026-11-09_json_only"


def _get(config: dict, *keys, default=None):
    for key in keys:
        if key in config and config[key] is not None:
            return config[key]
    return default


# Simulator DDPG keys (camelCase) and their flat legacy spellings. Only keys the
# caller sets are passed on, so the simulator's own defaults apply to the rest.
_DDPG_KEYS = {
    "randomDecisionSteps": "random_decision_steps",
    "replayBufferSize": "replay_buffer_size",
    "batchSize": "batch_size",
    "discountFactor": "discount_factor",
    "learningRateActor": "learning_rate_actor",
    "learningRateCritic": "learning_rate_critic",
    "tau": "tau",
    "modelUpdates": "model_updates",
    "noiseSD": "noise_sd",
    "noiseDecay": "noise_decay",
}


def _legacy_ddpg_config(config: dict) -> dict:
    source = config.get("ddpg_config") or {}
    result = {}
    for camel, snake in _DDPG_KEYS.items():
        value = _get(source, camel, snake, default=config.get(f"ddpg_{snake}"))
        if value is not None:
            result[camel] = value
    return result


_PRICING_MODELS = {
    "DDPG": "DDPG",
    "STACKELBERG": "Stackelberg",
    "LYAPUNOV": "Lyapunov",
    "GREEDY": "Load-Proportional",
    "LOADPROPORTIONAL": "Load-Proportional",
    "FIXED": "Fixed",
    "FIXEDPRICE": "Fixed",
}


def _canonicalize_pricing_model(value, default="DDPG"):
    raw = str(value or "").strip()
    if not raw:
        return default
    token = raw.upper().replace(" ", "").replace("_", "").replace("-", "")
    if token not in _PRICING_MODELS:
        raise ValueError(
            f"Unknown pricing model {raw!r}; expected one of "
            "DDPG, Stackelberg, Lyapunov, Load-Proportional (Greedy), Fixed."
        )
    return _PRICING_MODELS[token]


def _java_pricing_model_token(value, default="DDPG"):
    canonical = _canonicalize_pricing_model(value, default=default)
    if canonical == "Load-Proportional":
        return "Greedy"
    return canonical


def _convert_to_json_config(config: dict) -> dict:
    topology = config.get("topology", "C")
    seed = int(config.get("seed", 42))
    hetero = config.get("heterogeneous", False)
    # Support both flat (pricing_model) and nested (pricing.model) keys
    pricing = config.get("pricing_model")
    if pricing is None and isinstance(config.get("pricing"), dict):
        pricing = config["pricing"].get("model")

    # Final fallback to DDPG if absolutely nothing found
    if pricing is None:
        pricing = "DDPG"
    pricing = _canonicalize_pricing_model(pricing, default="DDPG")
    duration = config.get("duration", 60)

    greedy_cfg = config.get("greedy_config") or {}

    result = {
        "version": "1.0",
        "simulation": {
            "duration": duration,
            "seed": seed,
        },
        "infrastructure": {
            "topology": topology,
            "heterogeneous": hetero,
            "serverCount": config.get("server_count", 20),
            "deviceCount": config.get("device_count", 1000),
        },
        "pricing": {
            "model": _canonicalize_pricing_model(pricing, default="DDPG"),
            "ddpg": _legacy_ddpg_config(config),
            "greedy": {
                "highThreshold": _get(
                    greedy_cfg, "highThreshold", "high_threshold", default=0.70
                ),
                "lowThreshold": _get(
                    greedy_cfg, "lowThreshold", "low_threshold", default=0.30
                ),
                "minimumPrice": _get(
                    greedy_cfg, "minimumPrice", "minimum_price", default=0.30
                ),
                "maximumPrice": _get(
                    greedy_cfg, "maximumPrice", "maximum_price", default=1.00
                ),
            },
            "lyapunov": {
                "v": _get(config.get("lyapunov_config") or {}, "v", default=10.0),
            },
        },
        "execution": {
            "train": config.get("action", config.get("execution_mode", "both"))
            in ("train", "both"),
        },
        "paths": {
            "outputFolder": f"{CONTAINER_DATA_ROOT}/ces_output/",
            "modelFolder": f"{CONTAINER_DATA_ROOT}/ces_models/",
        },
    }

    eval_seed_override = _get(config, "evaluation_seed", "evaluationSeed")
    if eval_seed_override is not None:
        result["simulation"]["evaluationSeed"] = int(eval_seed_override)

    print(f"_convert_to_json_config: pricing_model={pricing}", flush=True)

    infra_src = config.get("infrastructure", {})
    if isinstance(infra_src, dict):
        if infra_src.get("nodes"):
            result["infrastructure"]["nodes"] = infra_src["nodes"]
        if infra_src.get("links"):
            result["infrastructure"]["links"] = infra_src["links"]
        if infra_src.get("serverClasses"):
            result["infrastructure"]["serverClasses"] = infra_src["serverClasses"]
        if infra_src.get("deviceClasses"):
            result["infrastructure"]["deviceClasses"] = infra_src["deviceClasses"]
    if config.get("applications"):
        result["applications"] = config["applications"]
    if config.get("network"):
        result["network"] = config["network"]

    lp = config.get("_java_load_pattern")
    if lp:
        pairs = lp.split(",")
        multipliers = []
        intervals = []
        for pair in pairs:
            parts = pair.split(":")
            if len(parts) == 2:
                multipliers.append(float(parts[0]))
                intervals.append(float(parts[1]))
        result["loadPattern"] = {
            "multipliers": multipliers,
            "intervals": intervals,
        }

    return result


def _use_direct_json_config(config: dict) -> dict:
    """
    Use a proper JSON config (already has nodes/links/applications) directly.

    Overrides only the Docker-specific paths so the container uses the correct
    mounted directories. All topology and simulation data is preserved as-is.
    """
    json_config = dict(config)

    pricing = dict(json_config.get("pricing") or {})
    pricing["model"] = _canonicalize_pricing_model(pricing.get("model"), default="DDPG")
    json_config["pricing"] = pricing

    # Override paths to match Docker container mount points
    json_config["paths"] = {
        "outputFolder": f"{CONTAINER_DATA_ROOT}/ces_output/",
        "modelFolder": f"{CONTAINER_DATA_ROOT}/ces_models/",
    }

    return json_config


def _log_config_summary(json_config: dict, mode: str) -> None:
    """Print a structured summary of the config for debugging."""
    infra = json_config.get("infrastructure", {})
    nodes = infra.get("nodes", [])
    links = infra.get("links", [])
    server_classes = infra.get("serverClasses", [])
    device_classes = infra.get("deviceClasses", [])
    applications = json_config.get("applications", [])
    pricing = json_config.get("pricing", {})
    simulation = json_config.get("simulation", {})
    network = json_config.get("network", {})

    n_servers = sum(1 for n in nodes if n.get("type", "").upper() == "SERVER")
    n_aps = sum(1 for n in nodes if n.get("type", "").upper() == "AP")
    n_heads = sum(1 for n in nodes if n.get("isClusterHead") or n.get("isHead"))

    print(
        f"╔══ CONFIG SUMMARY ({mode}) ═══════════════════════════════════", flush=True
    )
    print(
        f"║  topology       : {infra.get('topology', '?')} | heterogeneous: {infra.get('heterogeneous', False)}",
        flush=True,
    )
    print(
        f"║  serverCount    : {infra.get('serverCount', '?')} (explicit) | deviceCount: {infra.get('deviceCount', '?')}",
        flush=True,
    )
    print(
        f"║  nodes          : {len(nodes)} total ({n_servers} servers, {n_aps} APs) | clusterHeads: {n_heads}",
        flush=True,
    )
    print(f"║  links          : {len(links)}", flush=True)
    print(
        f"║  serverClasses  : {len(server_classes)} — {[c.get('name','?') for c in server_classes] if server_classes else 'none (baseline only)'}",
        flush=True,
    )
    print(f"║  deviceClasses  : {len(device_classes)}", flush=True)
    print(
        f"║  applications   : {len(applications)} — {[a.get('name','?') for a in applications] if applications else 'NONE (will use default)'}",
        flush=True,
    )
    print(f"║  pricing.model  : {pricing.get('model', '?')}", flush=True)
    print(
        f"║  duration       : {simulation.get('duration', '?')} min | seed: {simulation.get('seed', '?')}",
        flush=True,
    )
    if network:
        wan = network.get("wan", {})
        print(
            f"║  network.wan bw : {wan.get('bandwidth', '?')} Mbps, latency: {wan.get('latency', '?')} ms",
            flush=True,
        )
    print(
        f"╚══════════════════════════════════════════════════════════════", flush=True
    )


def _run_java(args: list) -> int:
    """Run Java process and stream output; return exit code."""
    process = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    for line in iter(process.stdout.readline, ""):
        sys.stdout.write(line)
        sys.stdout.flush()
    process.wait()
    return process.returncode


def _append_stage_dir(base_path: str, stage_dir: str) -> str:
    """Append a stage subdirectory and keep trailing slash for Java path handling."""
    normalized = (base_path or "").rstrip("/")
    if not stage_dir:
        return f"{normalized}/"
    return f"{normalized}/{stage_dir}/"


def _expected_terminal_sim_time_seconds(json_config: dict) -> float:
    """Expected terminal simulation time in seconds (duration minutes * 60)."""
    simulation = (
        json_config.get("simulation", {})
        if isinstance(json_config.get("simulation"), dict)
        else {}
    )
    raw_duration_min = simulation.get("duration", 60)
    try:
        duration_min = float(raw_duration_min)
    except Exception:
        duration_min = 60.0
    return max(0.0, duration_min * 60.0)


def _expected_price_log_count(json_config: dict) -> int:
    """
    Infer a conservative, topology-aware minimum number of price logs per round.

    D topology: one agent per server.
    H topology: one agent per cluster head (prefer explicit node metadata).
    C topology: centralized pricing authority (single log stream).
    """
    infra_cfg = (
        json_config.get("infrastructure", {})
        if isinstance(json_config.get("infrastructure"), dict)
        else {}
    )
    topology = str(infra_cfg.get("topology", "")).strip().upper()
    try:
        server_count = max(0, int(infra_cfg.get("serverCount", 0)))
    except Exception:
        server_count = 0

    if topology == "D":
        return max(1, server_count) if server_count > 0 else 1

    if topology == "H":
        nodes = infra_cfg.get("nodes", [])
        head_count = 0
        if isinstance(nodes, list):
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                node_type = str(node.get("type", "")).strip().upper()
                is_head = bool(node.get("isClusterHead") or node.get("isHead"))
                if is_head and (not node_type or node_type == "SERVER"):
                    head_count += 1
        if head_count > 0:
            return head_count
        if server_count > 0:
            return max(1, server_count // 5)
        return 1

    if topology == "C":
        return 1

    return 1


_PARALLEL_SIMULATION_CSV = re.compile(r"Parallel_simulation_\d+\.csv")


def _is_simulation_csv(name: str) -> bool:
    """Return True for the main results CSV of a sequential or parallel run."""
    return name == "Sequential_simulation.csv" or bool(
        _PARALLEL_SIMULATION_CSV.fullmatch(name)
    )


def _iter_round_price_logs(output_dir: Path):
    """Yield price log CSV files under Pricelogs_* directories for a round output tree."""
    for csv_path in output_dir.rglob("*_log.csv"):
        if csv_path.parent.name.startswith("Pricelogs_"):
            yield csv_path


def _last_numeric_value_in_first_csv_column(csv_path: Path):
    """
    Return the last numeric value from the first CSV column, or None if unavailable.

    Price logs use simulation time as the first column.
    """
    last_value = None
    try:
        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            for row in reader:
                if not row:
                    continue
                cell = row[0].strip()
                if not cell:
                    continue
                try:
                    last_value = float(cell)
                except ValueError:
                    continue
    except Exception:
        return None
    return last_value


def _config_digest(json_config: dict) -> str:
    """
    SHA-256 of the configuration that determines a trained agent.

    Run-control keys (paths, execution mode, train flag, round count) and the
    evaluation seed are excluded, so a training run, its resumption with more
    rounds and its evaluation share one digest.
    """
    identity = deepcopy(json_config)
    for key in ("paths", "action", "execution_mode", "iterations", "train"):
        identity.pop(key, None)
    if isinstance(identity.get("execution"), dict):
        for key in ("mode", "train", "iterations"):
            identity["execution"].pop(key, None)
    if isinstance(identity.get("simulation"), dict):
        identity["simulation"].pop("evaluationSeed", None)
    payload = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _metadata_matches(metadata: dict, expected_metadata: dict | None) -> bool:
    if not expected_metadata:
        return True
    return all(metadata.get(key) == value for key, value in expected_metadata.items())


def _round_completion_evidence(output_base: str, stage_dir: str) -> dict:
    """
    Collect output evidence for one training round.

    Returns counts and the max terminal simulation timestamp inferred from
    available price logs.
    """
    output_dir = Path(_append_stage_dir(output_base, stage_dir).rstrip("/"))
    if not output_dir.exists():
        return {
            "output_exists": False,
            "sequential_csv_count": 0,
            "price_log_csv_count": 0,
            "max_terminal_sim_time_s": None,
        }

    sequential_csv_count = sum(
        1 for path in output_dir.rglob("*.csv") if _is_simulation_csv(path.name)
    )
    max_terminal_sim_time_s = None
    price_log_csv_count = 0
    for log_csv in _iter_round_price_logs(output_dir):
        price_log_csv_count += 1
        terminal_value = _last_numeric_value_in_first_csv_column(log_csv)
        if terminal_value is None:
            continue
        if max_terminal_sim_time_s is None or terminal_value > max_terminal_sim_time_s:
            max_terminal_sim_time_s = terminal_value

    return {
        "output_exists": True,
        "sequential_csv_count": sequential_csv_count,
        "price_log_csv_count": price_log_csv_count,
        "max_terminal_sim_time_s": max_terminal_sim_time_s,
    }


def _round_is_complete(
    model_base: str,
    output_base: str,
    stage_dir: str,
    *,
    expected_terminal_sim_time_s: float = 3600.0,
    expected_price_logs: int = 0,
    expected_metadata: dict | None = None,
) -> bool:
    """
    Return True if a training round has already been completed.
    Used for job resume after Slurm preemption or OOM kill.

    A round is considered complete when its results CSV exists
    (Sequential_simulation.csv, or Parallel_simulation_<id>.csv).
    If expected_price_logs is positive, price logs must also exist and reach the
    terminal simulation time. This lets logless training rounds resume correctly
    while keeping strict checks for stages that intentionally save price logs.
    With expected_metadata (for example the round seed and configuration digest),
    the round's round_metadata.json must record the same values.
    """
    evidence = _round_completion_evidence(output_base, stage_dir)
    if not evidence["output_exists"]:
        return False
    if expected_metadata:
        try:
            recorded = json.loads(
                _round_output_metadata_path(output_base, stage_dir).read_text(
                    encoding="utf-8"
                )
            )
        except (OSError, ValueError):
            return False
        if not isinstance(recorded, dict) or not _metadata_matches(
            recorded, expected_metadata
        ):
            return False
    if evidence["sequential_csv_count"] <= 0:
        return False
    if expected_price_logs <= 0:
        return True
    if evidence["price_log_csv_count"] < expected_price_logs:
        return False
    terminal_s = evidence["max_terminal_sim_time_s"]
    return terminal_s is not None and terminal_s + 1e-6 >= expected_terminal_sim_time_s


def _last_contiguous_completed_round(
    model_base: str,
    output_base: str,
    training_rounds: int,
    *,
    expected_terminal_sim_time_s: float,
    expected_price_logs: int,
    base_seed: int | None = None,
    config_sha256: str | None = None,
) -> int:
    """
    Return the highest contiguous completed round from round 1.

    With base_seed and config_sha256, a round counts only if its metadata records
    the seed base_seed + round - 1 and the same configuration digest.
    """
    last_complete = 0
    for round_no in range(1, training_rounds + 1):
        stage_dir = f"train_round_{round_no:03d}"
        if _round_is_complete(
            model_base,
            output_base,
            stage_dir,
            expected_terminal_sim_time_s=expected_terminal_sim_time_s,
            expected_price_logs=expected_price_logs,
            expected_metadata=_round_identity(base_seed, round_no, config_sha256),
        ):
            last_complete = round_no
            continue
        break
    return last_complete


def _round_identity(
    base_seed: int | None, round_no: int, config_sha256: str | None
) -> dict | None:
    if base_seed is None or config_sha256 is None:
        return None
    return {"seed": base_seed + round_no - 1, "config_sha256": config_sha256}


def _checkpoint_metadata_path(checkpoint_dir: Path) -> Path:
    return checkpoint_dir / "checkpoint_metadata.json"


def _read_checkpoint_metadata(checkpoint_dir: Path) -> dict:
    path = _checkpoint_metadata_path(checkpoint_dir)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_checkpoint_metadata(checkpoint_dir: Path, metadata: dict) -> None:
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    path = _checkpoint_metadata_path(checkpoint_dir)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    payload = (json.dumps(metadata, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with tmp.open("wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    try:
        directory_fd = os.open(checkpoint_dir, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        # Some filesystems do not support directory fsync. The atomic file replace
        # still prevents readers from observing a partial JSON document.
        pass


def _round_output_metadata_path(output_base: str, stage_dir: str) -> Path:
    return (
        Path(_append_stage_dir(output_base, stage_dir).rstrip("/"))
        / "round_metadata.json"
    )


def _write_round_output_metadata(
    output_base: str, stage_dir: str, metadata: dict
) -> None:
    path = _round_output_metadata_path(output_base, stage_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    tmp.replace(path)


_DDPG_REQUIRED_STATE_FILES = (
    "actor.zip",
    "critic.zip",
    "actor_target.zip",
    "critic_target.zip",
    "experience_replay.ser",
    "noise_coeff.dat",
)


def _checkpoint_scenario_names(checkpoint_dir: Path) -> list[str]:
    scenario_dirs = sorted(
        p.name for p in checkpoint_dir.glob("scenario_*") if p.is_dir()
    )
    if scenario_dirs:
        return scenario_dirs
    meta = _read_checkpoint_metadata(checkpoint_dir)
    scenario_name = str(meta.get("scenario_name", "") or "").strip()
    return [scenario_name] if scenario_name else []


def _iter_ddpg_agent_dirs(checkpoint_dir: Path) -> list[Path]:
    root_agent_dirs = []
    for child in sorted(checkpoint_dir.iterdir()) if checkpoint_dir.exists() else []:
        if not child.is_dir():
            continue
        if child.name.startswith("scenario_"):
            continue
        if child.name.startswith("server-") or child.name.startswith("dc"):
            root_agent_dirs.append(child)

    if root_agent_dirs:
        return root_agent_dirs

    nested_agent_dirs = []
    for scenario_dir in sorted(
        p for p in checkpoint_dir.glob("scenario_*") if p.is_dir()
    ):
        for server_dir in sorted(p for p in scenario_dir.iterdir() if p.is_dir()):
            nested_agent_dirs.append(server_dir)
    return nested_agent_dirs


def _ddpg_checkpoint_evidence(checkpoint_dir: Path) -> dict:
    server_dirs = _iter_ddpg_agent_dirs(checkpoint_dir)
    complete_server_dirs = []
    incomplete = {}
    for server_dir in server_dirs:
        missing = [
            name
            for name in _DDPG_REQUIRED_STATE_FILES
            if not (server_dir / name).is_file()
        ]
        if missing:
            incomplete[str(server_dir.relative_to(checkpoint_dir))] = missing
        else:
            complete_server_dirs.append(server_dir)
    return {
        "scenario_count": len(_checkpoint_scenario_names(checkpoint_dir)),
        "server_dir_count": len(server_dirs),
        "complete_server_dir_count": len(complete_server_dirs),
        "incomplete_server_dirs": incomplete,
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _checkpoint_state_file_records(checkpoint_dir: Path) -> list[dict]:
    records = []
    for server_dir in _iter_ddpg_agent_dirs(checkpoint_dir):
        for name in _DDPG_REQUIRED_STATE_FILES:
            path = server_dir / name
            if not path.is_file():
                continue
            records.append(
                {
                    "path": path.relative_to(checkpoint_dir).as_posix(),
                    "size_bytes": path.stat().st_size,
                    "sha256": _sha256_file(path),
                }
            )
    return sorted(records, key=lambda record: record["path"])


def _checkpoint_state_digest(records: list[dict]) -> str:
    payload = json.dumps(records, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _validate_checkpoint_manifest(
    checkpoint_dir: Path,
    expected_round: int | None = None,
    expected_metadata: dict | None = None,
) -> bool:
    metadata = _read_checkpoint_metadata(checkpoint_dir)
    if metadata.get("status") != "completed" or not metadata.get("generation_id"):
        return False
    if not _metadata_matches(metadata, expected_metadata):
        return False
    if expected_round is not None:
        try:
            if int(metadata.get("last_completed_round", -1)) != expected_round:
                return False
        except (TypeError, ValueError):
            return False

    declared = metadata.get("state_files")
    if not isinstance(declared, list) or not declared:
        return False
    for record in declared:
        if not isinstance(record, dict):
            return False
        relative = Path(str(record.get("path", "")))
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            return False
        path = checkpoint_dir / relative
        try:
            expected_size = int(record.get("size_bytes", -1))
        except (TypeError, ValueError):
            return False
        if not path.is_file() or path.stat().st_size != expected_size:
            return False
        if _sha256_file(path) != record.get("sha256"):
            return False

    observed = _checkpoint_state_file_records(checkpoint_dir)
    if observed != declared:
        return False
    return _checkpoint_state_digest(observed) == metadata.get("state_sha256")


def _checkpoint_state_is_complete(
    checkpoint_dir: Path,
    *,
    require_manifest: bool = False,
    expected_round: int | None = None,
    expected_metadata: dict | None = None,
) -> bool:
    evidence = _ddpg_checkpoint_evidence(checkpoint_dir)
    structurally_complete = (
        evidence["server_dir_count"] > 0
        and evidence["server_dir_count"] == evidence["complete_server_dir_count"]
    )
    if not structurally_complete:
        return False
    metadata_exists = _checkpoint_metadata_path(checkpoint_dir).is_file()
    if require_manifest or metadata_exists:
        return _validate_checkpoint_manifest(
            checkpoint_dir,
            expected_round=expected_round,
            expected_metadata=expected_metadata,
        )
    return True


def _restore_checkpoint_for_preceding_round(
    model_base: str,
    output_base: str,
    preceding_round: int,
    *,
    expected_terminal_sim_time_s: float,
    expected_price_logs: int,
    base_seed: int | None = None,
    config_sha256: str | None = None,
) -> bool:
    """
    Restore checkpoint to the model state of the round immediately before resume.

    Preferred source order:
    1) model/checkpoint_last_complete (with matching metadata),
    2) model/train_round_XXX snapshot for preceding round,
    3) live model/checkpoint if metadata says it matches preceding round.
    """
    if preceding_round <= 0:
        return True

    checkpoint_dir = Path(_append_stage_dir(model_base, "checkpoint").rstrip("/"))
    checkpoint_last_complete_dir = Path(
        _append_stage_dir(model_base, "checkpoint_last_complete").rstrip("/")
    )
    required_stage_dir = f"train_round_{preceding_round:03d}"
    expected_metadata = _round_identity(base_seed, preceding_round, config_sha256)

    if _checkpoint_state_is_complete(
        checkpoint_last_complete_dir,
        require_manifest=True,
        expected_round=preceding_round,
        expected_metadata=expected_metadata,
    ):
        print(
            f"RESUME: restoring checkpoint from checkpoint_last_complete "
            f"(round {preceding_round}).",
            flush=True,
        )
        _copy_model_snapshot(checkpoint_last_complete_dir, checkpoint_dir)
        return True

    round_snapshot_dir = Path(
        _append_stage_dir(model_base, required_stage_dir).rstrip("/")
    )
    if _checkpoint_state_is_complete(
        round_snapshot_dir,
        require_manifest=True,
        expected_round=preceding_round,
        expected_metadata=expected_metadata,
    ) and _round_is_complete(
        model_base,
        output_base,
        required_stage_dir,
        expected_terminal_sim_time_s=expected_terminal_sim_time_s,
        expected_price_logs=expected_price_logs,
        expected_metadata=expected_metadata,
    ):
        print(
            f"RESUME: restoring checkpoint from {required_stage_dir} snapshot.",
            flush=True,
        )
        _copy_model_snapshot(round_snapshot_dir, checkpoint_dir)
        return True

    if _checkpoint_state_is_complete(
        checkpoint_dir,
        require_manifest=True,
        expected_round=preceding_round,
        expected_metadata=expected_metadata,
    ):
        print(
            f"RESUME: using existing checkpoint metadata (round {preceding_round}).",
            flush=True,
        )
        return True

    print(
        f"ERROR: cannot restore checkpoint for preceding complete round {preceding_round}. "
        f"Missing/invalid checkpoint_last_complete and train_round snapshot.",
        flush=True,
    )
    return False


def _model_dir_has_actor(path: Path) -> bool:
    """Return True when a model directory contains at least one DDPG actor file."""
    return path.exists() and any(path.rglob("actor.zip"))


def _shutil_error_is_enospc(exc: shutil.Error) -> bool:
    """
    Detect ENOSPC from aggregated shutil.Error payload.

    shutil.copytree can raise shutil.Error containing a list of per-file errors,
    so ENOSPC may not surface as a direct OSError at call sites.
    """
    for arg in getattr(exc, "args", ()) or ():
        if not isinstance(arg, list):
            continue
        for entry in arg:
            if not isinstance(entry, tuple) or len(entry) < 3:
                continue
            err = entry[2]
            if isinstance(err, OSError) and err.errno == errno.ENOSPC:
                return True
            if "No space left on device" in str(err):
                return True
    return False


def _copy_model_snapshot(src: Path, dst: Path) -> None:
    """
    Copy model snapshot with lower temporary disk amplification.

    We avoid staging a full temporary duplicate tree because that can require
    ~2x extra free space and frequently fails on large checkpoints.
    """
    if not src.exists():
        return
    if dst.exists():
        shutil.rmtree(dst)
    try:
        shutil.copytree(src, dst)
    except shutil.Error as exc:
        if _shutil_error_is_enospc(exc):
            raise OSError(
                errno.ENOSPC, "No space left on device while copying model snapshot"
            ) from exc
        raise


def _replace_model_snapshot_from_copy(src: Path, dst: Path) -> None:
    """
    Replace a snapshot using a fully populated temporary directory first.

    This avoids leaving `dst` half-copied if copytree fails. The final directory
    swap is still a short rename window, but failures before that keep the old
    checkpoint intact.
    """
    if not src.exists():
        return
    parent = dst.parent
    parent.mkdir(parents=True, exist_ok=True)
    tmp = parent / f".{dst.name}.tmp-{os.getpid()}"
    old = parent / f".{dst.name}.old-{os.getpid()}"
    if tmp.exists():
        shutil.rmtree(tmp)
    if old.exists():
        shutil.rmtree(old)
    try:
        shutil.copytree(src, tmp)
        if _checkpoint_metadata_path(
            src
        ).is_file() and not _validate_checkpoint_manifest(tmp):
            raise RuntimeError(f"Copied checkpoint failed checksum validation: {tmp}")
        if dst.exists():
            dst.rename(old)
        tmp.rename(dst)
    except Exception:
        if not dst.exists() and old.exists():
            old.rename(dst)
        raise
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        if old.exists():
            shutil.rmtree(old, ignore_errors=True)


def _latest_completed_train_model_dir(
    model_base: str,
    output_base: str,
    max_round: int,
    *,
    expected_terminal_sim_time_s: float = 3600.0,
    expected_price_logs: int = 0,
):
    """Find the newest completed train_round_N directory that contains an actor."""
    for round_no in range(max_round, 0, -1):
        stage_dir = f"train_round_{round_no:03d}"
        model_dir = Path(_append_stage_dir(model_base, stage_dir).rstrip("/"))
        if _round_is_complete(
            model_base,
            output_base,
            stage_dir,
            expected_terminal_sim_time_s=expected_terminal_sim_time_s,
            expected_price_logs=expected_price_logs,
        ) and _model_dir_has_actor(model_dir):
            return model_dir
    return None


def _snapshot_policy() -> str:
    """Return round snapshot policy: 'all', 'final', or 'none'."""
    raw = os.getenv("CES_ROUND_MODEL_SNAPSHOTS", "final").strip().lower()
    if raw in {"all", "final", "none"}:
        return raw
    return "final"


def _keep_all_outputs() -> bool:
    """Return True when round output cleanup should be disabled."""
    raw = os.getenv("CES_KEEP_ALL_OUTPUTS", "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _should_save_round_snapshot(round_no: int, total_rounds: int) -> bool:
    policy = _snapshot_policy()
    if policy == "none":
        return False
    if policy == "all":
        return True
    return round_no == total_rounds


def _resume_start_round() -> int:
    """Return an explicit first training round from the launcher, if provided."""
    raw = os.getenv("CES_RESUME_START_ROUND", "").strip()
    if not raw:
        return 1
    try:
        value = int(raw)
    except ValueError:
        print(f"Warning: ignoring invalid CES_RESUME_START_ROUND={raw!r}", flush=True)
        return 1
    return max(1, value)


# Container-only DDPG training schedule keys under pricing.ddpg. They are read
# here and removed before the configuration reaches the simulator.
_DDPG_SCHEDULE_DEFAULTS = {
    "warmupRounds": 4,
    "postWarmupRandomDecisionSteps": 1,
    "trainingPriceLogRounds": [100],
}


def _ddpg_training_schedule(json_config: dict) -> dict:
    """Return the validated DDPG training schedule; raise ValueError if invalid."""
    ddpg = json_config.get("pricing", {}).get("ddpg")
    ddpg = ddpg if isinstance(ddpg, dict) else {}
    schedule = {
        key: ddpg.get(key, default) for key, default in _DDPG_SCHEDULE_DEFAULTS.items()
    }

    def _is_int(value) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)

    for key in ("warmupRounds", "postWarmupRandomDecisionSteps"):
        if not _is_int(schedule[key]) or schedule[key] < 0:
            raise ValueError(f"pricing.ddpg.{key} must be a non-negative integer")
    rounds = schedule["trainingPriceLogRounds"]
    if not isinstance(rounds, list) or not all(_is_int(r) and r >= 1 for r in rounds):
        raise ValueError(
            "pricing.ddpg.trainingPriceLogRounds must be a list of round numbers >= 1"
        )
    return schedule


def _eval_is_complete(output_base: str, expected_metadata: dict) -> bool:
    """
    Return True if eval_final holds a completed evaluation of this run: its
    metadata records completion with the expected values (seed, configuration
    digest, model source) and a results CSV exists under it.
    """
    eval_output = Path(_append_stage_dir(output_base, "eval_final").rstrip("/"))
    try:
        recorded = json.loads(
            _round_output_metadata_path(output_base, "eval_final").read_text(
                encoding="utf-8"
            )
        )
    except (OSError, ValueError):
        return False
    if not isinstance(recorded, dict) or recorded.get("status") != "completed":
        return False
    if not _metadata_matches(recorded, expected_metadata):
        return False
    return any(_is_simulation_csv(path.name) for path in eval_output.rglob("*.csv"))


def _run_json_stage(
    base_json_config: dict,
    java_opts: list,
    *,
    train: bool,
    run_seed: int,
    stage_dir: str,
    stage_label: str,
    model_source_dir: str = None,
) -> int:
    """
    Run one JSON-configured stage (train or eval) with isolated stage output/model paths.

    model_source_dir: if provided, the modelFolder is set to this subdirectory instead of
    stage_dir. This is used for eval_final when models were saved in the last training
    round folder (e.g. train_round_020) rather than in eval_final itself.
    """
    json_config = deepcopy(base_json_config)
    json_config.setdefault("execution", {})["train"] = bool(train)
    # Important: keep Java-side orchestration iterations deterministic per stage.
    json_config.setdefault("execution", {})["iterations"] = 1
    json_config.setdefault("simulation", {})["seed"] = int(run_seed)

    paths = json_config.setdefault("paths", {})
    output_base = paths.get("outputFolder", f"{CONTAINER_DATA_ROOT}/ces_output/")
    model_base = paths.get("modelFolder", f"{CONTAINER_DATA_ROOT}/ces_models/")
    paths["outputFolder"] = _append_stage_dir(output_base, stage_dir)
    # Use model_source_dir if provided so eval can load from the last training round
    # while writing output to stage_dir (eval_final).
    effective_model_dir = (
        model_source_dir if model_source_dir is not None else stage_dir
    )
    paths["modelFolder"] = _append_stage_dir(model_base, effective_model_dir)
    if model_source_dir is not None:
        print(
            f"Eval model source override: loading from '{model_source_dir}', "
            f"writing output to '{stage_dir}'",
            flush=True,
        )

    config_file = tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, prefix="ces_config_"
    )
    json.dump(json_config, config_file, indent=2)
    config_file.close()

    try:
        java_json_config = deepcopy(json_config)
        if not isinstance(java_json_config.get("pricing"), dict):
            java_json_config["pricing"] = {}
        java_json_config["pricing"]["model"] = _java_pricing_model_token(
            java_json_config.get("pricing", {}).get("model"),
            default="DDPG",
        )
        java_ddpg = java_json_config["pricing"].get("ddpg")
        if isinstance(java_ddpg, dict):
            for key in _DDPG_SCHEDULE_DEFAULTS:
                java_ddpg.pop(key, None)

        with open(config_file.name, "w") as rewritten:
            json.dump(java_json_config, rewritten, indent=2)

        print(f"Loading configuration from: {config_file.name}", flush=True)
        print(
            f"JSON pricing.model = {json_config.get('pricing', {}).get('model', 'UNSET')} "
            f"(java token: {java_json_config.get('pricing', {}).get('model', 'UNSET')})",
            flush=True,
        )
        print(f"  Stage output dir: {paths['outputFolder']}", flush=True)
        print(f"  Stage model dir:  {paths['modelFolder']}", flush=True)
        print(
            f"Running {stage_label} (JSON config): output={paths['outputFolder']} model={paths['modelFolder']}",
            flush=True,
        )
        args = (
            ["java"]
            + java_opts
            + [
                "-cp",
                JAVA_CLASSPATH,
                "fi.oulu.fcg.ces.Main",
                "--config",
                config_file.name,
            ]
        )
        t0 = _time.monotonic()
        exit_code = _run_java(args)
        elapsed_s = _time.monotonic() - t0
        print(
            f"STAGE_TIMING "
            f"stage_dir={stage_dir} "
            f"stage_label={stage_label!r} "
            f"train={train} "
            f"elapsed_s={elapsed_s:.2f} "
            f"elapsed_min={elapsed_s / 60:.3f} "
            f"exit={exit_code}",
            flush=True,
        )
        return exit_code
    finally:
        try:
            os.unlink(config_file.name)
        except Exception:
            pass


def _is_structured_config(config: dict) -> bool:
    """
    Return True for a structured simulator configuration (it has `version` or a
    `simulation` section), which is used as-is; flat legacy dictionaries are
    converted by _convert_to_json_config.
    """
    return isinstance(config, dict) and (
        "version" in config or isinstance(config.get("simulation"), dict)
    )


def _evaluation_seed_is_a_training_seed(eval_seed: int, seed_range) -> bool:
    """Print a configuration error and return True if eval_seed is in seed_range."""
    if not (
        isinstance(seed_range, list)
        and len(seed_range) == 2
        and seed_range[0] <= eval_seed <= seed_range[1]
    ):
        return False
    print(
        f"CES configuration error: evaluation seed {eval_seed} is one of the DDPG "
        f"training seeds {seed_range[0]}..{seed_range[1]} (seed + round - 1); set "
        "simulation.evaluationSeed outside this range.",
        file=sys.stderr,
        flush=True,
    )
    return True


def _run_json_config_mode(config: dict) -> int:
    """
    Run simulation using JSON config mode.

    This writes a config file and passes it to Java via --config flag.
    Detects whether the config is a proper JSON config (from ConfigAdapter)
    or a legacy flat dict, and handles each appropriately.
    """
    if _is_structured_config(config):
        json_config = _use_direct_json_config(config)
        print(
            f"Config format: proper JSON (version={config.get('version')})", flush=True
        )
    else:
        json_config = _convert_to_json_config(config)
        print(f"Config format: legacy flat dict (converted to JSON)", flush=True)

    # Extract action/mode (flat and nested formats). Without an
    # explicit mode, execution.train=false selects evaluation only.
    execution_section = (
        config.get("execution") if isinstance(config.get("execution"), dict) else {}
    )
    default_action = "eval" if execution_section.get("train") is False else "both"
    raw_action = config.get("action")
    if raw_action is None:
        raw_action = config.get("execution_mode")
    if raw_action is None:
        raw_action = execution_section.get("mode")
    action = default_action if raw_action is None else raw_action

    if action not in ("train", "eval", "both"):
        print(
            f"CES configuration error: execution mode must be train, eval or both, "
            f"got {action!r}",
            file=sys.stderr,
            flush=True,
        )
        return 2

    # Extract seed — handle both flat and nested formats
    seed = int(
        config.get(
            "seed",
            (
                config.get("simulation", {}).get("seed", 42)
                if isinstance(config.get("simulation"), dict)
                else 42
            ),
        )
    )

    java_opts = os.environ.get("JAVA_OPTS", "-Xmx4g").split()

    exit_code = 0

    if not isinstance(json_config.get("pricing"), dict):
        json_config["pricing"] = {}
    json_config["pricing"]["model"] = _canonicalize_pricing_model(
        json_config.get("pricing", {}).get("model"),
        default="DDPG",
    )

    config_sha256 = _config_digest(json_config)

    # Determine pricing model from the final JSON config
    pricing = json_config.get("pricing", {}).get("model", "DDPG")
    pricing_upper = pricing.upper()
    is_rl = pricing_upper == "DDPG"

    print(
        f"Entrypoint config: pricing={pricing}, action={action}, seed={seed}, is_rl={is_rl}",
        flush=True,
    )

    # Non-RL models don't have a meaningful train stage in this pipeline.
    if not is_rl and action in ("train", "both"):
        print(
            f"Note: {pricing} is non-RL. Forcing evaluation-only execution.", flush=True
        )
        action = "eval"

    execution_cfg = (
        json_config.get("execution", {})
        if isinstance(json_config.get("execution"), dict)
        else {}
    )
    raw_iterations = config.get("iterations", execution_cfg.get("iterations", 1))
    try:
        training_rounds = max(1, int(raw_iterations))
    except Exception:
        training_rounds = 1

    simulation_config = (
        json_config.get("simulation")
        if isinstance(json_config.get("simulation"), dict)
        else {}
    )
    raw_eval_seed = simulation_config.get("evaluationSeed")
    try:
        eval_seed = seed + 100 if raw_eval_seed is None else int(raw_eval_seed)
    except (TypeError, ValueError):
        print(
            f"CES configuration error: simulation.evaluationSeed must be an integer, "
            f"got {raw_eval_seed!r}",
            file=sys.stderr,
            flush=True,
        )
        return 2
    # Training round r uses seed + r - 1; the evaluation seed must lie outside
    # whenever evaluation will run against those training rounds.
    training_seed_range = None
    if action in ("train", "both") and is_rl:
        training_seed_range = [seed, seed + training_rounds - 1]
        if action == "both" and _evaluation_seed_is_a_training_seed(
            eval_seed, training_seed_range
        ):
            return 2

    # Training rounds (DDPG only): iterations controls number of sequential training rounds.
    if action in ("train", "both") and is_rl:
        print(f"{'='*60}", flush=True)
        print(
            f"DDPG TRAINING: {training_rounds} sequential round(s) configured",
            flush=True,
        )
        print(f"{'='*60}", flush=True)
        ddpg_cfg = json_config.get("pricing", {}).get("ddpg", {})
        try:
            schedule = _ddpg_training_schedule(json_config)
        except ValueError as exc:
            print(f"CES configuration error: {exc}", file=sys.stderr, flush=True)
            return 2
        warmup_rounds = schedule["warmupRounds"]
        output_base = json_config.get("paths", {}).get(
            "outputFolder", f"{CONTAINER_DATA_ROOT}/ces_output/"
        )
        model_base = json_config.get("paths", {}).get(
            "modelFolder", f"{CONTAINER_DATA_ROOT}/ces_models/"
        )
        checkpoint_dir = Path(_append_stage_dir(model_base, "checkpoint").rstrip("/"))
        checkpoint_next_dir = Path(
            _append_stage_dir(model_base, "checkpoint_next").rstrip("/")
        )
        checkpoint_last_complete_dir = Path(
            _append_stage_dir(model_base, "checkpoint_last_complete").rstrip("/")
        )
        expected_terminal_sim_time_s = _expected_terminal_sim_time_seconds(json_config)
        expected_price_logs = 0

        print(
            f"Round completion criteria: results CSV (Sequential_simulation.csv or "
            f"Parallel_simulation_<id>.csv) required. "
            f"Intermediate training price logs are intentionally optional "
            f"(terminal sim time target: {expected_terminal_sim_time_s:.1f}s).",
            flush=True,
        )

        last_contiguous_complete = _last_contiguous_completed_round(
            model_base,
            output_base,
            training_rounds,
            expected_terminal_sim_time_s=expected_terminal_sim_time_s,
            expected_price_logs=expected_price_logs,
            base_seed=seed,
            config_sha256=config_sha256,
        )
        first_incomplete_round = last_contiguous_complete + 1
        print(
            f"RESUME: last contiguous completed round={last_contiguous_complete}, "
            f"first incomplete round={first_incomplete_round}",
            flush=True,
        )

        resume_start_round = _resume_start_round()
        if resume_start_round > first_incomplete_round:
            print(
                f"ERROR: requested resume start round {resume_start_round} would skip "
                f"incomplete round {first_incomplete_round}. No-jump policy forbids this.",
                flush=True,
            )
            return 1
        if resume_start_round < first_incomplete_round:
            print(
                f"RESUME: requested start round {resume_start_round} ignored; "
                f"continuing from first incomplete round {first_incomplete_round}.",
                flush=True,
            )

        if first_incomplete_round > training_rounds:
            print(
                "RESUME: all training rounds already complete. Nothing to run.",
                flush=True,
            )
        else:
            if not _restore_checkpoint_for_preceding_round(
                model_base,
                output_base,
                first_incomplete_round - 1,
                expected_terminal_sim_time_s=expected_terminal_sim_time_s,
                expected_price_logs=expected_price_logs,
                base_seed=seed,
                config_sha256=config_sha256,
            ):
                return 1

        rounds_executed = 0
        for round_no in range(first_incomplete_round, training_rounds + 1):
            round_idx = round_no - 1
            round_seed = seed + round_idx
            stage_dir = f"train_round_{round_no:03d}"
            stage_label = f"training round {round_no}/{training_rounds}"
            round_cfg = deepcopy(json_config)
            # The first warmupRounds rounds use the configured randomDecisionSteps;
            # later rounds use postWarmupRandomDecisionSteps.
            if round_idx >= warmup_rounds:
                round_pricing = round_cfg.setdefault("pricing", {})
                if not isinstance(round_pricing.get("ddpg"), dict):
                    round_pricing["ddpg"] = {}
                round_pricing["ddpg"]["randomDecisionSteps"] = schedule[
                    "postWarmupRandomDecisionSteps"
                ]
            round_random_decision_steps = (
                round_cfg.get("pricing", {}).get("ddpg", {}).get("randomDecisionSteps")
                if isinstance(round_cfg.get("pricing", {}).get("ddpg"), dict)
                else None
            )

            save_training_logs = round_no in schedule["trainingPriceLogRounds"]
            # Disable intensive logs for intermediate training rounds to conserve files and space.
            # Keep logs for the trainingPriceLogRounds (default: round 100) for price inspection.
            round_cfg.setdefault("logging", {})["saveLog"] = save_training_logs
            round_cfg.setdefault("logging", {})["deepLogging"] = False
            if save_training_logs:
                print(
                    f"Training logs enabled for {stage_dir} (price-log inspection round).",
                    flush=True,
                )

            if round_no == 1 and isinstance(ddpg_cfg, dict):
                print(
                    f"DDPG warmup rounds=1..{warmup_rounds} randomDecisionSteps={ddpg_cfg.get('randomDecisionSteps', 'unset')}; "
                    f"later rounds randomDecisionSteps={schedule['postWarmupRandomDecisionSteps']}; "
                    f"price-log rounds={schedule['trainingPriceLogRounds']}",
                    flush=True,
                )
            print(f"{'='*60}", flush=True)
            print(
                f">>> STARTING {stage_label.upper()} (seed={round_seed}) <<<",
                flush=True,
            )
            print(f"{'='*60}", flush=True)
            if checkpoint_next_dir.exists():
                shutil.rmtree(checkpoint_next_dir)
            if checkpoint_dir.exists():
                _copy_model_snapshot(checkpoint_dir, checkpoint_next_dir)
            else:
                checkpoint_next_dir.mkdir(parents=True, exist_ok=True)

            # Write the next round into an isolated checkpoint directory. This
            # keeps the previous active checkpoint intact if Java crashes while
            # only some edge servers have saved their state.
            exit_code = _run_json_stage(
                round_cfg,
                java_opts,
                train=True,
                run_seed=round_seed,
                stage_dir=stage_dir,
                stage_label=stage_label,
                model_source_dir="checkpoint_next",
            )
            if exit_code != 0:
                print(
                    f"{stage_label.capitalize()} failed with exit code {exit_code}",
                    flush=True,
                )
                return exit_code

            if not _round_is_complete(
                model_base,
                output_base,
                stage_dir,
                expected_terminal_sim_time_s=expected_terminal_sim_time_s,
                expected_price_logs=expected_price_logs,
            ):
                evidence = _round_completion_evidence(output_base, stage_dir)
                print(
                    f"ERROR: {stage_label} exited 0 but output is incomplete under strict checks. "
                    f"evidence={evidence}. Stopping to avoid checkpoint drift.",
                    flush=True,
                )
                return 2

            round_model_dir = Path(_append_stage_dir(model_base, stage_dir).rstrip("/"))
            if _model_dir_has_actor(checkpoint_next_dir):
                model_evidence = _ddpg_checkpoint_evidence(checkpoint_next_dir)
                if not _checkpoint_state_is_complete(checkpoint_next_dir):
                    print(
                        f"ERROR: {stage_label} completed but checkpoint_next is incomplete. "
                        f"evidence={model_evidence}. Keeping prior checkpoint unchanged.",
                        flush=True,
                    )
                    return 3
                evidence = _round_completion_evidence(output_base, stage_dir)
                state_files = _checkpoint_state_file_records(checkpoint_next_dir)
                metadata = {
                    "schema_version": "2.0",
                    "entrypoint_version": ENTRYPOINT_VERSION,
                    "generation_id": str(uuid.uuid4()),
                    "status": "completed",
                    "pricing_model": pricing,
                    "action": action,
                    "training_rounds_configured": training_rounds,
                    "last_completed_round": round_no,
                    "stage_dir": stage_dir,
                    "stage_label": stage_label,
                    "seed": round_seed,
                    "config_sha256": config_sha256,
                    "training_seed_range": training_seed_range,
                    "evaluation_seed": eval_seed,
                    "warmup_rounds": warmup_rounds,
                    "random_decision_steps": round_random_decision_steps,
                    "save_training_logs": save_training_logs,
                    "expected_terminal_sim_time_s": expected_terminal_sim_time_s,
                    "observed_terminal_sim_time_s": evidence.get(
                        "max_terminal_sim_time_s"
                    ),
                    "expected_price_logs": expected_price_logs,
                    "observed_price_logs": evidence.get("price_log_csv_count"),
                    "observed_sequential_csv": evidence.get("sequential_csv_count"),
                    "output_dir": str(
                        Path(_append_stage_dir(output_base, stage_dir).rstrip("/"))
                    ),
                    "output_complete": True,
                    "checkpoint_server_dirs": model_evidence.get("server_dir_count"),
                    "checkpoint_complete_server_dirs": model_evidence.get(
                        "complete_server_dir_count"
                    ),
                    "checkpoint_complete": True,
                    "state_files": state_files,
                    "state_sha256": _checkpoint_state_digest(state_files),
                    "active_checkpoint_dir": str(checkpoint_dir),
                    "last_complete_checkpoint_dir": str(checkpoint_last_complete_dir),
                    "round_checkpoint_source_dir": str(checkpoint_next_dir),
                    "safe_resume_round": round_no + 1,
                    "safe_resume_source": "checkpoint_last_complete",
                    "updated_utc": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
                }
                _write_checkpoint_metadata(checkpoint_next_dir, metadata)
                if not _checkpoint_state_is_complete(
                    checkpoint_next_dir,
                    require_manifest=True,
                    expected_round=round_no,
                ):
                    print(
                        f"ERROR: {stage_label} checkpoint failed post-write checksum validation. "
                        "Keeping prior checkpoint unchanged.",
                        flush=True,
                    )
                    return 3

                # Promote only after the whole round output and all per-server
                # DDPG state files are present. checkpoint_last_complete is the
                # trusted resume source; checkpoint is the active source for the
                # next round.
                try:
                    _replace_model_snapshot_from_copy(
                        checkpoint_next_dir, checkpoint_last_complete_dir
                    )
                    _replace_model_snapshot_from_copy(
                        checkpoint_next_dir, checkpoint_dir
                    )
                except Exception as exc:
                    print(
                        f"ERROR: failed to promote complete checkpoint after {stage_label}: {exc}",
                        flush=True,
                    )
                    return 1
                _write_round_output_metadata(output_base, stage_dir, metadata)

                if _should_save_round_snapshot(round_no, training_rounds):
                    try:
                        _copy_model_snapshot(checkpoint_next_dir, round_model_dir)
                        print(
                            f"Saved DDPG model snapshot for {stage_label}: {round_model_dir} "
                            f"(policy={_snapshot_policy()})",
                            flush=True,
                        )
                    except OSError as exc:
                        if exc.errno == errno.ENOSPC:
                            print(
                                "Warning: skipped round model snapshot due to no space left on device. "
                                "Training checkpoint remains available for resume.",
                                flush=True,
                            )
                        else:
                            raise
                    except Exception as exc:
                        # Snapshot is auxiliary; do not kill the long training job.
                        print(
                            f"Warning: skipped round model snapshot due to unexpected error: {exc}. "
                            "Training checkpoint remains available for resume.",
                            flush=True,
                        )
                else:
                    print(
                        f"Round snapshot skipped for {stage_label} (policy={_snapshot_policy()}).",
                        flush=True,
                    )
            else:
                print(
                    f"ERROR: {stage_label} completed but checkpoint_next has no actor.zip. "
                    "Keeping prior checkpoint unchanged.",
                    flush=True,
                )
                return 3
            # Post-round cleanup to reduce file footprint and quota pressure.
            # We recursively find all files in the round output directory.
            # We keep ONLY:
            #   1) Sequential_simulation.csv or Parallel_simulation_<id>.csv
            #   2) Pricelogs_*/*_log.csv
            #   3) round_metadata.json
            # Everything else is deleted to reduce quota pressure.
            round_output_dir = Path(
                _append_stage_dir(output_base, stage_dir).rstrip("/")
            )
            if round_output_dir.exists() and _keep_all_outputs():
                print(
                    f"Keeping all intermediate files in {round_output_dir} "
                    "because CES_KEEP_ALL_OUTPUTS is enabled.",
                    flush=True,
                )
            elif round_output_dir.exists():
                print(
                    f"Cleaning up intermediate files in {round_output_dir} to conserve quota...",
                    flush=True,
                )
                for root, dirs, files in os.walk(str(round_output_dir), topdown=False):
                    for file in files:
                        keep_file = False
                        if _is_simulation_csv(file):
                            keep_file = True
                        elif (
                            file == "round_metadata.json"
                            and Path(root) == round_output_dir
                        ):
                            keep_file = True
                        elif file.endswith("_log.csv") and Path(root).name.startswith(
                            "Pricelogs_"
                        ):
                            keep_file = True
                        if not keep_file:
                            file_path = Path(root) / file
                            try:
                                file_path.unlink()
                            except Exception as exc:
                                print(
                                    f"Warning: could not delete file {file_path}: {exc}",
                                    flush=True,
                                )
                    for dir_name in dirs:
                        dir_path = Path(root) / dir_name
                        try:
                            # Only delete if empty
                            dir_path.rmdir()
                        except Exception:
                            pass

            print(f"{stage_label.capitalize()} completed successfully.", flush=True)
            rounds_executed += 1
        print(f"{'='*60}", flush=True)
        print(
            f"TRAINING SUMMARY: Executed {rounds_executed} round(s); "
            f"pre-existing contiguous complete rounds={last_contiguous_complete}.",
            flush=True,
        )
        print(f"{'='*60}", flush=True)

    # Evaluation run
    if action in ("eval", "both"):

        # For DDPG "both" mode: training saves actor/critic to train_round_N/.
        # The eval stage must load models from the LAST training round, not from
        # eval_final/ (which contains no model files). Without this fix,
        # DdpgPricingAgent.loadModelFromFile() returns null, leaving actor=null,
        # and the simulation crashes with a NullPointerException during inference.
        model_src = None
        if is_rl:
            model_base = json_config.get("paths", {}).get(
                "modelFolder", f"{CONTAINER_DATA_ROOT}/ces_models/"
            )
            output_base = json_config.get("paths", {}).get(
                "outputFolder", f"{CONTAINER_DATA_ROOT}/ces_output/"
            )
            expected_terminal_sim_time_s = _expected_terminal_sim_time_seconds(
                json_config
            )
            expected_price_logs = 0
            checkpoint_dir = Path(
                _append_stage_dir(model_base, "checkpoint").rstrip("/")
            )
            if _model_dir_has_actor(checkpoint_dir):
                model_src = "checkpoint"
            else:
                latest_snapshot = _latest_completed_train_model_dir(
                    model_base,
                    output_base,
                    training_rounds,
                    expected_terminal_sim_time_s=expected_terminal_sim_time_s,
                    expected_price_logs=expected_price_logs,
                )
                if latest_snapshot is not None:
                    model_src = latest_snapshot.name
                elif _model_dir_has_actor(Path(model_base.rstrip("/"))):
                    model_src = ""
                else:
                    print(
                        "Error: DDPG evaluation requested but no trained actor.zip exists in checkpoint "
                        "or completed train_round_* model snapshots.",
                        flush=True,
                    )
                    return 1

            model_dir = Path(_append_stage_dir(model_base, model_src).rstrip("/"))
            checkpoint_meta = _read_checkpoint_metadata(model_dir)
            if training_seed_range is None:
                # Eval-only: use the training seeds recorded with the model.
                recorded = checkpoint_meta.get("training_seed_range")
                training_seed_range = recorded if isinstance(recorded, list) else None
                if _evaluation_seed_is_a_training_seed(eval_seed, training_seed_range):
                    return 2

            # Ensure evaluation is deterministic by disabling random warmup steps
            eval_pricing = json_config.setdefault("pricing", {})
            if not isinstance(eval_pricing.get("ddpg"), dict):
                eval_pricing["ddpg"] = {}
            eval_pricing["ddpg"]["randomDecisionSteps"] = 0

            model_state_sha256 = checkpoint_meta.get("state_sha256")
            if not model_state_sha256:
                state_records = _checkpoint_state_file_records(model_dir)
                if state_records:
                    model_state_sha256 = _checkpoint_state_digest(state_records)
            model_last_completed_round = checkpoint_meta.get("last_completed_round")

            print(
                f"Eval will load DDPG actor from: {model_src} (randomDecisionSteps=0)",
                flush=True,
            )
        else:
            model_state_sha256 = None
            model_last_completed_round = None

        # Resume: skip eval if it already completed on a previous run.
        eval_out_base = json_config.get("paths", {}).get(
            "outputFolder", f"{CONTAINER_DATA_ROOT}/ces_output/"
        )
        eval_identity = {
            "seed": eval_seed,
            "config_sha256": config_sha256,
            "model_source": model_src,
        }
        if is_rl:
            eval_identity["model_state_sha256"] = model_state_sha256
            if model_last_completed_round is not None:
                eval_identity["model_last_completed_round"] = model_last_completed_round
        if _eval_is_complete(eval_out_base, eval_identity):
            print(
                f"RESUME: eval_final already complete for this configuration and seed "
                f"({eval_out_base}eval_final/). Skipping.",
                flush=True,
            )
            return exit_code

        # Ensure evaluation round saves full logs and price logs
        eval_cfg = deepcopy(json_config)
        eval_cfg.setdefault("logging", {})["saveLog"] = True

        exit_code = _run_json_stage(
            eval_cfg,
            java_opts,
            train=False,
            run_seed=eval_seed,
            stage_dir="eval_final",
            stage_label="evaluation",
            model_source_dir=model_src,
        )

        if exit_code != 0:
            print(f"Evaluation failed with exit code {exit_code}", flush=True)
        else:
            _write_round_output_metadata(
                eval_out_base,
                "eval_final",
                {
                    **eval_identity,
                    "status": "completed",
                    "stage_dir": "eval_final",
                    "evaluation_seed": eval_seed,
                    "training_seed_range": training_seed_range,
                    "pricing_model": pricing,
                    "entrypoint_version": ENTRYPOINT_VERSION,
                    "updated_utc": _time.strftime(
                        "%Y-%m-%dT%H:%M:%SZ", _time.gmtime()
                    ),
                },
            )
            print("Evaluation completed successfully.", flush=True)

    # Final summary
    stages_run = []
    if action in ("train", "both") and is_rl:
        stages_run.append(f"{training_rounds} training round(s)")
    if action in ("eval", "both"):
        stages_run.append("1 evaluation")
    print(f"{'='*60}", flush=True)
    print(
        f"ENTRYPOINT SUMMARY: {' + '.join(stages_run) if stages_run else 'no stages run'}",
        flush=True,
    )
    print(f"{'='*60}", flush=True)

    if not stages_run and exit_code == 0:
        print(
            f"CES configuration error: mode {action!r} ran no stage for pricing model {pricing!r}",
            file=sys.stderr,
            flush=True,
        )
        return 2

    return exit_code


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)
    print(f"CES_ENTRYPOINT_VERSION={ENTRYPOINT_VERSION}", flush=True)

    config_file = os.getenv("CES_CONFIG_FILE")
    try:
        if config_file:
            config = json.loads(Path(config_file).read_text(encoding="utf-8"))
        else:
            config_json = os.getenv("CES_CONFIG_JSON")
            if not config_json:
                raise ValueError("Set CES_CONFIG_FILE or CES_CONFIG_JSON.")
            config = json.loads(config_json)
        if not isinstance(config, dict):
            raise ValueError("CES configuration must be a JSON object.")
        pricing_section = config.get("pricing") if isinstance(config.get("pricing"), dict) else {}
        for pricing_value in (config.get("pricing_model"), pricing_section.get("model")):
            _canonicalize_pricing_model(pricing_value)
    except (OSError, ValueError) as exc:
        print(f"CES configuration error: {exc}", file=sys.stderr, flush=True)
        exit_code = 2
    else:
        exit_code = _run_json_config_mode(config)

    print(f"CES_FINISHED_{exit_code}", flush=True)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
