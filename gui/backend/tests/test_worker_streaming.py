"""
Backend tests for worker / Docker runner integration and Redis streaming.

These tests mock Docker and Redis so they do not require a real daemon.
"""

import asyncio
import json
import os
import sys
import tempfile
import pytest
from unittest import mock

# Ensure backend package imports resolve when tests run from repo root.
BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

from services import docker_runner, metrics_streamer, task_queue
from sim_worker import tasks as worker


async def _async_true(*args, **kwargs):
    return True


def _stub_db(monkeypatch):
    # Patch the services.database module directly because sim_worker.tasks imports from there
    monkeypatch.setattr("services.database.update_experiment_status", _async_true)
    monkeypatch.setattr("services.database.update_experiment_container_id", _async_true)
    monkeypatch.setattr("services.database.update_experiment_output_dirs", _async_true)
    monkeypatch.setattr("services.database.append_metrics_batch", _async_true)


def test_worker_publishes_metrics_and_logs(monkeypatch):
    """Verify that METRICS lines and plain logs cause Redis publishes."""

    class FakeContainer:
        id = "fake123"

        def logs(self, stream=True, follow=True):
            yield b"hello\n"
            yield b'METRICS {"sim_time": 1.0, "edge_profit": 10.0, "avg_user_utility": 0.7}\n'

        def wait(self):
            return {"StatusCode": 0}

        def reload(self):
            self.attrs = {"State": {"OOMKilled": False}}

    fake_container = FakeContainer()

    with (
        mock.patch.object(
            docker_runner, "create_and_start_container", return_value=fake_container
        ),
        mock.patch.object(docker_runner, "stop_and_remove_container") as stop_mock,
        mock.patch.object(metrics_streamer, "publish_log") as pub_log,
        mock.patch.object(metrics_streamer, "publish_logs_batch") as pub_logs_batch,
        mock.patch.object(metrics_streamer, "publish_metrics") as pub_metrics,
        mock.patch.object(
            metrics_streamer, "publish_metrics_batch"
        ) as pub_metrics_batch,
        mock.patch.object(metrics_streamer, "publish_state") as pub_state,
    ):

        _stub_db(monkeypatch)
        worker.run_simulation_job("exp-test", {"cpu_limit": 1.0, "mem_limit_mb": 512})

        assert stop_mock.called
        # Logs go through either single publish or batch publish
        assert pub_log.called or pub_logs_batch.called
        # Metrics go through either single publish or batch publish
        assert pub_metrics.called or pub_metrics_batch.called
        assert pub_state.called


@pytest.mark.parametrize(
    "oom_killed, expected_reason", [(False, "EXIT_137"), (True, "OOM_KILLED")]
)
def test_worker_marks_failed_on_nonzero_exit(monkeypatch, oom_killed, expected_reason):
    """If Docker exits with non-zero status, worker must mark FAILED and publish state."""

    class FakeContainer:
        id = "fail123"

        def logs(self, stream=True, follow=True):
            if False:
                yield b""  # pragma: no cover

        def wait(self):
            return {"StatusCode": 137}

        def reload(self):
            self.attrs = {"State": {"OOMKilled": oom_killed}}

    fake = FakeContainer()

    with (
        mock.patch.object(
            docker_runner, "create_and_start_container", return_value=fake
        ),
        mock.patch.object(docker_runner, "stop_and_remove_container") as stop_mock,
        mock.patch.object(metrics_streamer, "publish_log") as _pub_log,
        mock.patch.object(metrics_streamer, "publish_metrics") as _pub_metrics,
        mock.patch.object(metrics_streamer, "publish_state") as pub_state,
    ):

        _stub_db(monkeypatch)
        worker.run_simulation_job("exp-fail", {})

        assert stop_mock.called
        # SIGKILL and confirmed container OOM are different diagnoses.
        pub_state.assert_called_with(
            "exp-fail", {"status": "failed", "reason": expected_reason}
        )


def test_worker_timeout_watchdog(monkeypatch):
    """If runtime exceeds max_duration_sec, container should be killed and status failed."""

    class FakeContainer:
        id = "timeout123"

        def __init__(self):
            self._logs_yielded = False

        def logs(self, stream=True, follow=True):
            # Simulate long-running: yield a single line then block inside worker until timeout triggers kill()
            if not self._logs_yielded:
                self._logs_yielded = True
                yield b"starting\n"

            # no further yields; worker loop relies on time-based watchdog
            while False:
                yield b""  # pragma: no cover

        def wait(self):
            return {"StatusCode": 1}

        def reload(self):
            self.attrs = {"State": {"OOMKilled": False}}

        def kill(self):
            # No-op for test
            return

    fake = FakeContainer()

    with (
        mock.patch.object(
            docker_runner, "create_and_start_container", return_value=fake
        ),
        mock.patch.object(docker_runner, "stop_and_remove_container") as stop_mock,
        mock.patch.object(metrics_streamer, "publish_log") as _pub_log,
        mock.patch.object(metrics_streamer, "publish_metrics") as _pub_metrics,
        mock.patch.object(metrics_streamer, "publish_state") as pub_state,
    ):

        _stub_db(monkeypatch)
        # Very small timeout to trigger watchdog quickly
        worker.run_simulation_job("exp-timeout", {"max_duration_sec": 0})

        assert stop_mock.called
        # state may be FAILED without explicit reason here; assert at least FAILED is emitted at some point
        called_payloads = [args[1] for args, _ in pub_state.call_args_list]
        assert any(p.get("status") == "failed" for p in called_payloads)


