"""Hermetic tests for the canonical HTTP collector, response budget, and HTTP server harness."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import threading
import time

import pytest

from tools.application_payloads import execute, fixture
from tools.network.agent_evidence import TRANSACTION_PROTOCOL, build_agent_evidence
from tools.network.canonical_http_collector import CanonicalCollector, SCHEMA
from tools.network.http_worker_pilot import (
    ResponseBudget,
    canonical_control_cpus,
    expected_response_bytes,
    validate_control_affinities,
    validate_partition,
    validate_response_size,
)
from tools.network.serve_canonical_http_agent import CanonicalHttpServer


@pytest.mark.parametrize(
    "workload,scale",
    [
        ("scalar", 32768),
        ("image", 64),
        ("compression", 131072),
        ("object-retrieval", 262144),
    ],
)
def test_canonical_collector_preserves_full_payloads_and_serial_release(
    workload: str, scale: int
) -> None:
    workers = min(2, os.cpu_count() or 1)
    collector = CanonicalCollector(workload, scale, workers)
    try:
        futures = []
        expected = []
        for i in range(6):
            body = fixture(workload, scale, 100 + i)
            result = execute(workload, body)
            expected.append(result)
            futures.append(
                collector.submit(
                    task_id=100 + i,
                    body=body,
                    input_sha=hashlib.sha256(body).hexdigest(),
                    expected_sha=hashlib.sha256(result).hexdigest(),
                    output_bytes=len(result),
                    arrival=time.perf_counter(),
                )
            )
        actual = [future.result(timeout=20) for future in futures]
        assert [r.output for r in actual] == expected
        assert all(
            r.observation["applicationWorkerLifecycle"] == SCHEMA for r in actual
        )
        snapshot = collector.snapshot()
        rows = sorted(snapshot["tasks"], key=lambda r: r["receiveStarted"])
        assert len(rows) == 6
        if workers == 2:
            assert {r["workerSlot"] for r in rows} == {0, 1}
        for previous, current in zip(rows, rows[1:]):
            assert previous["workerReleased"] <= current["receiveStarted"]
        for row in rows:
            assert (
                row["released"]
                <= row["admitted"]
                <= row["dispatched"]
                <= row["executionStarted"]
                <= row["executionFinished"]
                <= row["resultReceived"]
                <= row["workerReleased"]
            )
            assert row["serverSojournSeconds"] == pytest.approx(
                row["queueSeconds"] + row["executionSeconds"]
            )
        assert snapshot["failure"] is None
        assert snapshot["pending"] == 0
        assert snapshot["active"] == 0
    finally:
        collector.close()


def _submit_scalar(collector: CanonicalCollector, task_id: int):
    body = fixture("scalar", 32768, task_id)
    output = execute("scalar", body)
    return collector.submit(
        task_id=task_id,
        body=body,
        input_sha=hashlib.sha256(body).hexdigest(),
        expected_sha=hashlib.sha256(output).hexdigest(),
        output_bytes=len(output),
        arrival=time.perf_counter(),
    )


def test_canonical_collector_admits_every_worker_and_rejections_are_not_sticky() -> (
    None
):
    if (os.cpu_count() or 1) < 6:
        pytest.skip("six CPUs required")
    collector = CanonicalCollector("scalar", 32768, 6, max_outstanding=9)
    try:
        # Hold admission so that all nine requests are outstanding at once.
        collector._notify = lambda: None  # type: ignore[method-assign]
        futures = [_submit_scalar(collector, i) for i in range(1, 10)]
        with pytest.raises(RuntimeError, match="capacity"):
            _submit_scalar(collector, 10)
        del collector._notify
        collector._notify()
        for future in futures:
            future.result(timeout=20)
        snapshot = collector.snapshot()
        assert {row["workerSlot"] for row in snapshot["tasks"]} == set(range(6))
        assert snapshot["status"] == "SUCCESS"
        assert snapshot["boundedComponentRecorder"]["rejectedRequests"] == 1
    finally:
        collector.close()


def test_canonical_collector_rejects_inconsistent_capacity() -> None:
    with pytest.raises(ValueError, match="outstanding"):
        CanonicalCollector("scalar", 32768, 2, max_outstanding=1)


def test_agent_evidence_reports_verified_pinning() -> None:
    exclusivity = dict(allocatedCpus=None, cpuAffinity=None)
    pinned = build_agent_evidence(
        workers=2,
        exclusivity=exclusivity,
        worker_cpus=[0, 1],
        control_cpus=[2, 3],
        control_thread_affinity={11: [2, 3], 12: [2, 3]},
    )
    assert pinned["applicationWorker"]["pinnedCpus"] == [0, 1]
    assert pinned["controlPlane"]["sharesWorkerCpu"] is False
    assert pinned["controlPlane"]["pinningVerified"] is True
    assert pinned["controlPlane"]["actualCpuAffinity"] == [2, 3]
    unverified = build_agent_evidence(
        workers=2, exclusivity=exclusivity, worker_cpus=[0, 1], control_cpus=[1, 2]
    )
    assert unverified["controlPlane"]["sharesWorkerCpu"] is True
    assert unverified["controlPlane"]["pinningVerified"] is False
    empty_affinity = build_agent_evidence(
        workers=2,
        exclusivity=exclusivity,
        worker_cpus=[0, 1],
        control_cpus=[2, 3],
        control_thread_affinity={},
    )
    assert empty_affinity["controlPlane"]["pinningVerified"] is False
    assert empty_affinity["controlPlane"]["actualCpuAffinity"] is None
    unpinned = build_agent_evidence(workers=2, exclusivity=exclusivity)
    assert unpinned["applicationWorker"]["pinnedCpus"] is None
    assert unpinned["controlPlane"]["pinningVerified"] is None


def test_canonical_collector_rejects_bad_checksum() -> None:
    collector = CanonicalCollector("scalar", 32768, 1)
    try:
        body = fixture("scalar", 32768, 1)
        future = collector.submit(
            task_id=1,
            body=body,
            input_sha=hashlib.sha256(body).hexdigest(),
            expected_sha="a" * 64,
            output_bytes=24,
            arrival=time.perf_counter(),
        )
        with pytest.raises(RuntimeError, match="verification"):
            future.result(timeout=20)
        snapshot = collector.snapshot()
        assert snapshot["failure"] is not None
        assert snapshot["tasks"][0]["status"] == "FAILED"
    finally:
        collector.close()


def test_canonical_collector_rejects_invalid_request_without_mutating_state() -> None:
    collector = CanonicalCollector("scalar", 64, 1)
    try:
        body = fixture("scalar", 64, 1)
        output = execute("scalar", body)
        request = dict(
            task_id=1,
            body=body,
            input_sha=hashlib.sha256(body).hexdigest(),
            expected_sha=hashlib.sha256(output).hexdigest(),
            output_bytes=len(output),
            arrival=time.perf_counter(),
        )
        for field, value in [
            ("input_sha", "x" * 64),
            ("expected_sha", None),
            ("arrival", True),
            ("output_bytes", True),
            ("task_id", -1),
        ]:
            with pytest.raises(ValueError, match="Invalid collector"):
                collector.submit(**dict(request, **{field: value}))
        assert (
            collector.sequence == 0
            and not collector.history
            and not collector.active
            and not collector.pending
        )
    finally:
        collector.close()


def test_canonical_http_server_loopback_endpoints_and_task_execution() -> None:
    token = "ces-canonical-http-loopback-test-token"
    workload = "scalar"
    scale = 32768
    workers = min(2, os.cpu_count() or 1)
    server = CanonicalHttpServer(
        ("127.0.0.1", 0),
        workload=workload,
        scale=scale,
        workers=workers,
        token=token,
        response_slots=4,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=15)
    try:
        # Reject unauthorized request
        conn.request("GET", "/health")
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 401

        auth = {"X-CES-Agent-Token": token}

        # Health endpoint
        conn.request("GET", "/health", headers=auth)
        resp = conn.getresponse()
        health = json.loads(resp.read().decode("utf-8"))
        assert resp.status == 200
        assert health["schema"] == "ces-physical-agent/v3"
        assert health["workers"] == workers
        assert health["transactionProtocol"] == TRANSACTION_PROTOCOL

        # Evidence endpoint
        conn.request("GET", "/evidence", headers=auth)
        resp = conn.getresponse()
        evidence = json.loads(resp.read().decode("utf-8"))
        assert resp.status == 200
        assert evidence["schema"] == "ces-physical-agent-evidence/v2"
        assert evidence["canonicalWorkerLifecycle"]["schema"] == SCHEMA
        assert evidence["canonicalWorkerLifecycle"]["workload"] == workload
        assert evidence["canonicalWorkerLifecycle"]["scale"] == scale

        # Probe endpoint
        probe_body = b"p" * 1024
        conn.request(
            "POST",
            "/probe?requestBytes=1024&responseBytes=2048",
            body=probe_body,
            headers={**auth, "Content-Length": str(len(probe_body))},
        )
        resp = conn.getresponse()
        probe_out = resp.read()
        assert resp.status == 200
        assert len(probe_out) == 2048

        # Execute real tasks over HTTP
        for task_id in range(1, 5):
            body = fixture(workload, scale, seed=task_id)
            expected_output = execute(workload, body)
            input_sha = hashlib.sha256(body).hexdigest()
            expected_sha = hashlib.sha256(expected_output).hexdigest()
            query = (
                f"/task?workload={workload}&scale={scale}"
                f"&requestBytes={len(body)}&resultBytes={len(expected_output)}&containerBytes=0"
            )
            conn.request(
                "POST",
                query,
                body=body,
                headers={
                    **auth,
                    "Content-Length": str(len(body)),
                    "X-CES-Payload-Mode": "application-v1",
                    "X-CES-Task-Id": str(task_id),
                    "X-CES-Input-Sha256": input_sha,
                    "X-CES-Expected-Checksum": expected_sha,
                },
            )
            resp = conn.getresponse()
            actual_output = resp.read()
            assert resp.status == 200
            assert actual_output == expected_output
            assert resp.getheader("X-CES-Checksum") == expected_sha
            observation = json.loads(resp.getheader("X-CES-Resource-Observation") or "")
            assert observation["applicationWorkerLifecycle"] == SCHEMA
            assert (
                observation["workerSlotReleasedSeconds"]
                >= observation["parentResultReceivedSeconds"]
            )

        # Collector trace snapshot reflects all completed requests
        conn.request("GET", "/collector-trace", headers=auth)
        resp = conn.getresponse()
        trace = json.loads(resp.read().decode("utf-8"))
        assert resp.status == 200
        assert trace["schema"] == SCHEMA
        assert len(trace["tasks"]) == 4
        assert all(row["status"] == "SUCCESS" for row in trace["tasks"])

        # Invalid task contract returns 422
        conn.request(
            "POST",
            "/task?workload=image&scale=64&requestBytes=1&resultBytes=1&containerBytes=0",
            body=b"x",
            headers={
                **auth,
                "Content-Length": "1",
                "X-CES-Payload-Mode": "application-v1",
                "X-CES-Task-Id": "99",
                "X-CES-Input-Sha256": "0" * 64,
                "X-CES-Expected-Checksum": "0" * 64,
            },
        )
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 422
    finally:
        conn.close()
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_http_worker_pilot_validation_and_response_budget() -> None:
    assert canonical_control_cpus(1) == [2, 3]
    assert canonical_control_cpus(2) == [2, 3]
    assert canonical_control_cpus(4) == [4, 5]
    with pytest.raises(ValueError):
        canonical_control_cpus(3)

    validate_control_affinities({1: [2, 3], 2: [2, 3], 3: [2, 3]}, [2, 3])
    for bad_mapping in (
        {1: [2, 3]},
        {1: [2, 3], 2: [0, 2, 3], 3: [0, 2, 3]},
        {1: [2, 3], 2: [3, 2], 3: [2, 3]},
    ):
        with pytest.raises(ValueError):
            validate_control_affinities(bad_mapping, [2, 3])

    validate_partition({0, 1, 2, 3}, [0, 1], [2, 3])
    for workers, control in (([0, 0], [2, 3]), ([0, 1], [1, 2, 3]), ([0], [2, 3])):
        with pytest.raises(ValueError):
            validate_partition({0, 1, 2, 3}, workers, control)

    assert expected_response_bytes("image", fixture("image", 64)) == 8 + 32 * 32
    assert expected_response_bytes(
        "object-retrieval", fixture("object-retrieval", 4096)
    ) == 4096

    for workload, scale in (
        ("scalar", 32768),
        ("image", 64),
        ("compression", 32768),
        ("object-retrieval", 32768),
    ):
        body = fixture(workload, scale)
        size = len(execute(workload, body))
        validate_response_size(workload, body, size, 2_097_152)
        with pytest.raises(ValueError):
            validate_response_size(workload, body, 2_097_153, 2_097_152)

    budget = ResponseBudget(1)
    attempted, acquired = threading.Event(), threading.Event()

    def waiter() -> None:
        attempted.set()
        with budget.reserve():
            acquired.set()

    with budget.reserve() as slot:
        slot.mark_slot_released()
        assert slot.slot_released is not None and slot.slot_released >= slot.granted
        t = threading.Thread(target=waiter)
        t.start()
        assert attempted.wait(1)
        assert not acquired.wait(0.02)
    t.join(timeout=2)
    assert acquired.is_set()
    assert budget.used == 0
