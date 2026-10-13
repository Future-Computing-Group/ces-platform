# CES — Continuum Ecosystem Simulator

CES is research software for simulating task execution across devices, edge servers, and cloud resources. It models task placement, compute and network delays, pricing, energy, and operational carbon. A web interface supports scenario configuration, execution, and result inspection.

This repository contains the platform. The companion [FGCS artifact repository](https://github.com/Future-Computing-Group/ces-fgcs-artifacts) is being prepared separately for the paper's configurations, measurements, and reproduction commands. This software snapshot does not identify every historical version used in those experiments.

## Run a simulation

Install a JDK (17 or later) and Maven (3.8 or later). Native dependencies are large; allow several GiB of free disk space for the first build.

```sh
git clone git@github.com:Future-Computing-Group/ces-platform.git
cd ces-platform
make build-java
make smoke
```

The example writes results to `/tmp/ces-continuum-smoke-output` and clears that example output directory on each run. Copy the JSON and change `paths` before using it for your own runs. See [configuration and outputs](docs/CONFIGURATION.md).

## Run the web interface

Also install Python 3.12 or later, Node.js 22.12 or later, and Docker with Compose. These commands use the native CPU simulator image.

```sh
python3 -m venv .venv
source .venv/bin/activate
make install
make build-sim
make start
```

Open `http://127.0.0.1:5173`. The backend listens on port 8000. `make start` starts or reuses Redis and starts the workers. Use `make status` to inspect these processes and `make stop` to stop them. Compose-managed Redis is stopped separately with `docker compose down`.

Optional settings belong in an ignored local `config.json`, copied from [config.example.json](config.example.json), or in environment variables. The developer CLI does not load `.env` files automatically; export variables in the shell that starts it.

The GUI supports a subset of the direct Java JSON configuration. Absolute service profiles, worker turnover profiles, and certain transport-overhead settings require the direct Java workflow. See [model scope](docs/ARCHITECTURE.md).

## Develop and test

Activate the virtual environment, then run `make test`. This checks repository hygiene, Python tests, frontend tests and compilation, and Java tests. Live integration tests require a dedicated running backend and are excluded from this command.

See [CONTRIBUTING.md](CONTRIBUTING.md) for development and [SECURITY.md](SECURITY.md) for deployment boundaries. The backend has no application authentication; local services bind to loopback.

## License and citation

CES is distributed under [GPL-3.0](LICENSE). It builds on EISim and the PureEdgeSim-derived core; retain the source notices and [attribution](NOTICE.md).

Until a software release DOI is available, cite this repository and the exact commit you used. A submission-ready release and the paper artifact deposit are still being prepared; no DOI or paper acceptance is claimed here.
