# Changelog

This file records user-facing CES software releases in `ces-platform`.

## [Unreleased]

### Fixed

- Pricing model selection: `STANDARD_STACKELBERG` and unrecognised `pricing.model` tokens (for example a typo such as `LYAPUNOVV`) no longer fall back silently to a DDPG agent. They are now rejected at configuration time by the Java loader, the CLI (`-SS`/`--standard-stackelberg` removed), the container entrypoint and the backend `ConfigRequest`. Outputs of valid configurations are unchanged.
- Run banner: the simulator now prints the resolved pricing arm with its own parameters and the run mode (Lyapunov and Fixed runs in training mode previously printed DDPG hyperparameters), and echoes the `CES_RQ3B`, `CES_RQ3C` and `CES_RQ3C_NATIVE_ORCHESTRATOR` environment overrides when set. Standard output only; result files are unchanged.
- GUI device mix: device classes supplied to the backend (`device_classes` or `deviceClasses`, in both the request and the resolved JSON format) now replace the four default classes instead of being added to them. Previously the defaults filled every device slot, so a custom device mix was never simulated. Percentages must be integers that sum to 100; other mixes are rejected. Default outputs are unchanged; GUI runs with a custom device mix now simulate that mix.
- Provider Load-Proportional pricing: the admitted-demand signal is now read before the slot counters are reset. Previously every provider using `LOAD_PROPORTIONAL` received 0 admitted MI and priced on queued work only. Outputs of multi-provider Load-Proportional runs change; other pricing arms are unchanged.
- Stackelberg cold start: the ten-slot exploration ramp now runs from the marginal cost (or `minPrice`) to `maxPrice` instead of a range 0.01 wide, so the first demand fit sees the configured price range. The default and minimum price sensitivities scale with the slot capacity (the default makes demand fall to zero at `maxPrice`), and a fit that is singular or whose demand does not fall with price keeps the previous estimates. Previously the first fitted price at default economics could jump to `maxPrice` with zero demand. Outputs of Stackelberg runs change.
- Stackelberg lock at a price bound: when the 50-slot window cannot reveal the price response (all prices equal, or all demands equal such as zero demand above the choke price), the agent now posts a re-exploration price drawn from its seeded random stream over `[max(minPrice, k), maxPrice]` instead of keeping its estimates and price indefinitely. Previously a price clipped at `maxPrice` stayed there with zero demand after demand turned elastic. Runs with the same seed remain reproducible; outputs of Stackelberg runs change.
- Stackelberg congestion term: the cost term $\gamma q/\mu$ now uses the total MI queued in the pricing group as measured by the node. Previously the queue in tasks was converted with the first application's task length (or 2000 MI), which misstates the backlog under a mixed application workload. Outputs of Stackelberg runs with $\gamma > 0$ change.
- Single-provider Load-Proportional pricing: the posted-price range is now configurable as `pricing.greedy.minimumPrice` and `pricing.greedy.maximumPrice` (Java loader, CLI banner, backend `greedy_config`, container entrypoint). The minimum defaults to 0.30, the floor the agent previously applied without a configuration key; the maximum defaults to 1.0. The load signal is now the queued and admitted MI divided by the slot capacity of the pricing group, as in provider mode, instead of the scaled task counts divided by 10. Outputs of default single-provider Load-Proportional runs change because of this normalisation; the price floor itself is unchanged by default. See `docs/CONFIGURATION.md`.
- DDPG optimiser step: the actor and critic updates now pass each network's own update count to the AMSGrad updater and advance it after every update (the count is saved with the model). Previously the step was always 0, so the bias correction was that of the first step for the whole run. Outputs of DDPG training runs change.
- Pricing agent configuration: the training flag, model folder and DDPG hyperparameters are now read from the loaded configuration when each agent is constructed instead of once when the agent classes are first loaded, so a second configuration in the same JVM (tests, multi-run tools) no longer reuses the first one's values. `simulation.parallelSimulation=true` is now rejected with Stackelberg or Lyapunov pricing, and `parallelSimulation` defaults to `false` on every load. Outputs of single-configuration runs are unchanged.
- Aggregate success counts: successful tasks in the aggregate CSV (`Tasks successfully executed` and the per-tier columns), the text log, the `METRICS` lines (`tasks_*_ok`) and the success-rate SLO are now counted from the terminal status of each task. Previously they were sent minus failed tasks, so tasks still in flight when the run stopped (right-censored) counted as successes; for example a short overload run with 0 successful tasks in the task ledger reported an 18% success rate. A new last aggregate CSV column `Right-censored tasks`, a text-log line and the `METRICS` keys `tasks_successful` and `tasks_right_censored` report them. The task ledger and the scalability CSV are unchanged; the aggregate CSV changes whenever tasks are right-censored.
- Current energy: the total energy in the `METRICS` lines (`energy_wh`) and in the temporal-bin `EnergyWh` column now meters the computing nodes up to the sampling time. Previously it returned the energy metered by the previous output, so it lagged one sample behind the per-tier values (the first sample read 0). Both outputs change; the end-of-run energy totals are unchanged.
- Simulation end: events scheduled at the same instant as the final `PRINT_LOG` event no longer run after it has written the outputs and terminated the simulation. Previously such an event (for example a task resolving exactly at the drain bound) could change a task after the aggregate CSV and task ledger were written, so the scalability CSV, written afterwards, could disagree with them. Outputs change only in runs with such a tie.
- Text log: the share of tasks not sent because their device died is now printed as a percentage (it printed the fraction followed by `%`), and the share of dead battery-powered devices prints 0 instead of `NaN` when no device has a battery. Text log only; CSV outputs are unchanged.
- Provider accounting seed: the `Seed` column of the provider CSV (`*_providers.csv`) is now empty for runs without `simulation.seed`. Previously it recorded `0`, which is indistinguishable from a run seeded with 0 although the unseeded run draws a fresh random stream. Outputs change only for unseeded runs.
- Carbon intensity provenance: the aggregate CSV now ends with a `Carbon intensity source` column holding `carbon.sourceLabel` (or its default). Previously the label was loaded but written to no output, so direct Java runs lost the provenance of their carbon intensities. Adds a column; existing columns and values are unchanged.
- Mobility lookups: the mobility path and the closest edge data centre are now keyed by update step (`floor(time / updateInterval)`), so lookups at any simulation time resolve for any `simulation.updateInterval`, and the last step holds after the horizon. Previously a non-integer interval failed (1.5 s with a null location, 0.1 s with a null access point), and the closest edge data centre was computed from the device's initial position at every step, so mobile devices never handed over to a nearer edge node. Outputs of runs with mobile devices change.
- Mobility durations: pause and mobility durations are now drawn uniformly from `[min, max]` as real numbers, and a device class with equal minimum and maximum (a deterministic duration) runs. Previously the draw used `Random.nextInt` on the truncated range, which failed with `bound must be positive` when the minimum equalled the maximum. Device classes with a negative minimum or a minimum above the maximum (`minPauseDuration`, `maxPauseDuration`, `minMobilityDuration`, `maxMobilityDuration`) are now rejected. Outputs of runs with mobile devices change because the random draw changes type.
- Task-leg transmission energy: the transfer of a task from the orchestrator to its destination now charges transmission energy to the node that sent it (the first node of its path) in `DefaultNetworkModel` and `CesNetworkModel`. Previously the device was charged for this leg as well as for the request leg it sent, so with an orchestrator other than the device its radio energy was counted twice. Outputs are unchanged while every device is its own orchestrator (see the orchestrator entry below).
- Orchestrator wiring (changes default outputs): a device is its own orchestrator only when it is declared with `isOrchestrator`; every other device resolves its orchestrator from `orchestration.deployment` (`EDGE` by default, its closest edge node in range). Previously every device orchestrated its own tasks, so `CLOUD`, `EDGE` and `MIST` gave identical outputs, the device-to-orchestrator and orchestrator-to-device legs (`DeviceToOrchestratorSeconds`, `OrchestratorToDeviceSeconds`) were always 0, and tasks could not fail for device mobility at the orchestrator. `orchestration.deployment` values other than `CLOUD`, `EDGE` and `MIST` (including an empty string) are now rejected, and `CLOUD` without a cloud node fails with an explicit error. **Outputs of every run with orchestrators enabled change**, including the default configuration; see `docs/ARCHITECTURE.md`.
- Unroutable placements: an orchestration algorithm that selects a sensor as offloading destination now stops the run with its error instead of printing a stack trace and sending the task to the sensor (`Orchestrator`, `CesOrchestrator`). A transfer whose endpoints have no network path is labelled `NO_ROUTE` in the task ledger instead of `FAILED_DUE_TO_DEVICE_MOBILITY`; aggregate counts are unchanged and still report these tasks among the mobility failures. Task-ledger failure labels change only for unroutable transfers.