def test_task_queue_enqueues_with_experiment_id(monkeypatch):
    """task_queue must call RQ with job_id equal to experiment_id and correct function path."""

    class DummyJob:
        def __init__(self, job_id: str):
            self.id = job_id

    class DummyQueue:
        def __init__(self):
            self.last_kwargs = None

        def enqueue(self, func_path, **kwargs):
            self.last_kwargs = (func_path, kwargs)
            return DummyJob(job_id=kwargs["job_id"])

    q = DummyQueue()
    monkeypatch.setattr(task_queue, "_queue", q)

    job_id = task_queue.enqueue_simulation_job("exp-queue", {"foo": "bar"})

    assert job_id == "exp-queue"
    func_path, kwargs = q.last_kwargs
    assert func_path == "sim_worker.tasks.run_simulation_job"
    assert kwargs["job_id"] == "exp-queue"
    assert kwargs["kwargs"]["experiment_id"] == "exp-queue"


def test_log_buffer_treats_edge_profit_as_cumulative(monkeypatch):
    """Edge profit emitted by SimLog is cumulative and must not be re-accumulated."""
    published = []

    async def fake_publish_metrics(exp_id, payload):
        published.append(payload)

    async def fake_append_metrics_batch(*args, **kwargs):
        return True

    monkeypatch.setattr(metrics_streamer, "publish_metrics", fake_publish_metrics)
    monkeypatch.setattr(
        "services.database.append_metrics_batch", fake_append_metrics_batch
    )

    async def _run():
        buf = worker.LogBuffer("exp-cumulative-test")
        await buf.add_metric({"sim_time": 1.0, "edge_profit": 100.0})
        await buf.add_metric({"sim_time": 2.0, "edge_profit": 110.0})
        assert published[-1]["cumulative_net_profit"] == 110.0
        assert buf.cumulative_profit == 110.0

    asyncio.run(_run())


def test_log_buffer_prefers_ces_metrics_env(monkeypatch):
    """Worker metrics tuning should prefer CES env names while accepting legacy aliases."""
    monkeypatch.setenv("EISIM_METRICS_DB_BATCH_SIZE", "7")
    monkeypatch.setenv("CES_METRICS_DB_BATCH_SIZE", "9")
    monkeypatch.setenv("EISIM_METRICS_DB_FLUSH_INTERVAL", "2.5")
    monkeypatch.setenv("CES_METRICS_DB_FLUSH_INTERVAL", "3.5")
    monkeypatch.setenv("EISIM_SQLITE_METRICS_MODE", "strict")
    monkeypatch.setenv("CES_SQLITE_METRICS_MODE", "best_effort")

    buf = worker.LogBuffer("exp-ces-env")

    assert buf.metrics_db_batch_size == 9
    assert buf.metrics_db_flush_interval == 3.5
    assert buf.sqlite_metrics_mode == "best_effort"


def test_log_buffer_accepts_legacy_metrics_env(monkeypatch):
    """Older worker launch scripts can still configure metrics with EISIM env names."""
    monkeypatch.setenv("EISIM_METRICS_DB_BATCH_SIZE", "7")
    monkeypatch.setenv("EISIM_METRICS_DB_FLUSH_INTERVAL", "2.5")
    monkeypatch.setenv("EISIM_SQLITE_METRICS_MODE", "strict")

    buf = worker.LogBuffer("exp-legacy-env")

    assert buf.metrics_db_batch_size == 7
    assert buf.metrics_db_flush_interval == 2.5
    assert buf.sqlite_metrics_mode == "strict"


