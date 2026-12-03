# CES — Continuum Ecosystem Simulator

CES is research software for simulating task execution across devices, edge servers, and cloud resources. It models task placement, compute and network delays, pricing, energy, and operational carbon. A web interface supports scenario configuration, execution, and result inspection.

The [CES preprint](https://arxiv.org/abs/2611.41387) compares simulated server and network delays with physical measurements, checks whether runs on different computing environments produce identical outputs, and evaluates scalability up to 30,000 simulated devices.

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

The direct Java JSON interface supports calibrated worker lifecycles and weighted bandwidth sharing for overlapping transfers. The GUI supports a subset of the direct Java JSON configuration. Absolute service profiles, worker turnover profiles, and certain transport-overhead settings require the direct Java workflow. See [model scope](docs/ARCHITECTURE.md).

The core physical server harness (persistent FIFO worker pool, separated arrival producer/collector, and canonical HTTP server) is available under `tools/`. See [core physical server harness](docs/SERVER_HARNESS.md).

## Develop and test

Activate the virtual environment, then run `make test`. This checks repository hygiene, Python tests, frontend tests and compilation, and Java tests. Live integration tests require a dedicated running backend and are excluded from this command.

See [CONTRIBUTING.md](CONTRIBUTING.md) for development and [SECURITY.md](SECURITY.md) for deployment boundaries. The backend has no application authentication; local services bind to loopback.

## License

CES is distributed under [GPL-3.0](LICENSE). It builds on EISim and the PureEdgeSim-derived core; retain the source notices and [attribution](NOTICE.md).

## Citation

```bibtex
@misc{do2026cesvalidatedreproduciblescalable,
      title={CES: A Validated, Reproducible, and Scalable Simulator for the Edge-Cloud Continuum},
      author={Nam Do and Rezwan Ahmad Nayreed and Henna Kokkonen and Hassan Mehmood and Vu Truong and Lauri Lovén},
      year={2026},
      eprint={2611.41387},
      archivePrefix={arXiv},
      primaryClass={cs.DC},
      url={https://arxiv.org/abs/2611.41387},
}
```
