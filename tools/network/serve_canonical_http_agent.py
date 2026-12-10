"""Direct HTTP transport around the canonical FIFO serial collector and worker pipes."""

from __future__ import annotations
import argparse
import json
import os
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.network.canonical_http_collector import CanonicalCollector, SCHEMA
from tools.network.http_worker_pilot import (
    ResponseBudget,
    validate_response_size,
    verify_control_threads,
)
from tools.network.agent_evidence import TRANSACTION_PROTOCOL, build_agent_evidence
from tools.calibration.host_exclusivity import resolve_host_exclusivity

# All connections are prewarmed before an open-loop trace. The long-idle V6
# source train lasts 30.1 s, so a 30 s keepalive timeout discards unused clients.
IDLE_TIMEOUT_SECONDS = 120


class CanonicalHttpServer(ThreadingHTTPServer):
    request_queue_size = 256

    def __init__(
        self,
        address: tuple[str, int],
        *,
        workload: str,
        scale: int,
        workers: int,
        token: str,
        worker_cpus: tuple[int, ...] | None = None,
        control_cpus: tuple[int, ...] | None = None,
        response_slots: int = 8,
        max_bytes: int = 2097152,
        task_ram_mib: float = 128.0,
        ram_mib: float | None = None,
    ) -> None:
        if not token or len(token) < 16:
            raise ValueError("A nontrivial authentication token is required")
        if response_slots < workers or response_slots > 256 or max_bytes < 1:
            raise ValueError("Invalid HTTP budget")
        exclusivity = resolve_host_exclusivity(requested=False)
        # Requests reach the collector only inside a response slot, so the
        # slots bound the outstanding requests.
        self.backend = CanonicalCollector(
            workload,
            scale,
            workers,
            worker_cpus=worker_cpus,
            control_cpus=control_cpus,
            ram_mib=ram_mib,
            task_ram_mib=task_ram_mib,
            max_outstanding=response_slots,
        )
        self.token, self.workload, self.scale, self.workers = (
            token,
            workload,
            scale,
            workers,
        )
        self.max_bytes = max_bytes
        self.budget = ResponseBudget(response_slots)
        self.controls = control_cpus
        self.send_log_lock = threading.Lock()
        assert self.backend.pool is not None
        try:
            control_threads = (
                verify_control_threads(list(control_cpus), minimum_threads=2)
                if control_cpus
                else None
            )
            # The pool verified each worker's affinity at startup, and
            # verify_control_threads raises unless every control thread is pinned.
            evidence = build_agent_evidence(
                workers=workers,
                exclusivity=exclusivity,
                worker_cpus=list(worker_cpus) if worker_cpus else None,
                control_cpus=list(control_cpus) if control_cpus else None,
                control_thread_affinity=control_threads,
            )
        except BaseException:
            self.backend.close()
            raise
        evidence["canonicalWorkerLifecycle"] = dict(
            schema=SCHEMA,
            mode="SERIAL_COLLECTOR_V6",
            fullInputOutputBytes=True,
            workerCpuByPid={
                w.process.pid: worker_cpus[w.slot] if worker_cpus else None
                for w in self.backend.pool.workers
            },
            controlProcessId=os.getpid(),
            controlCpuAffinity=list(control_cpus) if control_cpus else None,
            controlThreadCpuAffinity=control_threads,
            responseSlots=response_slots,
            maxPayloadBytesPerSlot=max_bytes,
            workload=workload,
            scale=scale,
            connectionIdleTimeoutSeconds=IDLE_TIMEOUT_SECONDS,
        )
        self.evidence = evidence
        try:
            super().__init__(address, CanonicalHandler)
        except BaseException:
            self.backend.close()
            raise

    def server_close(self) -> None:
        self.backend.close()
        super().server_close()


