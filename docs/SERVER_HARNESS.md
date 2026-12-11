# Core physical server harness

The physical server harness under `tools/` provides the local FIFO worker-pool executor and the canonical HTTP server wrapper corresponding to the Java lifecycle extensions under `fi.oulu.fcg.ces.extensions.lifecycle` and `fi.oulu.fcg.ces.extensions.http`. It requires only the Python standard library to execute and `pytest` for regression tests.

## Components

| Module | Responsibility |
| --- | --- |
| `tools/application_payloads.py` | Deterministic real-input kernels (`scalar`, `image`, `compression`, `object-retrieval`), fixture generation, and the `measured_execute` timing/resource boundary. |
| `tools/campaign_fixtures.py` | Versioned fixture families (`legacy-v1`, `grayscale-shake256/v1`). |
| `tools/local_concurrent_executor.py` | Persistent spawned worker processes (`LocalWorkerPool`), duplex IPC channels, shared FIFO executor (`execute_schedule`), and unified `run_local_trace` entry point. |
| `tools/server_timing/separated_local_executor.py` | Independent open-loop deadline producer (`DeadlineWaiter`, supporting `event` and `selector` waits) and event-driven FIFO serial collector (`execute_separated_schedule`, `verify_result`). |
| `tools/linux_worker_affinity.py` | Fail-fast Linux physical-core topology discovery (`discover_placement`) and scoped worker/controller affinity (`controller_affinity`, `pin_current`). |
| `tools/server_timing/bounded_component_recorder.py` | Preallocated fixed-capacity capture of admission passes, poll windows, and per-task component timestamps. |
| `tools/poll_window_contract.py` | Offline strict-interior poll-window wake eligibility (`PollWindowIndex`) and single-contract validation. |
| `tools/server_timing/controller_observer.py` | Opt-in bounded controller clocks, shared-lock brackets, and parent GC event capture. |
| `tools/server_timing/controller_gc_observer.py` | GC-only parent observation without per-task clock or lock wrappers. |
| `tools/deferred_payloads.py`, `tools/deferred_validation.py` | Optional deferred-hash execution and post-capture verification (`ces-scalar-deferred-validation/v1`). |
| `tools/run_local_multicore_experiment.py` | Self-contained CLI runner for local physical worker-count pilots with SHA-256 artifact manifests. |
| `tools/network/canonical_http_collector.py` | `CanonicalCollector`: single FIFO serial collector over `LocalWorkerPool(full_payload=True)` for actual HTTP request and response bytes. |
| `tools/network/serve_canonical_http_agent.py` | `CanonicalHttpServer` and CLI exposing `/health`, `/evidence`, `/collector-trace`, `/control-affinity`, `/task`, and `/probe`. |
| `tools/network/http_worker_pilot.py` | Bounded HTTP response-slot reservations (`ResponseBudget`), payload size checks, and control-thread affinity attestation. |
| `tools/network/canonical_http_send_log.py` | Strict JSON stream decoder for `ces-canonical-http-send/v1` sender logs. |
| `tools/network/agent_evidence.py`, `tools/calibration/host_exclusivity.py`, `tools/calibration/hardware_domain_evidence.py` | Target-side host, allocation, and exclusivity evidence builders. |

## Local FIFO server harness

Run a bounded local pilot from the repository root (the output directory must not already exist):

```sh
python3 tools/run_local_multicore_experiment.py \
  --output /tmp/ces-server-harness-pilot \
  --workers 1 2 --repetitions 1 \
  --tasks 12 --workload scalar --size 262144 \
  --arrival-interval 0.005 \
  --scheduler separated --arrival-wait selector
```

For programmatic use, call `tools.local_concurrent_executor.run_local_trace(config, scheduler="separated", ...)`.

- `--scheduler shared` (default) uses `ces-local-concurrent-trace/v1` with a single controller loop.
- `--scheduler separated` uses `ces-local-concurrent-trace/v2`, separating the open-loop arrival producer from the IPC collector thread and recording distinct `admitted`, `dispatched`, `resultReceived`, and `workerReleased` timestamps.
- On Linux hosts with distinct physical cores available in the process affinity mask, pass `placement=discover_placement(workers, controller_cores)` to `run_local_trace` to pin workers and controller threads to disjoint physical cores and verify affinity before and after execution.

## Canonical HTTP server harness

Start the authenticated HTTP server around `CanonicalCollector`:

```sh
CES_PHYSICAL_AGENT_TOKEN="replace-with-local-secret-token" \
python3 tools/network/serve_canonical_http_agent.py \
  --bind 127.0.0.1 --port 18790 \
  --workload scalar --scale 32768 --workers 2
```

Supply `--worker-cpus 0,1 --control-cpus 2,3` on Linux hosts to partition the process affinity mask across dedicated worker and control CPUs. `--response-slots` (default 8, at least `--workers`) bounds both the concurrent HTTP responses and the requests outstanding at the collector; a request beyond it is refused with HTTP 500 and counted in `boundedComponentRecorder.rejectedRequests` of `/collector-trace` without marking the trace incomplete. RAM credits default to one `--task-ram-mib` (128) per worker, so every worker can run; `--ram-mib` sets a budget explicitly and must cover all workers. Requests must include the `X-CES-Agent-Token` header. Bind only to loopback or an explicitly isolated test network; this server provides a shared-token experiment protocol rather than production authentication or TLS.

## Measurement boundaries and limits

- Each worker process completes a checksum-verified warm-up before timed arrivals start.
- Queue time is `executionStarted - released`, execution time is `executionFinished - executionStarted`, server sojourn is `executionFinished - released`, and reservation occupancy is `workerReleased - admitted`.
- RAM budgets in `LocalRunConfig` are logical admission credits, not enforced OS RSS limits.
- Unpinned runs are OS-scheduled and do not establish dedicated physical-core allocation or host exclusivity. Running the harness provides local measurement capability, not independent validation of CES simulator predictions.
