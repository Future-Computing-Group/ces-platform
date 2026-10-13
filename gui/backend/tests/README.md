# Backend tests

Run `make test-backend` from the root after installing dependencies. Tests use mocks, synthetic inputs, and temporary files. Paper campaign scripts are not needed.

Tests marked `integration` contact a running backend and may change its experiment state. Run them only against a dedicated disposable instance with the test dependencies installed.