def test_log_buffer_writes_host_side_debug_log(monkeypatch):
    """Worker should maintain a host-accessible real-time log file."""
    tmp_dir = tempfile.mkdtemp(prefix="ces_worker_log_test_")
    log_path = os.path.join(tmp_dir, "exp-host-log.log")

    async def fake_publish_log(*args, **kwargs):
        return True

    async def fake_publish_metrics(*args, **kwargs):
        return True

    async def fake_append_metrics_batch(*args, **kwargs):
        return True

    monkeypatch.setattr(worker, "_host_container_log_path", lambda exp_id: log_path)
    monkeypatch.setattr(metrics_streamer, "publish_log", fake_publish_log)
    monkeypatch.setattr(metrics_streamer, "publish_metrics", fake_publish_metrics)
    monkeypatch.setattr(
        "services.database.append_metrics_batch", fake_append_metrics_batch
    )

    async def _run():
        buf = worker.LogBuffer("exp-host-log")
        await buf.add_log("hello world")
        await buf.add_metric({"sim_time": 1.0, "edge_profit": 12.5})

    asyncio.run(_run())

    with open(log_path, "r", encoding="utf-8") as f:
        content = f.read()

    assert "hello world" in content
    assert "METRICS" in content


def test_artifacts_manifest_written_to_host_folder(monkeypatch):
    """Worker should materialize a host-side artifacts manifest per experiment."""
    tmp_root = tempfile.mkdtemp(prefix="ces_artifacts_test_")
    exp_id = "exp-artifacts-manifest"
    art_dir = os.path.join(tmp_root, "simulations", exp_id)
    log_path = os.path.join(tmp_root, "container_logs", f"{exp_id}.log")
    output_dir = os.path.join(tmp_root, "output")
    model_dir = os.path.join(tmp_root, "models")
    config_path = os.path.join(tmp_root, "config.json")

    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(model_dir, exist_ok=True)
    os.makedirs(art_dir, exist_ok=True)
    with open(config_path, "w", encoding="utf-8") as f:
        f.write("{}")

    monkeypatch.setattr(worker, "_host_artifacts_dir", lambda _exp_id: art_dir)
    monkeypatch.setattr(worker, "_host_container_log_path", lambda _exp_id: log_path)

    worker._write_artifacts_manifest(
        exp_id,
        output_dir=output_dir,
        model_dir=model_dir,
        config_json_path=config_path,
    )

    manifest_path = os.path.join(art_dir, "artifacts.json")
    assert os.path.exists(manifest_path)
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    assert manifest["experiment_id"] == exp_id
    assert manifest["container_log_file"] == log_path
    assert manifest["output_dir"] == output_dir
    assert manifest["model_dir"] == model_dir
    assert manifest["config_json_path"] == config_path


def test_worker_materializes_distinct_load_patterns_into_java_config(monkeypatch):
    """
    End-to-end worker contract test:
    for different load patterns, the generated CES_CONFIG_JSON sent to Docker
    must contain explicit (and different) multipliers/intervals.
    """
    captured_configs = []

    class FakeContainer:
        id = "cfg123"

        def logs(self, stream=True, follow=True):
            yield b"boot\n"

        def wait(self):
            return {"StatusCode": 0}

        def reload(self):
            self.attrs = {"State": {"OOMKilled": False}}

    def _capture_create_and_start_container(*args, **kwargs):
        captured_configs.append(kwargs.get("config", {}))
        return FakeContainer()

    with (
        mock.patch.object(
            docker_runner,
            "create_and_start_container",
            side_effect=_capture_create_and_start_container,
        ),
        mock.patch.object(docker_runner, "stop_and_remove_container"),
        mock.patch.object(metrics_streamer, "publish_log"),
        mock.patch.object(metrics_streamer, "publish_metrics"),
        mock.patch.object(metrics_streamer, "publish_state"),
    ):

        _stub_db(monkeypatch)

        common = {
            "topology": "C",
            "server_count": 20,
            "device_count": 1000,
            "duration": 60,
            "iterations": 1,
            "pricing_model": "DDPG",
            "execution_mode": "both",
            "target": "local",
            "seed": 42,
        }

        worker.run_simulation_job(
            "exp-steady-pattern", {**common, "load_pattern": "steady"}
        )
        worker.run_simulation_job(
            "exp-burst-pattern", {**common, "load_pattern": "burst"}
        )

    assert len(captured_configs) >= 2

    steady_cfg = json.loads(captured_configs[-2]["CES_CONFIG_JSON"])
    burst_cfg = json.loads(captured_configs[-1]["CES_CONFIG_JSON"])

    assert "loadPattern" in steady_cfg
    assert "loadPattern" in burst_cfg

    steady_lp = steady_cfg["loadPattern"]
    burst_lp = burst_cfg["loadPattern"]

    assert steady_lp["pattern"] == "steady"
    assert burst_lp["pattern"] == "burst"

    assert len(steady_lp["multipliers"]) == len(steady_lp["intervals"])
    assert len(burst_lp["multipliers"]) == len(burst_lp["intervals"])
    assert len(steady_lp["multipliers"]) > 0
    assert len(burst_lp["multipliers"]) > 0

    # Contract: burst must differ from steady and contain spikes.
    assert burst_lp["multipliers"] != steady_lp["multipliers"]
    assert any(float(m) > 1.0 for m in burst_lp["multipliers"])
