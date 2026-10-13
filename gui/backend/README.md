# Backend

FastAPI serves the configuration and experiment API. Redis and RQ run background simulation jobs and stream metrics. SQLite stores local records under the ignored `data/` directory.

Use `make start` from the repository root after setup. For a backend-only development session, activate the virtual environment and run:

```sh
cd gui/backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

This starts the API; queue execution also needs Redis, an RQ worker, and the simulator image. `make start` manages those components. API documentation is at `http://127.0.0.1:8000/docs`.

Run `make test-backend` from the root for tests that do not need live services. Optional variables are listed in `.env.example`; export them before starting. Read the root security policy before shared deployment.
