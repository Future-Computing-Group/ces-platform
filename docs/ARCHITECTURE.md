# Architecture and model scope

The Java engine in `ces/` owns the event queue, task generation, node resources, network transfers, orchestration, and accounting. Runs accept JSON directly through `fi.oulu.fcg.ces.Main --config`. The simulation core retains the EISim and PureEdgeSim lineage described in `NOTICE.md`.

The FastAPI backend in `gui/backend/` validates requests, resolves configurations, manages experiment records, and reads results. Redis and RQ manage background jobs and streaming metrics. Execution adapters support local Docker, remote SSH with Docker or Apptainer, and OpenShift. A React and TypeScript frontend in `gui/frontend/` provides configuration, queue, and result views. The developer CLI in `tools/ces_dev.py` starts local services and prepares runtimes.

The engine supports static and temporal directional links, shared-bandwidth transfers, and an optional FIFO transfer mode. Direct JSON runs also support empirical service timing, process CPU profiles, application transport overhead, and worker turnover delays. These abstract measured timing effects; they do not simulate an operating-system scheduler or a complete TCP stack. Worker turnover requires the supported single-worker, workload-matched configuration. Placement estimates do not include every calibrated delay.

The JSON engine can reserve workers through dispatch, execution and result collection. The lifecycle, HTTP and link components live under `fi.oulu.fcg.ces.extensions`. Variable weighted fluid sharing draws the first flow's weight from a configured empirical bank using a service seed. To repeat a simulation, keep that bank and seed with the directional link and worker configuration.

The core physical server harness under `tools/` provides the corresponding persistent-worker FIFO executor (`tools/local_concurrent_executor.py`, `tools/server_timing/separated_local_executor.py`) and canonical full-payload HTTP server (`tools/network/canonical_http_collector.py`, `tools/network/serve_canonical_http_agent.py`) for local and pinned Linux measurements. See [core physical server harness](SERVER_HARNESS.md).

The backend and GUI expose a narrower configuration contract. Use the Java entry point directly for the calibrated worker lifecycle and HTTP configurations. Absolute and trace service modes, process CPU profiles, worker turnover profiles, and certain transport settings are not carried through that contract. Use direct Java JSON for those configurations. Both supported paths are preserved during the publication freeze.

The scientific-workflow API can inspect protocols and construct plans for recognized runners. This software repository contains no paper campaign protocols or runners, so its initial protocol catalog is empty. Importing a protocol for inspection does not register it for execution. Use the companion artifact package to reproduce the paper.

Paper campaigns must pin their own source, configuration, seed, runtime, and data versions. A later software release is not evidence that earlier results were produced by that release.
