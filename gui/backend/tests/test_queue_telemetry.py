from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from services.queue_telemetry import (
    QueueTelemetryError,
    build_queue_evidence,
    read_queue_samples,
    summarize_queue_samples,
)


FIELDS = [
    "SchemaVersion", "Scenario", "LoadPattern", "SimTime", "LoadIntervalIndex",
    "LoadIntervalStart", "LoadIntervalEnd", "LoadMultiplier", "IsPeakLoad",
    "ScopeType", "ScopeId", "NodeCount", "QueuedTasks", "QueuedMi",
    "RunningTasks", "RunningMi", "ServiceCapacityMips", "CumulativeWaitingTime",
]


def _write_queue_csv(path: Path) -> None:
    common = {
        "SchemaVersion": 1,
        "Scenario": "scenario_HYBRID_EDGE_CLOUD_1000",
        "LoadPattern": "burst",
        "ScopeType": "system",
        "ScopeId": "all",
        "NodeCount": 21,
        "RunningTasks": 4,
        "RunningMi": 800.5,
        "ServiceCapacityMips": 20000,
    }
    rows = [
        {**common, "SimTime": 100, "LoadIntervalIndex": 0, "LoadIntervalStart": 0,
         "LoadIntervalEnd": 300, "LoadMultiplier": 1, "IsPeakLoad": False,
         "QueuedTasks": 0, "QueuedMi": 0, "CumulativeWaitingTime": 2},
        {**common, "SimTime": 350, "LoadIntervalIndex": 1, "LoadIntervalStart": 300,
         "LoadIntervalEnd": 600, "LoadMultiplier": 3, "IsPeakLoad": True,
         "QueuedTasks": 2, "QueuedMi": 100.25, "CumulativeWaitingTime": 10},
        {**common, "SimTime": 500, "LoadIntervalIndex": 1, "LoadIntervalStart": 300,
         "LoadIntervalEnd": 600, "LoadMultiplier": 3, "IsPeakLoad": True,
         "QueuedTasks": 4, "QueuedMi": 299.75, "CumulativeWaitingTime": 35},
        {**common, "SimTime": 700, "LoadIntervalIndex": 2, "LoadIntervalStart": 600,
         "LoadIntervalEnd": 900, "LoadMultiplier": 1, "IsPeakLoad": False,
         "QueuedTasks": 0, "QueuedMi": 0, "CumulativeWaitingTime": 36},
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def test_summary_uses_only_peak_load_and_queued_mi(tmp_path: Path) -> None:
    source = tmp_path / "queue_telemetry_case.csv"
    _write_queue_csv(source)

    summary = summarize_queue_samples(read_queue_samples(source))[0]

    assert summary.window_kind == "peak_load"
    assert summary.sample_count == 2
    assert summary.average_queue_mi == pytest.approx(200.0)
    assert summary.average_queued_tasks == pytest.approx(3.0)
    assert summary.waiting_time_increase == pytest.approx(25.0)
    assert summary.evaluated_for_persistence is True
    assert summary.persistent_queue is True


def test_evidence_manifest_hashes_raw_data_and_config(tmp_path: Path) -> None:
    source = tmp_path / "queue_telemetry_case.csv"
    config = tmp_path / "experiment_config.json"
    _write_queue_csv(source)
    config.write_text('{"loadPattern":{"pattern":"burst"}}\n', encoding="utf-8")

    artifact = build_queue_evidence(source, experiment_id="exp-1", config_file=config)
    manifest = json.loads(Path(artifact.manifest_file).read_text(encoding="utf-8"))

    assert len(artifact.source_sha256) == 64
    assert manifest["artifacts"]["queue_telemetry"]["sha256"] == artifact.source_sha256
    assert manifest["artifacts"]["experiment_config"]["sha256"] == artifact.config_sha256
    assert manifest["persistence_rule"]["window"] == "configured peak-load interval only"


def test_negative_queue_work_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "queue_telemetry_invalid.csv"
    _write_queue_csv(source)
    text = source.read_text(encoding="utf-8").replace(",100.25,", ",-100.25,", 1)
    source.write_text(text, encoding="utf-8")

    with pytest.raises(QueueTelemetryError, match="QueuedMi must be non-negative"):
        read_queue_samples(source)
