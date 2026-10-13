#!/usr/bin/env python3
"""
Non-mocked smoke runner for load patterns.

This script runs real Java simulations for selected load patterns using the
same backend config path (ConfigAdapter + topology generator) used by workers.
It validates that metrics files are produced and that load patterns materially
affect generated workload.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from glob import glob
from pathlib import Path
from typing import Dict, List, Sequence


BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent.parent
CES_ROOT = REPO_ROOT / "ces"
CES_SETTINGS_ROOT = REPO_ROOT / "ces_settings"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from services import topology_generator  # noqa: E402
from services.config_adapter import ConfigAdapter  # noqa: E402
from services.load_pattern_registry import get_pattern_presets  # noqa: E402


@dataclass
class SmokeResult:
    pattern: str
    generated_tasks: int
    successful_tasks: int
    failed_delay_tasks: int
    total_profit: float
    avg_user_utility: float
    active_ues: int
    output_dir: str
    summary_csv: str
    metrics_csv: str
    queue_telemetry_csv: str
    log_file: str


def _patterns_in_config_order() -> List[str]:
    # Preserve JSON file order (Python dict order is insertion order).
    return list(get_pattern_presets().keys())


def _resolve_patterns(arg_value: str) -> List[str]:
    available = _patterns_in_config_order()
    if not arg_value or arg_value.strip().lower() == "all":
        return available

    selected = [p.strip().lower() for p in arg_value.split(",") if p.strip()]
    invalid = [p for p in selected if p not in available]
    if invalid:
        raise ValueError(
            f"Unknown load patterns: {', '.join(invalid)}. "
            f"Available: {', '.join(available)}"
        )
    return selected


def _normalise_row_keys(row: Dict[str, str]) -> Dict[str, str]:
    return {str(k).strip(): v for k, v in row.items() if k is not None}


def _as_int(value: str, field_name: str) -> int:
    try:
        return int(float(str(value).strip()))
    except Exception as exc:
        raise ValueError(f"Invalid integer for '{field_name}': {value}") from exc


def _as_float(value: str, field_name: str) -> float:
    try:
        parsed = float(str(value).strip())
    except Exception as exc:
        raise ValueError(f"Invalid float for '{field_name}': {value}") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"Non-finite float for '{field_name}': {value}")
    return parsed


def _load_summary_row(summary_csv: Path) -> Dict[str, str]:
    with summary_csv.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        first = next(reader, None)
    if not first:
        raise ValueError(f"Summary CSV is empty: {summary_csv}")
    return _normalise_row_keys(first)


def _latest_dir(path: Path) -> Path:
    candidates = [p for p in path.iterdir() if p.is_dir()]
    if not candidates:
        raise FileNotFoundError(f"No simulation run directories under {path}")
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _find_required_outputs(pattern_out_dir: Path) -> tuple[Path, Path, Path, Path]:
    run_dir = _latest_dir(pattern_out_dir)

    summary_csv = run_dir / "Sequential_simulation.csv"
    if not summary_csv.exists():
        raise FileNotFoundError(f"Missing Sequential_simulation.csv in {run_dir}")

    metrics_candidates = [
        Path(p)
        for p in glob(str(run_dir / "stress_test_metrics_*.csv"))
        if not p.endswith(".tmp")
    ]
    if not metrics_candidates:
        raise FileNotFoundError(f"Missing stress_test_metrics_*.csv in {run_dir}")
    metrics_csv = max(metrics_candidates, key=lambda p: p.stat().st_mtime)

    queue_candidates = [
        Path(p)
        for p in glob(str(run_dir / "queue_telemetry_*.csv"))
        if not p.endswith(".tmp")
    ]
    if not queue_candidates:
        raise FileNotFoundError(f"Missing queue_telemetry_*.csv in {run_dir}")
    queue_csv = max(queue_candidates, key=lambda p: p.stat().st_mtime)

    return run_dir, summary_csv, metrics_csv, queue_csv


def _run_java_with_config(config_path: Path, log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "mvn",
        "-q",
        "exec:java",
        "-Dexec.mainClass=fi.oulu.fcg.ces.Main",
        f"-Dexec.args=--config {config_path}",
    ]
    with log_path.open("w", encoding="utf-8") as log_file:
        process = subprocess.run(
            command,
            cwd=str(CES_ROOT),
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
    if process.returncode != 0:
        raise RuntimeError(
            f"Java simulation failed for config {config_path}. "
            f"See log: {log_path}"
        )


def _resolve_settings_folder(topology: str, server_count: int) -> Path:
    top = (topology or "C").strip().upper()
    preferred = CES_SETTINGS_ROOT / f"settings_{top}_{server_count}servers"
    if preferred.exists():
        return preferred

    fallback = CES_SETTINGS_ROOT / f"settings_{top}_20servers"
    if fallback.exists():
        return fallback

    raise FileNotFoundError(
        f"No settings folder found for topology '{top}'. "
        f"Tried: {preferred} and {fallback}"
    )


def _build_java_config(
    *,
    pattern: str,
    duration_minutes: int,
    device_count: int,
    server_count: int,
    topology: str,
    pricing_model: str,
    seed: int,
    output_dir: Path,
    model_dir: Path,
) -> str:
    payload = {
        "topology": topology,
        "server_count": server_count,
        "device_count": device_count,
        "heterogeneous": False,
        "duration": duration_minutes,
        "iterations": 1,
        "execution_mode": "eval",
        "action": "eval",
        "pricing_model": pricing_model,
        "load_pattern": pattern,
        "seed": seed,
        "map_length": 1100,
        "map_width": 1100,
        "coverage_radius": 45,
        "link_strategy": "tree",
        "placement_strategy": "degree",
    }

    coords, servers, connections = topology_generator.generate_topology(
        width=payload["map_width"],
        length=payload["map_length"],
        coverage=payload["coverage_radius"],
        server_count=payload["server_count"],
        link_strategy=payload["link_strategy"],
        placement_strategy=payload["placement_strategy"],
    )

    config = ConfigAdapter.from_dict(payload)
    ConfigAdapter.from_topology_data(config, coords, servers, connections, None)

    settings_folder = _resolve_settings_folder(topology, server_count)
    config.paths.settingsFolder = str(settings_folder) + "/"
    config.paths.outputFolder = str(output_dir) + "/"
    config.paths.modelFolder = str(model_dir) + "/"
    config.paths.baseProperties = str(CES_SETTINGS_ROOT / "base_simulation_parameters.properties")

    return ConfigAdapter.to_json_for_java(config)


def _extract_result(
    pattern: str,
    run_dir: Path,
    summary_csv: Path,
    metrics_csv: Path,
    queue_csv: Path,
    log_file: Path,
) -> SmokeResult:
    row = _load_summary_row(summary_csv)
    return SmokeResult(
        pattern=pattern,
        generated_tasks=_as_int(row.get("Number of generated tasks", "0"), "Number of generated tasks"),
        successful_tasks=_as_int(row.get("Tasks successfully executed", "0"), "Tasks successfully executed"),
        failed_delay_tasks=_as_int(row.get("Tasks failed (delay)", "0"), "Tasks failed (delay)"),
        total_profit=_as_float(row.get("Total Profit", "0"), "Total Profit"),
        avg_user_utility=_as_float(row.get("Average User Utility", "0"), "Average User Utility"),
        active_ues=_as_int(row.get("Active UE Population", "0"), "Active UE Population"),
        output_dir=str(run_dir),
        summary_csv=str(summary_csv),
        metrics_csv=str(metrics_csv),
        queue_telemetry_csv=str(queue_csv),
        log_file=str(log_file),
    )


def _validate_results(results: Sequence[SmokeResult]) -> None:
    if not results:
        raise RuntimeError("No smoke results produced")

    generated_counts = {r.generated_tasks for r in results}
    if len(generated_counts) <= 1:
        raise RuntimeError(
            "All patterns produced the same generated task count. "
            "Load pattern effect is not observable."
        )

    for result in results:
        if result.generated_tasks <= 0:
            raise RuntimeError(f"Pattern '{result.pattern}' generated no tasks")
        if result.active_ues <= 0:
            raise RuntimeError(f"Pattern '{result.pattern}' reported non-positive active UE population")


def _write_summary(run_root: Path, results: Sequence[SmokeResult]) -> None:
    json_path = run_root / "summary.json"
    csv_path = run_root / "summary.csv"

    rows = [asdict(r) for r in results]
    with json_path.open("w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2)

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def _print_table(results: Sequence[SmokeResult]) -> None:
    print("")
    print("Pattern Smoke Results")
    print("pattern, generated_tasks, successful_tasks, failed_delay_tasks, total_profit, avg_user_utility, active_ues")
    for r in results:
        print(
            f"{r.pattern}, {r.generated_tasks}, {r.successful_tasks}, "
            f"{r.failed_delay_tasks}, {r.total_profit:.4f}, {r.avg_user_utility:.4f}, {r.active_ues}"
        )


def run_smoke(
    *,
    patterns: Sequence[str],
    duration_minutes: int,
    device_count: int,
    server_count: int,
    topology: str,
    pricing_model: str,
    seed: int,
    output_root: Path,
    run_id: str,
) -> List[SmokeResult]:
    run_root = output_root / run_id
    run_root.mkdir(parents=True, exist_ok=True)
    (run_root / "configs").mkdir(parents=True, exist_ok=True)
    (run_root / "logs").mkdir(parents=True, exist_ok=True)

    results: List[SmokeResult] = []
    for idx, pattern in enumerate(patterns):
        pattern_seed = seed + idx
        pattern_out_dir = run_root / "outputs" / pattern
        pattern_model_dir = run_root / "models" / pattern
        pattern_out_dir.mkdir(parents=True, exist_ok=True)
        pattern_model_dir.mkdir(parents=True, exist_ok=True)

        config_json = _build_java_config(
            pattern=pattern,
            duration_minutes=duration_minutes,
            device_count=device_count,
            server_count=server_count,
            topology=topology,
            pricing_model=pricing_model,
            seed=pattern_seed,
            output_dir=pattern_out_dir,
            model_dir=pattern_model_dir,
        )
        config_path = run_root / "configs" / f"{pattern}.json"
        config_path.write_text(config_json, encoding="utf-8")

        log_path = run_root / "logs" / f"{pattern}.log"
        print(f"[{pattern}] running...")
        _run_java_with_config(config_path, log_path)
        run_dir, summary_csv, metrics_csv, queue_csv = _find_required_outputs(pattern_out_dir)
        result = _extract_result(pattern, run_dir, summary_csv, metrics_csv, queue_csv, log_path)
        results.append(result)
        print(
            f"[{pattern}] done: generated_tasks={result.generated_tasks}, "
            f"profit={result.total_profit:.4f}, utility={result.avg_user_utility:.4f}"
        )

    _validate_results(results)
    _write_summary(run_root, results)
    print(f"\nArtifacts: {run_root}")
    _print_table(results)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run non-mocked short smoke simulations across load patterns."
    )
    parser.add_argument(
        "--patterns",
        type=str,
        default="all",
        help="Comma-separated patterns or 'all' (default).",
    )
    parser.add_argument("--duration-minutes", type=int, default=1)
    parser.add_argument("--device-count", type=int, default=300)
    parser.add_argument("--server-count", type=int, default=8)
    parser.add_argument("--topology", type=str, default="C")
    parser.add_argument("--pricing-model", type=str, default="Stackelberg")
    parser.add_argument("--seed", type=int, default=1234)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=REPO_ROOT / "ces_output" / "revision" / "smoke_runs",
    )
    parser.add_argument(
        "--run-id",
        type=str,
        default=datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"),
    )

    args = parser.parse_args()

    if args.duration_minutes <= 0:
        raise ValueError("--duration-minutes must be > 0")
    if args.device_count <= 0:
        raise ValueError("--device-count must be > 0")
    if args.server_count <= 0:
        raise ValueError("--server-count must be > 0")

    patterns = _resolve_patterns(args.patterns)
    print(f"Patterns: {', '.join(patterns)}")

    run_smoke(
        patterns=patterns,
        duration_minutes=args.duration_minutes,
        device_count=args.device_count,
        server_count=args.server_count,
        topology=args.topology,
        pricing_model=args.pricing_model,
        seed=args.seed,
        output_root=args.output_root,
        run_id=args.run_id,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
