# Configuration and outputs

Use `examples/ces_continuum_smoke.json` for a direct Java run. It uses fixed pricing, an edge-and-cloud topology, and a fixed seed. `ces_sustained_overload_smoke.json` exercises sustained offered load. These are software examples, not paper result fixtures.

```sh
java -cp 'ces/target/ces-1.0.0.jar:ces/target/lib/*' \
  fi.oulu.fcg.ces.Main --config examples/ces_continuum_smoke.json
```

The JSON describes simulation settings, network links, infrastructure, applications or task traces, pricing, orchestration, accounting, and output paths. `simulation.duration` is in minutes; network latency is in seconds and bandwidth in Mbps. Compute capacity uses MIPS. Consult the schemas in `schemas/` and the Java loader for field-specific contracts; backend-generated requests have their own narrower validation contract.

The single-provider Load-Proportional arm (`pricing.model: LOAD_PROPORTIONAL`) reads `pricing.greedy.lowThreshold` (default 0.30), `highThreshold` (default 0.70), `minimumPrice` (default 0.30) and `maximumPrice` (default 1.00). Prices are normalised to $[0, 1]$, and $0 \le$ `minimumPrice` $\le$ `maximumPrice` $\le 1$ is required. The load signal is $\max(q, d)$, where $q$ is the MI queued in the pricing group and $d$ the MI admitted in the previous pricing interval, both divided by the MI the group can serve in one interval (total MIPS times `economics.pricingIntervalSeconds`). The price is `minimumPrice` up to the low threshold, rises linearly to `maximumPrice` at the high threshold, and stays there above it. The default `minimumPrice` of 0.30 keeps the floor that earlier releases applied without a configuration key.

`network.energy` sets the network energy coefficients in Wh per bit: `wanWhPerBit`, `manWhPerBit`, `ethernetWhPerBit`, `wifiDeviceTransmissionWhPerBit`, `wifiDeviceReceptionWhPerBit`, `wifiAccessPointTransmissionWhPerBit`, `wifiAccessPointReceptionWhPerBit`, `cellularDeviceTransmissionWhPerBit`, `cellularDeviceReceptionWhPerBit`, `cellularBaseStationUplinkWhPerBit` and `cellularBaseStationDownlinkWhPerBit`. Each must be a finite, non-negative number; omitted coefficients are 0 and unknown keys are rejected. Link energy and device radio energy (which drains batteries) are counted only for non-zero coefficients. With every coefficient at 0, the default, the start-up banner prints `Network energy disabled` and the network energy outputs are 0 Wh. The backend records the full block, zeros included, in the resolved configuration. CES ships no reference values for these coefficients; choose and cite values for the hardware being modelled. Operational carbon uses computing-node energy only.

`simulation.batchSize` (the number of tasks the simulation manager schedules per batch) is required and must be at least 1; a configuration without it is rejected before the simulation starts. Every load starts from the loader defaults, so a value from an earlier configuration in the same JVM is never reused. A runnable configuration also lists at least one entry in `applications`, `orchestration.architectures` and `orchestration.algorithms`; the simulator no longer substitutes a default application or orchestration combination. `infrastructure.topology` (`C`, `H` or `D`, or the algorithm name) names the single orchestration algorithm: it supplies `orchestration.algorithms` when that key is absent and must equal it otherwise. Only the command-line `--topology` option overrides `orchestration.algorithms`.

`simulation.parallelSimulation` runs scenarios concurrently in one JVM and defaults to `false`. It is rejected with Stackelberg or Lyapunov pricing, whose agents receive per-node capacity and cost through shared static configuration.

Set `simulation.seed` explicitly. Preserve the input JSON and software/runtime identity with each result. A seed alone cannot reproduce a run after the implementation or native dependencies change.

The backend's bundled server presets are in `gui/backend/config/heter_server_configs.json`. They preserve the existing platform defaults. Do not assume that homogeneous and heterogeneous presets always have equal total capacity: the 20-server presets differ. For a controlled comparison, specify resources explicitly and verify the aggregate capacity before running.

`paths.outputFolder` selects the result directory and `paths.modelFolder` selects the agent model directory. `logging.cleanOutputFolder` can clear the selected output directory; use a separate directory for each experiment. Runs produce CSV results and, when configured, task ledgers and provenance records. Inspect headers for units and distinguish queue wait, service time, network time, and end-to-end completion.

For the web interface, copy `config.example.json` to the ignored `config.json` only when overriding defaults. Environment variables are listed in `gui/backend/.env.example`. Remote targets require your own host, account, paths, and runtime identity. No researcher account or laboratory gateway is supplied by default. With SSH config, use your target alias; otherwise supply `target_user` explicitly.

Published runs should use immutable container references and verified SIF hashes. Mutable local image tags are suitable for development. A runtime descriptor must refer to an actually built runtime.
