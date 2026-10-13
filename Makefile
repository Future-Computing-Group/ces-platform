PYTHON ?= python3
NPM ?= npm
MAVEN ?= mvn

.PHONY: help install install-backend install-frontend build-java build-sim start stop status check-repo test test-python test-backend test-frontend test-java smoke

help:
	@printf '%s\n' 'CES platform' '  make install         Install backend and frontend dependencies' '  make build-java      Build and test the native Java runtime' '  make build-sim       Build the local simulator Docker image' '  make start           Start the local GUI, backend, and workers' '  make stop            Stop processes started by the CLI' '  make test            Run repository checks and component tests' '  make smoke           Run the example with the built Java runtime'

install: install-backend install-frontend

install-backend:
	$(PYTHON) -m pip install -r gui/backend/requirements.txt -r gui/backend/tests/requirements.txt

install-frontend:
	cd gui/frontend && $(NPM) ci

build-java:
	cd ces && $(MAVEN) -Pnative package -Dassembly.skipAssembly=true -B -ntp

build-sim:
	$(PYTHON) tools/ces_dev.py build-image --maven-profile native

start:
	$(PYTHON) tools/ces_dev.py start

stop:
	$(PYTHON) tools/ces_dev.py stop

status:
	$(PYTHON) tools/ces_dev.py status

check-repo:
	$(PYTHON) tools/check_repo_hygiene.py

test: check-repo test-python test-backend test-frontend test-java

test-python:
	$(PYTHON) -m pytest tools/tests docker/tests -q

test-backend:
	cd gui/backend && $(PYTHON) -m pytest tests -m "not integration" -q

test-frontend:
	cd gui/frontend && $(NPM) test
	cd gui/frontend && $(NPM) run build

test-java:
	cd ces && $(MAVEN) -Pnative test -B -ntp

smoke:
	java -cp 'ces/target/ces-1.0.0.jar:ces/target/lib/*' fi.oulu.fcg.ces.Main --config examples/ces_continuum_smoke.json
