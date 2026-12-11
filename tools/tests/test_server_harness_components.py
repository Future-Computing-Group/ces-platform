"""Unit and integration tests for server-harness instrumentation, fixtures, and contracts."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from tools.application_payloads import execute, fixture, measured_execute
from tools.campaign_fixtures import IMAGE_VERSION, campaign_fixture
from tools.deferred_validation import CONTRACT as DEFERRED_CONTRACT, audit as audit_deferred
from tools.local_concurrent_executor import LocalRunConfig, run_local_trace
from tools.poll_window_contract import (
    PollWindowIndex,
    SCHEMA as POLL_SCHEMA,
    require_single_observation_contract,
)
from tools.server_timing.bounded_component_recorder import BoundedComponentRecorder


@pytest.mark.parametrize(
    "workload,size",
    [
        ("scalar", 1024),
        ("image", 32),
        ("compression", 4096),
        ("object-retrieval", 4096),
    ],
)
def test_application_payloads_deterministic_and_measured(
    workload: str, size: int
) -> None:
    body = fixture(workload, size, seed=7)
    assert body == fixture(workload, size, seed=7)
    expected = execute(workload, body)
    actual, obs = measured_execute(workload, body, submitted=0.0)
    assert actual == expected
    assert obs["inputBytes"] == len(body)
    assert obs["outputBytes"] == len(expected)
    assert obs["serviceElapsedSeconds"] >= 0.0
    assert obs["processCpuSeconds"] >= 0.0
    assert obs["workerFinishedMonotonicSeconds"] >= obs["workerStartedMonotonicSeconds"]


def test_campaign_fixtures_versioned_image() -> None:
    legacy = campaign_fixture("image", 16, seed=3, version="legacy-v1")
    shake = campaign_fixture("image", 16, seed=3, version=IMAGE_VERSION)
    assert len(legacy) == len(shake) == 8 + 16 * 16
    assert legacy != shake
    assert shake == campaign_fixture("image", 16, seed=3, version=IMAGE_VERSION)
    with pytest.raises(ValueError):
        campaign_fixture("scalar", 64, seed=1, version=IMAGE_VERSION)


def test_bounded_component_recorder_export_and_overflow() -> None:
    recorder = BoundedComponentRecorder(tasks=2, workers=2, event_capacity=2)
    pass_id = recorder.begin(1.0, 1.001)
    recorder.admitted(1, pass_id)
    recorder.finish(pass_id, 1.002)
    recorder.arrival(1, {"phase": "POLLING", "pollId": 0})
    recorder.poll(
        0.5,
        0.9,
        [(SimpleNamespace(data=None), 1), (SimpleNamespace(data=0), 1)],
    )
    recorder.result(
        1,
        {"commandReceived": 1.01, "resultSendStarted": 1.05},
        poll=1.06,
        receive=1.07,
    )
    rows = [{"taskId": 1}, {"taskId": 2}]
    passes, polls = recorder.export(rows)
    assert len(passes) == 1
    assert passes[0]["taskIds"] == [1]
    assert rows[0]["admissionPassId"] == 0
    assert rows[0]["collectorAtArrival"] == {"phase": "POLLING", "pollId": 0}
    assert rows[0]["componentTiming"]["commandReceived"] == 1.01
    assert polls[0]["arrivalReadable"] is True
    assert polls[0]["resultSlots"] == [0]

    # Overflow must fail fast
    recorder.begin(2.0, 2.001)
    with pytest.raises(RuntimeError, match="overflow"):
        recorder.begin(3.0, 3.001)
    assert recorder.overflow is True


def test_poll_window_index_and_contract_checks() -> None:
    polls = [
        {
            "pollId": 0,
            "started": 1.0,
            "returned": 2.0,
            "arrivalReadable": True,
            "resultSlots": [],
        },
        {
            "pollId": 1,
            "started": 2.5,
            "returned": 3.0,
            "arrivalReadable": True,
            "resultSlots": [0],
        },
    ]
    index = PollWindowIndex(polls, workers=2)
    poll_id, wake = index.candidate(1.2, 1.3)
    assert poll_id == 0
    assert wake == pytest.approx(0.8)
    # Competing worker result makes wake ineligible
    assert index.candidate(2.6, 2.7) == (None, None)
    # Outside any poll window
    assert index.candidate(2.1, 2.2) == (None, None)
    # Exact boundary equality rejected
    with pytest.raises(ValueError, match="boundary"):
        index.candidate(1.0, 1.1)

    # Mixed observation contracts rejected
    with pytest.raises(ValueError, match="poll-window"):
        require_single_observation_contract(
            [
                {"collectorDiagnostics": {"schema": POLL_SCHEMA}},
                {"collectorDiagnostics": {"schema": "ces-collector-control-audit/v1"}},
            ]
        )


def test_separated_poll_window_bounded_capture_live() -> None:
    trace = run_local_trace(
        LocalRunConfig(
            workers=1,
            tasks=6,
            workload="scalar",
            size=32768,
            arrival_interval_seconds=0.005,
        ),
        scheduler="separated",
        component_diagnostics=True,
        bounded_components=True,
        poll_window_components=True,
    )
    assert trace["status"] == "SUCCESS", trace.get("failureReason")
    assert trace["collectorDiagnostics"]["schema"] == POLL_SCHEMA
    assert trace["boundedComponentRecorder"]["captureMode"] == "poll_window_v2"
    assert trace["boundedComponentRecorder"]["overflow"] is False
    polls = trace["collectorDiagnostics"]["pollWindows"]
    assert polls, "six tasks must produce collector poll windows"
    PollWindowIndex(polls, workers=1)


def test_separated_deferred_validation_live_and_tamper_detection() -> None:
    trace = run_local_trace(
        LocalRunConfig(
            workers=1,
            tasks=4,
            workload="scalar",
            size=32768,
            arrival_interval_seconds=0.0,
        ),
        scheduler="separated",
        deferred_validation=True,
    )
    assert trace["status"] == "SUCCESS", trace.get("failureReason")
    assert trace["contract"]["measurementContract"] == DEFERRED_CONTRACT
    audit_deferred(trace)

    tampered = copy.deepcopy(trace)
    tampered["tasks"][0]["checksum"] = "0" * 64
    with pytest.raises(ValueError):
        audit_deferred(tampered)


def test_separated_controller_and_gc_observers_live() -> None:
    config = LocalRunConfig(
        workers=1,
        tasks=4,
        workload="scalar",
        size=32768,
        arrival_interval_seconds=0.0,
    )
    observed = run_local_trace(
        config,
        scheduler="separated",
        component_diagnostics=True,
        controller_diagnostics=True,
    )
    assert observed["status"] == "SUCCESS", observed.get("failureReason")
    assert "controllerObservation" in observed

    gc_observed = run_local_trace(
        config,
        scheduler="separated",
        controller_gc_diagnostics=True,
    )
    assert gc_observed["status"] == "SUCCESS", gc_observed.get("failureReason")
    assert "controllerGcObservation" in gc_observed
