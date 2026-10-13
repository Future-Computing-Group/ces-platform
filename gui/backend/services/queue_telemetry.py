"""Publication-grade queue telemetry analysis and provenance artifacts.

The Java simulator writes immutable-in-practice, append-complete CSV snapshots.
This module validates those snapshots, computes compact overload-window summaries,
and records SHA-256 provenance. Raw samples stay on disk; only summaries belong in
SQLite so that large replication campaigns remain inexpensive to query.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import tempfile
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean
from typing import Any, Iterable, Mapping, Sequence


QUEUE_SCHEMA_VERSION = 1
DEFAULT_MINIMUM_SAMPLES = 2
DEFAULT_POSITIVE_FRACTION = 0.8
DEFAULT_MINIMUM_QUEUE_MI = 1.0

_REQUIRED_COLUMNS = {
    "SchemaVersion",
    "Scenario",
    "LoadPattern",
    "SimTime",
    "LoadIntervalIndex",
    "LoadIntervalStart",
    "LoadIntervalEnd",
    "LoadMultiplier",
    "IsPeakLoad",
    "ScopeType",
    "ScopeId",
    "NodeCount",
    "QueuedTasks",
    "QueuedMi",
    "RunningTasks",
    "RunningMi",
    "ServiceCapacityMips",
    "CumulativeWaitingTime",
}


class QueueTelemetryError(ValueError):
    """Raised when queue evidence is absent, malformed, or inconsistent."""


@dataclass(frozen=True)
class QueueSample:
    schema_version: int
    scenario: str
    load_pattern: str
    sim_time: float
    interval_index: int
    interval_start: float
    interval_end: float
    load_multiplier: float
    is_peak_load: bool
    scope_type: str
    scope_id: str
    node_count: int
    queued_tasks: int
    queued_mi: float
    running_tasks: int
    running_mi: float
    service_capacity_mips: float
    cumulative_waiting_time: float


@dataclass(frozen=True)
class QueueScopeSummary:
    schema_version: int
    scenario: str
    load_pattern: str
    scope_type: str
    scope_id: str
    window_kind: str
    window_start: float
    window_end: float
    load_multiplier: float
    sample_count: int
    positive_queue_samples: int
    positive_queue_fraction: float
    average_queued_tasks: float
    maximum_queued_tasks: int
    average_queue_mi: float
    maximum_queue_mi: float
    average_running_tasks: float
    maximum_running_tasks: int
    average_running_mi: float
    maximum_running_mi: float
    average_service_capacity_mips: float
    waiting_time_increase: float
    evaluated_for_persistence: bool
    persistent_queue: bool | None
    minimum_samples: int
    minimum_positive_fraction: float
    minimum_queue_mi: float


@dataclass(frozen=True)
class QueueEvidenceArtifact:
    source_file: str
    source_sha256: str
    config_file: str | None
    config_sha256: str | None
    evidence_file: str
    evidence_sha256: str
    manifest_file: str
    summaries: tuple[QueueScopeSummary, ...]


def _finite_float(value: str, column: str, row_number: int) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise QueueTelemetryError(f"row {row_number}: {column} is not numeric") from exc
    if not math.isfinite(parsed):
        raise QueueTelemetryError(f"row {row_number}: {column} must be finite")
    return parsed


def _nonnegative_float(value: str, column: str, row_number: int) -> float:
    parsed = _finite_float(value, column, row_number)
    if parsed < 0:
        raise QueueTelemetryError(f"row {row_number}: {column} must be non-negative")
    return parsed


def _nonnegative_int(value: str, column: str, row_number: int) -> int:
    parsed = _nonnegative_float(value, column, row_number)
    if not parsed.is_integer():
        raise QueueTelemetryError(f"row {row_number}: {column} must be an integer")
    return int(parsed)


def _parse_bool(value: str, column: str, row_number: int) -> bool:
    normalized = str(value).strip().lower()
    if normalized in {"true", "1", "yes"}:
        return True
    if normalized in {"false", "0", "no"}:
        return False
    raise QueueTelemetryError(f"row {row_number}: {column} must be boolean")


def read_queue_samples(path: str | os.PathLike[str]) -> list[QueueSample]:
    """Read and fail-fast validate one canonical queue telemetry CSV."""
    source = Path(path).resolve()
    if not source.is_file():
        raise QueueTelemetryError(f"queue telemetry file not found: {source}")

    samples: list[QueueSample] = []
    with source.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = sorted(_REQUIRED_COLUMNS - set(reader.fieldnames or []))
        if missing:
            raise QueueTelemetryError(f"{source}: missing columns: {', '.join(missing)}")
        for row_number, row in enumerate(reader, start=2):
            version = _nonnegative_int(row["SchemaVersion"], "SchemaVersion", row_number)
            if version != QUEUE_SCHEMA_VERSION:
                raise QueueTelemetryError(
                    f"row {row_number}: unsupported queue schema {version}; expected {QUEUE_SCHEMA_VERSION}"
                )
            scenario = str(row["Scenario"]).strip()
            scope_type = str(row["ScopeType"]).strip()
            scope_id = str(row["ScopeId"]).strip()
            if not scenario or not scope_type or not scope_id:
                raise QueueTelemetryError(
                    f"row {row_number}: Scenario, ScopeType, and ScopeId are required"
                )
            interval_start = _nonnegative_float(row["LoadIntervalStart"], "LoadIntervalStart", row_number)
            interval_end = _nonnegative_float(row["LoadIntervalEnd"], "LoadIntervalEnd", row_number)
            if interval_end < interval_start:
                raise QueueTelemetryError(f"row {row_number}: load interval ends before it starts")
            samples.append(
                QueueSample(
                    schema_version=version,
                    scenario=scenario,
                    load_pattern=str(row["LoadPattern"]).strip() or "unknown",
                    sim_time=_nonnegative_float(row["SimTime"], "SimTime", row_number),
                    interval_index=_nonnegative_int(row["LoadIntervalIndex"], "LoadIntervalIndex", row_number),
                    interval_start=interval_start,
                    interval_end=interval_end,
                    load_multiplier=_nonnegative_float(row["LoadMultiplier"], "LoadMultiplier", row_number),
                    is_peak_load=_parse_bool(row["IsPeakLoad"], "IsPeakLoad", row_number),
                    scope_type=scope_type,
                    scope_id=scope_id,
                    node_count=_nonnegative_int(row["NodeCount"], "NodeCount", row_number),
                    queued_tasks=_nonnegative_int(row["QueuedTasks"], "QueuedTasks", row_number),
                    queued_mi=_nonnegative_float(row["QueuedMi"], "QueuedMi", row_number),
                    running_tasks=_nonnegative_int(row["RunningTasks"], "RunningTasks", row_number),
                    running_mi=_nonnegative_float(row["RunningMi"], "RunningMi", row_number),
                    service_capacity_mips=_nonnegative_float(
                        row["ServiceCapacityMips"], "ServiceCapacityMips", row_number
                    ),
                    cumulative_waiting_time=_nonnegative_float(
                        row["CumulativeWaitingTime"], "CumulativeWaitingTime", row_number
                    ),
                )
            )
    if not samples:
        raise QueueTelemetryError(f"{source}: no queue samples")
    return samples


def summarize_queue_samples(
    samples: Sequence[QueueSample],
    *,
    minimum_samples: int = DEFAULT_MINIMUM_SAMPLES,
    minimum_positive_fraction: float = DEFAULT_POSITIVE_FRACTION,
    minimum_queue_mi: float = DEFAULT_MINIMUM_QUEUE_MI,
) -> list[QueueScopeSummary]:
    """Summarize each scenario/scope, evaluating persistence only at peak load."""
    if minimum_samples < 1:
        raise QueueTelemetryError("minimum_samples must be at least one")
    if not 0.0 <= minimum_positive_fraction <= 1.0:
        raise QueueTelemetryError("minimum_positive_fraction must be between zero and one")
    if minimum_queue_mi < 0.0 or not math.isfinite(minimum_queue_mi):
        raise QueueTelemetryError("minimum_queue_mi must be finite and non-negative")

    grouped: dict[tuple[str, str, str], list[QueueSample]] = defaultdict(list)
    for sample in samples:
        grouped[(sample.scenario, sample.scope_type, sample.scope_id)].append(sample)

    summaries: list[QueueScopeSummary] = []
    for (scenario, scope_type, scope_id), group in sorted(grouped.items()):
        ordered = sorted(group, key=lambda sample: sample.sim_time)
        peak = [sample for sample in ordered if sample.is_peak_load and sample.load_multiplier > 1.0]
        evaluated = bool(peak)
        window = peak if peak else ordered
        positive = sum(sample.queued_mi >= minimum_queue_mi for sample in window)
        fraction = positive / len(window)
        persistent = (
            len(window) >= minimum_samples and fraction >= minimum_positive_fraction
            if evaluated
            else None
        )
        summaries.append(
            QueueScopeSummary(
                schema_version=QUEUE_SCHEMA_VERSION,
                scenario=scenario,
                load_pattern=window[0].load_pattern,
                scope_type=scope_type,
                scope_id=scope_id,
                window_kind="peak_load" if evaluated else "full_run_diagnostic",
                window_start=min(sample.interval_start if evaluated else sample.sim_time for sample in window),
                window_end=max(sample.interval_end if evaluated else sample.sim_time for sample in window),
                load_multiplier=max(sample.load_multiplier for sample in window),
                sample_count=len(window),
                positive_queue_samples=positive,
                positive_queue_fraction=fraction,
                average_queued_tasks=fmean(sample.queued_tasks for sample in window),
                maximum_queued_tasks=max(sample.queued_tasks for sample in window),
                average_queue_mi=fmean(sample.queued_mi for sample in window),
                maximum_queue_mi=max(sample.queued_mi for sample in window),
                average_running_tasks=fmean(sample.running_tasks for sample in window),
                maximum_running_tasks=max(sample.running_tasks for sample in window),
                average_running_mi=fmean(sample.running_mi for sample in window),
                maximum_running_mi=max(sample.running_mi for sample in window),
                average_service_capacity_mips=fmean(sample.service_capacity_mips for sample in window),
                waiting_time_increase=max(0.0, window[-1].cumulative_waiting_time - window[0].cumulative_waiting_time),
                evaluated_for_persistence=evaluated,
                persistent_queue=persistent,
                minimum_samples=minimum_samples,
                minimum_positive_fraction=minimum_positive_fraction,
                minimum_queue_mi=minimum_queue_mi,
            )
        )
    return summaries


def sha256_file(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, sort_keys=True, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def build_queue_evidence(
    source_file: str | os.PathLike[str],
    *,
    experiment_id: str | None = None,
    config_file: str | os.PathLike[str] | None = None,
    minimum_samples: int = DEFAULT_MINIMUM_SAMPLES,
    minimum_positive_fraction: float = DEFAULT_POSITIVE_FRACTION,
    minimum_queue_mi: float = DEFAULT_MINIMUM_QUEUE_MI,
) -> QueueEvidenceArtifact:
    """Validate one CSV and write a summary plus a checksum provenance manifest."""
    source = Path(source_file).resolve()
    config = Path(config_file).resolve() if config_file else None
    if config is not None and not config.is_file():
        raise QueueTelemetryError(f"configuration file not found: {config}")
    summaries = summarize_queue_samples(
        read_queue_samples(source),
        minimum_samples=minimum_samples,
        minimum_positive_fraction=minimum_positive_fraction,
        minimum_queue_mi=minimum_queue_mi,
    )
    generated_at = datetime.now(timezone.utc).isoformat()
    evidence_path = source.with_name(f"queue_evidence_{source.stem}.json")
    manifest_path = source.with_name(f"queue_evidence_manifest_{source.stem}.json")
    evidence = {
        "schema_version": QUEUE_SCHEMA_VERSION,
        "experiment_id": experiment_id,
        "generated_at_utc": generated_at,
        "source_file": str(source),
        "summaries": [asdict(summary) for summary in summaries],
    }
    _atomic_json(evidence_path, evidence)
    source_hash = sha256_file(source)
    config_hash = sha256_file(config) if config else None
    evidence_hash = sha256_file(evidence_path)
    manifest = {
        "schema_version": QUEUE_SCHEMA_VERSION,
        "experiment_id": experiment_id,
        "generated_at_utc": generated_at,
        "artifacts": {
            "queue_telemetry": {
                "path": str(source),
                "sha256": source_hash,
                "size_bytes": source.stat().st_size,
            },
            "experiment_config": (
                {"path": str(config), "sha256": config_hash, "size_bytes": config.stat().st_size}
                if config
                else None
            ),
            "queue_evidence": {
                "path": str(evidence_path),
                "sha256": evidence_hash,
                "size_bytes": evidence_path.stat().st_size,
            },
        },
        "persistence_rule": {
            "window": "configured peak-load interval only",
            "primary_measure": "queued_mi",
            "minimum_samples": minimum_samples,
            "minimum_positive_fraction": minimum_positive_fraction,
            "minimum_queue_mi": minimum_queue_mi,
        },
    }
    _atomic_json(manifest_path, manifest)
    return QueueEvidenceArtifact(
        source_file=str(source),
        source_sha256=source_hash,
        config_file=str(config) if config else None,
        config_sha256=config_hash,
        evidence_file=str(evidence_path),
        evidence_sha256=evidence_hash,
        manifest_file=str(manifest_path),
        summaries=tuple(summaries),
    )


def find_queue_telemetry_files(output_dirs: Iterable[str | os.PathLike[str]]) -> list[Path]:
    """Return canonical telemetry files from distinct output roots."""
    found: set[Path] = set()
    for output_dir in output_dirs:
        root = Path(output_dir).resolve()
        if not root.is_dir():
            continue
        found.update(path.resolve() for path in root.rglob("queue_telemetry_*.csv") if path.is_file())
    return sorted(found)


async def finalize_experiment_queue_telemetry(
    experiment_id: str,
    output_dirs: Iterable[str | os.PathLike[str]],
    *,
    config_file: str | os.PathLike[str] | None = None,
) -> list[QueueEvidenceArtifact]:
    """Create evidence artifacts and transactionally replace SQLite summaries."""
    files = find_queue_telemetry_files(output_dirs)
    if not files:
        raise QueueTelemetryError(f"no canonical queue telemetry found for experiment {experiment_id}")
    artifacts = [
        build_queue_evidence(path, experiment_id=experiment_id, config_file=config_file)
        for path in files
    ]
    rows: list[dict[str, Any]] = []
    for artifact in artifacts:
        for summary in artifact.summaries:
            row = asdict(summary)
            row.update(
                source_file=artifact.source_file,
                source_sha256=artifact.source_sha256,
                config_sha256=artifact.config_sha256,
                evidence_file=artifact.evidence_file,
                manifest_file=artifact.manifest_file,
            )
            rows.append(row)
    from services.database import replace_queue_summaries

    await replace_queue_summaries(experiment_id, rows)
    return artifacts
