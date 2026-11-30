# Release preparation

Before a public release, run `make test` from a fresh checkout, build the simulator runtime, and run the example. Verify the local GUI against that runtime. Review dependencies and redistribution notices, choose an immutable release tag, and archive source and runtime identities. Record the exact commit in the software citation.

The runtime publishing workflow is manual. It builds native and CUDA images under the `ces-platform-sim` package name, separate from historical paper runtime packages. Dispatching it publishes images; local tests do not. Update runtime configuration only after verifying the published image digest or SIF checksum.

The paper artifact repository separately records historical campaign versions and data. It must not substitute this source for those versions without verification. This repository is being prepared for future public release; it is not a declaration that the submission artifacts are complete.

## Preparation checks — 2026-10-13

The source migration preserves all 147 Java source and test files, both examples, the Dockerfile, runtime Python lock, frontend dependency lock, and server preset values. The backend now loads its server presets from a shipped configuration file rather than relying on generated local settings. Remote defaults no longer contain a researcher's account or laboratory gateway.

The Java package and direct example, frontend build, and component tests were checked locally. Docker was unavailable, so container builds and a complete GUI-submitted run remain unverified. One Java parity test depends on a legacy settings fixture and is skipped; the backend also has an opt-in real-runtime smoke test. The local receipt in the research workspace records the complete test counts and environments.

The unchanged frontend dependency lock has 10 npm audit findings (6 high, 4 moderate) as of this check. Direct affected packages include Axios and Vitest. Resolve and retest these before the public release. Dependency versions were preserved during the feature freeze; these findings are not a statement that every advisory is exploitable in the browser deployment.

## Platform verification on 2026-11-30

The native Maven package passed 260 Java tests. The backend passed 617 tests, with one skipped and 43 live integration tests deselected. The CLI and container entrypoint passed 49 tests. All 168 frontend tests passed, and Vite built the production bundle. The native smoke example generated 25 tasks and recorded 10 successful completions and 15 deadline failures.

The newly built platform JAR also replayed the 25 four-worker object retrieval traces from the 2026.11.28 network archive. Each task, worker and HTTP CSV matched its archived counterpart byte for byte (75 files). This check covers simulation replay for that cohort. It reuses the existing physical measurements. The separate FGCS artifact package owns those measurements, campaign runtimes, scoring scripts and expected results. Record both the maintained platform commit and each campaign's original source or runtime identity in that package.