class CanonicalHandler(BaseHTTPRequestHandler):
    server: CanonicalHttpServer
    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.connection.settimeout(IDLE_TIMEOUT_SECONDS)

    def log_message(self, *args: Any) -> None:
        pass

    def empty(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def authorized(self) -> bool:
        if self.headers.get("X-CES-Agent-Token") != self.server.token:
            self.empty(401)
            return False
        return True

    def reply(self, value: dict) -> None:
        body = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if not self.authorized():
            return
        if self.path == "/health":
            body = json.dumps(
                dict(
                    schema="ces-physical-agent/v3",
                    workers=self.server.workers,
                    transactionProtocol=TRANSACTION_PROTOCOL,
                )
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-CES-Transaction-Protocol", TRANSACTION_PROTOCOL)
            self.send_header("X-CES-Connection-Id", str(id(self.connection)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/evidence":
            self.reply(self.server.evidence)
        elif self.path == "/collector-trace":
            self.reply(self.server.backend.snapshot())
        elif self.path == "/control-affinity":
            self.reply(
                dict(
                    schema=SCHEMA,
                    pid=os.getpid(),
                    controlCpus=(
                        list(self.server.controls) if self.server.controls else None
                    ),
                    threadCpuAffinity=(
                        verify_control_threads(
                            list(self.server.controls), minimum_threads=2
                        )
                        if self.server.controls
                        else None
                    ),
                )
            )
        else:
            self.empty(404)

    def do_POST(self) -> None:
        if not self.authorized():
            return
        from urllib.parse import urlparse, parse_qs

        path = urlparse(self.path)
        if path.path == "/probe":
            self.probe({k: v[-1] for k, v in parse_qs(path.query).items()})
            return
        if path.path != "/task":
            self.empty(404)
            return
        try:
            params = {k: v[-1] for k, v in parse_qs(path.query).items()}
            workload = params["workload"]
            scale = int(params["scale"])
            size = int(params["requestBytes"])
            out = int(params["resultBytes"])
            task_id = int(self.headers["X-CES-Task-Id"])
            input_sha = self.headers["X-CES-Input-Sha256"]
            expected = self.headers["X-CES-Expected-Checksum"]
            if (
                workload != self.server.workload
                or scale != self.server.scale
                or not 0 < size <= self.server.max_bytes
                or int(params["containerBytes"]) != 0
                or int(self.headers["Content-Length"]) != size
                or self.headers.get("X-CES-Payload-Mode") != "application-v1"
                or not re.fullmatch("[0-9a-f]{64}", input_sha)
                or not re.fullmatch("[0-9a-f]{64}", expected)
            ):
                raise ValueError(
                    "Request differs from the declared worker/HTTP contract"
                )
        except (KeyError, ValueError, TypeError):
            self.empty(422)
            self.close_connection = True
            return
        receive_start = time.perf_counter()
        body = self.rfile.read(size)
        receive_end = time.perf_counter()
        if len(body) != size:
            self.close_connection = True
            return
        try:
            validate_response_size(workload, body, out, self.server.max_bytes)
        except ValueError:
            self.empty(422)
            self.close_connection = True
            return
        with self.server.budget.reserve() as response_slot:
            try:
                result = self.server.backend.submit(
                    task_id=task_id,
                    body=body,
                    input_sha=input_sha,
                    expected_sha=expected,
                    output_bytes=out,
                    arrival=receive_end,
                ).result(timeout=25)
            except Exception:
                self.empty(500)
                return
            observation = dict(result.observation)
            observation.update(
                requestReceiveStartedMonotonicSeconds=receive_start,
                requestReceiveCompletedMonotonicSeconds=receive_end,
                responseSlotRequestedSeconds=response_slot.requested,
                responseSlotGrantedSeconds=response_slot.granted,
                responseSlotsReservedAtGrant=response_slot.reserved_slots,
                httpControlCpuAffinity=(
                    sorted(os.sched_getaffinity(0))
                    if hasattr(os, "sched_getaffinity")
                    else None
                ),
                tcpCongestionControl=(
                    self.connection.getsockopt(
                        socket.IPPROTO_TCP, socket.TCP_CONGESTION, 32
                    )
                    .rstrip(b"\0")
                    .decode()
                    if hasattr(socket, "TCP_CONGESTION")
                    else None
                ),
            )
            if self.server.controls and observation["httpControlCpuAffinity"] != list(
                self.server.controls
            ):
                self.empty(500)
                return
            self.send_response(200)
            headers = {
                "Content-Length": str(len(result.output)),
                "X-CES-Payload-Mode": "application-v1",
                "X-CES-Transaction-Protocol": TRANSACTION_PROTOCOL,
                "X-CES-Checksum": observation["outputSha256"],
                "X-CES-Queue-Wait-Seconds": str(observation["queueSeconds"]),
                "X-CES-Service-Seconds": str(observation["modeledServiceSeconds"]),
                "X-CES-Request-Receive-Seconds": str(receive_end - receive_start),
                "X-CES-Connection-Id": str(id(self.connection)),
                "X-CES-Resource-Observation": json.dumps(
                    observation, separators=(",", ":")
                ),
            }
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            write_start = time.perf_counter()
            self.wfile.write(result.output)
            write_end = time.perf_counter()
        with self.server.send_log_lock:
            print(
                json.dumps(
                    dict(
                        schema="ces-canonical-http-send/v1",
                        taskId=task_id,
                        collectorRequestId=observation["collectorRequestId"],
                        workerReleased=observation["workerSlotReleasedSeconds"],
                        writeStarted=write_start,
                        writeEnded=write_end,
                        responseBytes=len(result.output),
                    )
                ),
                flush=True,
            )

    def probe(self, params: dict[str, str]) -> None:
        """Observe receiver goodput without entering the application collector."""
        try:
            size = int(params["requestBytes"])
            output = int(params["responseBytes"])
            if (
                not 0 <= size <= 64 * 1048576
                or not 0 <= output <= 64 * 1048576
                or int(self.headers.get("Content-Length", "-1")) != size
            ):
                raise ValueError("Invalid bounded probe lengths")
        except (KeyError, ValueError):
            self.empty(422)
            self.close_connection = True
            return
        started = time.perf_counter()
        remaining = size
        while remaining:
            body = self.rfile.read(min(remaining, 1048576))
            if not body:
                self.close_connection = True
                return
            remaining -= len(body)
        received = time.perf_counter() - started
        self.send_response(200)
        self.send_header("Content-Length", str(output))
        self.send_header("X-CES-Request-Receive-Seconds", str(received))
        self.send_header("X-CES-Transaction-Protocol", TRANSACTION_PROTOCOL)
        self.end_headers()
        block = bytes(min(output, 1048576))
        remaining = output
        while remaining:
            count = min(remaining, len(block))
            self.wfile.write(block[:count])
            remaining -= count


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bind", required=True)
    ap.add_argument("--port", type=int, default=18790)
    ap.add_argument("--workload", required=True)
    ap.add_argument("--scale", type=int, required=True)
    ap.add_argument("--workers", type=int, required=True)
    ap.add_argument(
        "--worker-cpus",
        default=None,
        help="comma-separated Linux CPU IDs for pinned workers (omit for OS-scheduled execution)",
    )
    ap.add_argument(
        "--control-cpus",
        default=None,
        help="comma-separated Linux CPU IDs for control threads (defaults to 2,3 when --worker-cpus is set)",
    )
    ap.add_argument(
        "--response-slots",
        type=int,
        default=8,
        help="concurrent HTTP responses, which also bound outstanding collector requests (at least --workers)",
    )
    ap.add_argument(
        "--task-ram-mib", type=float, default=128.0, help="RAM credit per task"
    )
    ap.add_argument(
        "--ram-mib",
        type=float,
        default=None,
        help="RAM credit budget (default: --workers times --task-ram-mib)",
    )
    a = ap.parse_args(argv)
    if a.worker_cpus is None and a.control_cpus is not None:
        ap.error("--control-cpus requires --worker-cpus")
    wc = tuple(map(int, a.worker_cpus.split(","))) if a.worker_cpus is not None else None
    if wc is not None:
        raw_cc = a.control_cpus if a.control_cpus is not None else "2,3"
        cc: tuple[int, ...] | None = tuple(map(int, raw_cc.split(",")))
    else:
        cc = None
    server = CanonicalHttpServer(
        (a.bind, a.port),
        workload=a.workload,
        scale=a.scale,
        workers=a.workers,
        token=os.environ["CES_PHYSICAL_AGENT_TOKEN"],
        worker_cpus=wc,
        control_cpus=cc,
        response_slots=a.response_slots,
        task_ram_mib=a.task_ram_mib,
        ram_mib=a.ram_mib,
    )
    print(
        json.dumps(
            dict(
                schema="ces-canonical-http-agent/v1",
                pid=os.getpid(),
                workload=a.workload,
                scale=a.scale,
            )
        ),
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
