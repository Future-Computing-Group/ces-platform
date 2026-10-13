# Contributing

Use the setup commands in the README. Keep changes small, explain the problem and resulting behavior, and include tests for changed functionality. Use type annotations in new Python and TypeScript code.

Run `make test` before proposing a change. Individual checks are `make test-python`, `make test-backend`, `make test-frontend`, and `make test-java`. Tests marked `integration` contact a live backend; use a separate instance with disposable data.

Keep generated results, environments, credentials, and local target configurations out of Git. `make check-repo` checks tracked files and non-ignored new files for common hygiene problems. It is not a complete secret scanner.

Document configuration or command changes in the README or the relevant short guide. For changes to scientific behavior, state the assumptions, measurement units, and effect on existing results. Paper protocols and data belong in the companion artifact repository.

Feature development is frozen while the submission releases are prepared. Packaging, documentation, and portability fixes should preserve scientific behavior. Do not upgrade model parameters or dependencies silently during this phase.
