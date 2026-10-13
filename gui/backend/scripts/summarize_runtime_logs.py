#!/usr/bin/env python3
"""
Summarize training vs evaluation stages and iterations from runtime_*.log files.

Example:
  python3 gui/backend/scripts/summarize_runtime_logs.py \
    EISim/EISim_output/revision
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List


ENTRYPOINT_RE = re.compile(
    r"Entrypoint config: pricing=(?P<pricing>[^,]+), action=(?P<action>[^,]+), seed=(?P<seed>\d+), is_rl=(?P<is_rl>\w+)")
DDPG_ROUNDS_RE = re.compile(r"DDPG training rounds configured:\s*(?P<rounds>\d+)")
EXP_ID_RE = re.compile(r"runtime_(?P<exp_id>[0-9a-f-]{8,}).log")
STAGE_TIMING_RE = re.compile(
    r"STAGE_TIMING "
    r"stage_dir=(\S+) "
    r"stage_label='([^']+)' "
    r"train=(\S+) "
    r"elapsed_s=([0-9.]+) "
    r"elapsed_min=([0-9.]+) "
    r"exit=(\d+)"
)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Summarize training vs evaluation stages and iterations from runtime logs",
    )
    p.add_argument(
        "paths",
        nargs="*",
        help="Log files or directories to scan. Defaults to EISim/EISim_output/revision",
    )
    p.add_argument(
        "--pattern",
        default="runtime_*.log",
        help="Glob pattern when scanning directories (default: runtime_*.log)",
    )
    p.add_argument(
        "--format",
        choices=("table", "json"),
        default="table",
        help="Output format (default: table)",
    )
    p.add_argument(
        "--full-path",
        action="store_true",
        help="Print full log path instead of basename",
    )
    return p.parse_args()


def _collect_logs(paths: List[str], pattern: str) -> List[Path]:
    logs: List[Path] = []
    if not paths:
        paths = ["EISim/EISim_output/revision"]

    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            logs.extend(sorted(path.rglob(pattern)))
        elif path.is_file():
            logs.append(path)
        else:
            print(f"Warning: path not found: {path}", file=sys.stderr)

    # De-duplicate while preserving order
    seen = set()
    unique: List[Path] = []
    for log in logs:
        key = str(log.resolve())
        if key in seen:
            continue
        seen.add(key)
        unique.append(log)
    return unique


def _extract_json_blocks(lines: List[str]) -> List[Dict[str, Any]]:
    blocks: List[Dict[str, Any]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if "JSON Content:" in line:
            start_idx = line.find("{")
            if start_idx == -1:
                i += 1
                continue
            buf: List[str] = []
            fragment = line[start_idx:]
            brace = fragment.count("{") - fragment.count("}")
            buf.append(fragment)
            i += 1
            while i < len(lines) and brace > 0:
                frag = lines[i]
                brace += frag.count("{") - frag.count("}")
                buf.append(frag)
                i += 1
            raw = "\n".join(buf)
            try:
                obj = json.loads(raw)
            except Exception:
                obj = None
            if isinstance(obj, dict):
                blocks.append(obj)
            continue
        i += 1
    return blocks


def _summarize_log(path: Path) -> Dict[str, Any]:
    text = path.read_text(errors="replace")
    lines = text.splitlines()

    entrypoint = None
    for line in lines:
        m = ENTRYPOINT_RE.search(line)
        if m:
            entrypoint = m.groupdict()
            break

    rounds = None
    m = DDPG_ROUNDS_RE.search(text)
    if m:
        rounds = int(m.group("rounds"))

    train_runs = len(re.findall(r"Running training", text))
    eval_runs = len(re.findall(r"Running evaluation", text))

    blocks = _extract_json_blocks(lines)
    train_iters: List[int] = []
    eval_iters: List[int] = []
    pricing_model = None
    execution_mode = None

    for obj in blocks:
        if pricing_model is None:
            pricing_model = obj.get("pricing_model") or obj.get("pricing", {}).get("model")
        if execution_mode is None:
            execution_mode = obj.get("execution_mode")
        exec_cfg = obj.get("execution", {}) if isinstance(obj.get("execution"), dict) else {}
        train = exec_cfg.get("train")
        iterations = exec_cfg.get("iterations")
        if train is True and isinstance(iterations, int):
            train_iters.append(iterations)
        elif train is False and isinstance(iterations, int):
            eval_iters.append(iterations)

    exp_id = None
    m = EXP_ID_RE.search(path.name)
    if m:
        exp_id = m.group("exp_id")

    # Parse per-stage wall times from STAGE_TIMING lines
    train_round_times_s: List[float] = []
    eval_time_s: float | None = None
    for line in lines:
        mt = STAGE_TIMING_RE.search(line)
        if not mt:
            continue
        stage_dir, _stage_label, train_str, elapsed_s_str, _elapsed_min_str, _exit = mt.groups()
        elapsed_s = float(elapsed_s_str)
        is_train = train_str.lower() == "true"
        if is_train and stage_dir.startswith("train_round_"):
            train_round_times_s.append(elapsed_s)
        elif not is_train and stage_dir == "eval_final":
            eval_time_s = elapsed_s

    round_mean_min: float | None = None
    round_std_min: float | None = None
    total_wall_min: float | None = None
    if train_round_times_s:
        import statistics
        mean_s = sum(train_round_times_s) / len(train_round_times_s)
        round_mean_min = mean_s / 60.0
        if len(train_round_times_s) > 1:
            round_std_min = statistics.stdev(train_round_times_s) / 60.0
        total_s = sum(train_round_times_s) + (eval_time_s or 0.0)
        total_wall_min = total_s / 60.0
    elif eval_time_s is not None:
        total_wall_min = eval_time_s / 60.0

    return {
        "log_path": str(path),
        "exp_id": exp_id,
        "pricing": (entrypoint or {}).get("pricing") or pricing_model,
        "action": (entrypoint or {}).get("action") or execution_mode,
        "train_runs": train_runs,
        "eval_runs": eval_runs,
        "train_iters": sorted(set(train_iters)),
        "eval_iters": sorted(set(eval_iters)),
        "ddpg_rounds_configured": rounds,
        "has_entrypoint": bool(entrypoint),
        # Timing fields (populated only if STAGE_TIMING lines are present)
        "rounds_timed": len(train_round_times_s),
        "round_wall_mean_min": round(round_mean_min, 2) if round_mean_min is not None else None,
        "round_wall_std_min": round(round_std_min, 2) if round_std_min is not None else None,
        "eval_wall_min": round(eval_time_s / 60.0, 2) if eval_time_s is not None else None,
        "total_wall_min": round(total_wall_min, 2) if total_wall_min is not None else None,
    }


def _format_iters(values: List[int]) -> str:
    if not values:
        return "-"
    return ",".join(str(v) for v in values)


def _print_table(rows: List[Dict[str, Any]], full_path: bool) -> None:
    headers = [
        "log",
        "exp_id",
        "pricing",
        "action",
        "train_runs",
        "eval_runs",
        "train_iters",
        "eval_iters",
        "ddpg_rounds",
        "rnd_timed",
        "rnd_mean_min",
        "rnd_std_min",
        "eval_min",
        "total_min",
    ]

    table: List[List[str]] = []
    for row in rows:
        log = row["log_path"] if full_path else Path(row["log_path"]).name
        table.append([
            log,
            row.get("exp_id") or "-",
            (row.get("pricing") or "-").strip(),
            (row.get("action") or "-").strip(),
            str(row.get("train_runs") or 0),
            str(row.get("eval_runs") or 0),
            _format_iters(row.get("train_iters") or []),
            _format_iters(row.get("eval_iters") or []),
            str(row.get("ddpg_rounds_configured") or "-"),
            str(row.get("rounds_timed") or "-"),
            str(row.get("round_wall_mean_min") or "-"),
            str(row.get("round_wall_std_min") or "-"),
            str(row.get("eval_wall_min") or "-"),
            str(row.get("total_wall_min") or "-"),
        ])

    widths = [len(h) for h in headers]
    for row in table:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))

    def _fmt_row(cells: Iterable[str]) -> str:
        return "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(cells))

    print(_fmt_row(headers))
    print(_fmt_row(["-" * w for w in widths]))
    for row in table:
        print(_fmt_row(row))


def main() -> int:
    args = parse_args()
    logs = _collect_logs(args.paths, args.pattern)
    if not logs:
        print("No runtime logs found.", file=sys.stderr)
        return 1

    summaries = [_summarize_log(p) for p in logs]

    if args.format == "json":
        print(json.dumps(summaries, indent=2, sort_keys=True))
        return 0

    _print_table(summaries, args.full_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
