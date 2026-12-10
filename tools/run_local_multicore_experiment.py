#!/usr/bin/env python3
"""Run a bounded physical worker-count pilot on this computer (no core pinning)."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.local_concurrent_executor import LocalRunConfig, run_local_trace
from tools.application_payloads import fixture


# Publish evidence by replacing the completed temporary file. Readers should
# see a full JSON document even if a writer stops while writing the temporary file.
def write_json(path: Path, value: object) -> None:
    text = json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def host_identity() -> dict[str, Any]:
    sysctl: dict[str, str | None] = {}
    if sys.platform == "darwin":
        for key in (
            "machdep.cpu.brand_string",
            "hw.physicalcpu",
            "hw.logicalcpu",
            "hw.perflevel0.physicalcpu",
            "hw.perflevel1.physicalcpu",
        ):
            try:
                result = subprocess.run(
                    ["/usr/sbin/sysctl", "-n", key],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                sysctl[key] = result.stdout.strip() if result.returncode == 0 else None
            except (OSError, subprocess.TimeoutExpired):
                sysctl[key] = None
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": sys.version,
        "pythonExecutable": sys.executable,
        "logicalCpus": os.cpu_count(),
        "macHardware": sysctl,
        "controllerAffinity": (
            sorted(os.sched_getaffinity(0))
            if hasattr(os, "sched_getaffinity")
            else None
        ),
        "loadAverageBefore": (
            list(os.getloadavg()) if hasattr(os, "getloadavg") else None
        ),
        "corePlacement": "OS scheduled; distinct physical-core placement not verified",
        "exclusiveHostVerified": False,
    }


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument(
        "--output",
        required=True,
        type=Path,
        help="new output directory; never overwritten",
    )
    result.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4])
    result.add_argument("--tasks", type=int, default=24)
    result.add_argument(
        "--workload",
        choices=["scalar", "image", "compression", "object-retrieval"],
        default="scalar",
    )
    result.add_argument(
        "--size",
        type=int,
        default=1_048_576,
        help="fixture bytes; image uses side length",
    )
    result.add_argument("--seed", type=int, default=1)
    result.add_argument(
        "--arrival-interval",
        type=float,
        default=0.005,
        help="seconds; zero gives a simultaneous burst",
    )
    result.add_argument("--task-ram-mib", type=float, default=64)
    result.add_argument("--ram-budget-mib", type=float, default=256)
    result.add_argument(
        "--timeout", type=float, default=60, help="per trace, excluding process startup"
    )
    result.add_argument("--repetitions", type=int, default=2)
    result.add_argument(
        "--scheduler", choices=["shared", "separated"], default="shared"
    )
    result.add_argument(
        "--arrival-wait",
        choices=["event", "selector"],
        default="event",
        help="separated scheduler only; shared retains its original wait",
    )
    return result


def main(argv: Sequence[str] | None = None) -> int:
    cli = parser()
    args = cli.parse_args(argv)
    try:
        if args.scheduler == "shared" and args.arrival_wait != "event":
            raise ValueError("--arrival-wait selector requires --scheduler separated")
        if len(set(args.workers)) != len(args.workers):
            raise ValueError("worker counts must be unique")
        if not 1 <= args.repetitions <= 20:
            raise ValueError("repetitions outside 1..20")
        configs = [
            LocalRunConfig(
                workers=workers,
                tasks=args.tasks,
                workload=args.workload,
                size=args.size,
                seed=args.seed,
                arrival_interval_seconds=args.arrival_interval,
                task_ram_mib=args.task_ram_mib,
                ram_budget_mib=args.ram_budget_mib,
                timeout_seconds=args.timeout,
            )
            for workers in args.workers
        ]
        for config in configs:
            config.validate()
            # Traces are labelled by worker count, so every worker must be able to run.
            if config.workers * config.task_ram_mib > config.ram_budget_mib:
                raise ValueError(
                    f"--ram-budget-mib {config.ram_budget_mib:g} admits only "
                    f"{int(config.ram_budget_mib // config.task_ram_mib)} concurrent "
                    f"tasks of --task-ram-mib {config.task_ram_mib:g}, "
                    f"fewer than --workers {config.workers}"
                )
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=False)
    except (ValueError, OSError) as exc:
        cli.error(str(exc))

    source = output / "source"
    source.mkdir()
    hashes: dict[str, str] = {}
    body = fixture(args.workload, args.size, args.seed)
    (output / "fixture.bin").write_bytes(body)
    hashes["fixture.bin"] = hashlib.sha256(body).hexdigest()
    for name in (
        "linux_worker_affinity.py",
        "local_concurrent_executor.py",
        "server_timing/separated_local_executor.py",
        "run_local_multicore_experiment.py",
        "application_payloads.py",
        "campaign_fixtures.py",
    ):
        content = (ROOT / "tools" / name).read_bytes()
        (source / Path(name).name).write_bytes(content)
        hashes[f"source/{Path(name).name}"] = hashlib.sha256(content).hexdigest()
    order: list[tuple[int, LocalRunConfig]] = []
    rng = random.Random(args.seed)
    for repetition in range(1, args.repetitions + 1):
        block = list(configs)
        rng.shuffle(block)
        order.extend((repetition, config) for config in block)
    report: dict[str, Any] = {
        "schema": "ces-local-multicore-pilot/v1",
        "status": "RUNNING",
        "createdAtUtc": datetime.now(timezone.utc).isoformat(),
        "host": host_identity(),
        "interpretation": "physical OS-scheduled concurrency pilot; not CES prediction validation or proof of dedicated cores",
        "inputArtifact": "fixture.bin",
        "scheduler": args.scheduler,
        "arrivalWait": (
            args.arrival_wait if args.scheduler == "separated" else "shared-original"
        ),
        "runOrder": [
            {"repetition": repetition, "config": asdict(config)}
            for repetition, config in order
        ],
        "runs": [],
        "artifactSha256": hashes,
    }
    write_json(output / "report.json", report)
    try:
        for repetition, config in order:
            name = f"workers-{config.workers}-repeat-{repetition}.json"
            trace = run_local_trace(
                config, scheduler=args.scheduler, arrival_wait=args.arrival_wait
            )
            write_json(output / name, trace)
            hashes[name] = hashlib.sha256((output / name).read_bytes()).hexdigest()
            report["runs"].append(
                {
                    "artifact": name,
                    "workers": config.workers,
                    "repetition": repetition,
                    "status": trace["status"],
                    "summary": trace["summary"],
                }
            )
            write_json(output / "report.json", report)
            print(
                json.dumps(
                    {
                        "workers": config.workers,
                        "repetition": repetition,
                        "status": trace["status"],
                        "completed": trace["summary"]["successfulTaskCount"],
                        "peakOverlap": trace["summary"][
                            "maxOverlappingExecutionIntervals"
                        ],
                    }
                ),
                flush=True,
            )
            if trace["status"] != "SUCCESS":
                raise RuntimeError(trace["failureReason"])
        report["status"] = "SUCCESS"
    except (Exception, KeyboardInterrupt) as exc:
        report["status"] = "FAILED"
        report["failureReason"] = f"{type(exc).__name__}: {exc}"
    report["finishedAtUtc"] = datetime.now(timezone.utc).isoformat()
    write_json(output / "report.json", report)
    print(f"Report: {output / 'report.json'}", flush=True)
    return 0 if report["status"] == "SUCCESS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