## [v1.0.0]

### Added

Initial public software release of CES (Continuum Ecosystem Simulator),
corresponding to the simulator implementation published with the paper
*CES: A Validated, Reproducible, and Scalable Simulator for the Edge-Cloud
Continuum* (arXiv:2611.41387).

- **Java simulation engine (`ces/`)**: JSON-configured discrete-event simulator
  modeling devices, edge servers, cloud resources, static and temporal
  directional links, shared-bandwidth and FIFO transfers, variable weighted
  fluid sharing, calibrated worker lifecycles (`WorkerLifecycleExecutor`),
  canonical HTTP response handling (`CanonicalHttpNodeExtension`), pricing
  models (Fixed, Load-Proportional, Stackelberg, Lyapunov, DDPG), energy, and
  operational carbon accounting.
- **Core physical server harness (`tools/`)**: standard-library persistent FIFO
  worker pool (`tools/local_concurrent_executor.py`,
  `tools/server_timing/separated_local_executor.py`), deterministic real-input
  workloads (`scalar`, `image`, `compression`, `object-retrieval`), fail-fast
  Linux physical-core affinity verification, bounded component/poll-window
  instrumentation, and the canonical full-payload HTTP server harness
  (`tools/network/canonical_http_collector.py`,
  `tools/network/serve_canonical_http_agent.py`).
- **Experiment platform and web interface (`gui/`, `docker/`)**: FastAPI
  backend with SQLite metadata and Redis/RQ job execution, React and TypeScript
  scenario configuration and result inspection UI, local/Docker/SSH/OpenShift
  adapters, and multi-stage native/CUDA container runtime (`Dockerfile.simulation`).
- **Examples, schemas, and automated verification**: JSON schemas (`schemas/`),
  smoke scenarios (`examples/ces_continuum_smoke.json`,
  `examples/ces_sustained_overload_smoke.json`), documentation (`docs/`), and
  GitHub Actions CI, CodeQL, dependency review, and container smoke workflows.
