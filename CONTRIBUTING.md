# Contributing to CES

CES is research software, so changes should be easy to audit, verify, and reproduce. Start from the setup commands in [README.md](README.md).

## Workflow

- Create a feature branch from `main` and open a pull request rather than pushing directly to `main`.
- Keep changes focused and small. Explain the motivation, resulting behavior, and verification steps in the pull request description.
- Add or update tests for every behavior change, and use type annotations in new Python and TypeScript code.
- Integrate software changes prototyped in internal research workspaces through a branch, pull request, and tests here so `ces-platform` remains the single source of truth for maintained software.

## Testing and verification

Run the full check suite before opening or updating a pull request:

```sh
make test
```

Individual targets in the `Makefile`:

- `make check-repo` — runs `tools/check_repo_hygiene.py` on tracked and non-ignored new files (catches generated outputs, local configs, large files, and common secret filenames; not a complete secret scanner).
- `make test-python` — runs hermetic tests for developer tooling, the core physical server harness (`tools/tests/`), and the container entrypoint (`docker/tests/`).
- `make test-backend` — runs FastAPI backend unit tests (`gui/backend/tests/`, excluding `integration`).
- `make test-frontend` — runs Vitest (`npm test`) and checks the production Vite build (`npm run build`).
- `make test-java` — runs the Maven native simulator test suite (`ces/`).
- `make build-java` and `make smoke` — packages the native Java simulator and executes the smoke scenario (`examples/ces_continuum_smoke.json`).

Backend tests marked `integration` contact a live backend; run them only against a dedicated instance with disposable data. Pull requests must pass CI (`.github/workflows/ci.yml`: `Repository hygiene`, `Python tests`, `Frontend tests`, and `Java tests`), along with `.github/workflows/smoke-and-container.yml` (Java package/smoke, physical server harness CLI smoke, and native simulation container build/smoke), `.github/workflows/codeql.yml`, and `.github/workflows/dependency-review.yml`.

## Repository hygiene and security

- Keep generated experiment outputs, worker logs, SQLite databases, model checkpoints, virtual environments, credentials, and local target configurations out of Git.
- Commit only shareable example templates such as `config.example.json` and `gui/backend/.env.example`; keep local overrides (`config.json`, `*.local.json`, `.env`, keys, tokens) untracked.
- Follow [SECURITY.md](SECURITY.md) for deployment boundaries and reporting vulnerabilities.

## Documentation and scientific changes

- Document CLI, configuration, or architecture updates in [README.md](README.md) or the relevant guide under `docs/` ([ARCHITECTURE.md](docs/ARCHITECTURE.md), [CONFIGURATION.md](docs/CONFIGURATION.md), [SERVER_HARNESS.md](docs/SERVER_HARNESS.md)).
- Use `$...$` for inline math and `$$...$$` for display math in Markdown so equations render cleanly on GitHub.
- For changes to simulation models, timing or accounting contracts, or measurement semantics, explicitly document assumptions, measurement units, and any effect on existing outputs. Do not silently alter model defaults or dependencies.
- Keep paper-specific campaign protocols, frozen experimental runtimes, and raw measurement datasets out of this repository; record exact commit SHAs and runtime digests separately when citing a software version.
- Retain GPL-3.0 licensing and provenance notices in [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md) when modifying inherited simulation core files.
