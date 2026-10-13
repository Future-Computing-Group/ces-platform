# Configuration and outputs

Use `examples/ces_continuum_smoke.json` for a direct Java run. It uses fixed pricing, an edge-and-cloud topology, and a fixed seed. `ces_sustained_overload_smoke.json` exercises sustained offered load. These are software examples, not paper result fixtures.

```sh
java -cp 'ces/target/ces-1.0.0.jar:ces/target/lib/*' \
  fi.oulu.fcg.ces.Main --config examples/ces_continuum_smoke.json
```

The JSON describes simulation settings, network links, infrastructure, applications or task traces, pricing, orchestration, accounting, and output paths. `simulation.duration` is in minutes; network latency is in seconds and bandwidth in Mbps. Compute capacity uses MIPS. Consult the schemas in `schemas/` and the Java loader for field-specific contracts; backend-generated requests have their own narrower validation contract.

Set `simulation.seed` explicitly. Preserve the input JSON and software/runtime identity with each result. A seed alone cannot reproduce a run after the implementation or native dependencies change.

The backend's bundled server presets are in `gui/backend/config/heter_server_configs.json`. They preserve the existing platform defaults. Do not assume that homogeneous and heterogeneous presets always have equal total capacity: the 20-server presets differ. For a controlled comparison, specify resources explicitly and verify the aggregate capacity before running.

`paths.outputFolder` selects the result directory and `paths.modelFolder` selects the agent model directory. `logging.cleanOutputFolder` can clear the selected output directory; use a separate directory for each experiment. Runs produce CSV results and, when configured, task ledgers and provenance records. Inspect headers for units and distinguish queue wait, service time, network time, and end-to-end completion.

For the web interface, copy `config.example.json` to the ignored `config.json` only when overriding defaults. Environment variables are listed in `gui/backend/.env.example`. Remote targets require your own host, account, paths, and runtime identity. No researcher account or laboratory gateway is supplied by default. With SSH config, use your target alias; otherwise supply `target_user` explicitly.

Published runs should use immutable container references and verified SIF hashes. Mutable local image tags are suitable for development. A runtime descriptor must refer to an actually built runtime.
