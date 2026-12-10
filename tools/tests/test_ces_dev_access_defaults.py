"""Development CLI access-boundary tests."""

from unittest.mock import Mock

import pytest

from tools import ces_dev


def test_start_defaults_to_loopback_without_token_bootstrap():
    args = ces_dev.parser().parse_args(["start"])

    assert args.backend_host == "127.0.0.1"
    assert args.frontend_host == "127.0.0.1"
    assert not hasattr(args, "local_auto_auth")


def test_start_redis_reuses_a_healthy_default(monkeypatch):
    environment: dict[str, str] = {}
    monkeypatch.setattr(ces_dev, "redis_ping", lambda url: (True, "PONG"))

    selected = ces_dev.start_redis(environment)

    assert selected == "redis://127.0.0.1:6379/0"
    assert environment["CES_REDIS_URL"] == selected
    assert environment["EISIM_REDIS_URL"] == selected


def test_start_redis_rejects_an_explicit_incompatible_endpoint(monkeypatch):
    environment = {"CES_REDIS_URL": "redis://127.0.0.1:6388/0"}
    monkeypatch.setattr(ces_dev, "redis_ping", lambda url: (False, "NOAUTH Authentication required"))

    with pytest.raises(RuntimeError, match="not usable"):
        ces_dev.start_redis(environment)


def test_start_redis_reuses_the_isolated_compose_instance(monkeypatch):
    environment: dict[str, str] = {}
    monkeypatch.setattr(
        ces_dev,
        "redis_ping",
        lambda url: (url.endswith(":6380/0"), "PONG" if url.endswith(":6380/0") else "NOAUTH"),
    )
    monkeypatch.setattr(
        ces_dev, "_existing_compose_redis_url", lambda env: "redis://127.0.0.1:6380/0"
    )

    selected = ces_dev.start_redis(environment)

    assert selected == "redis://127.0.0.1:6380/0"
    assert environment["CES_REDIS_URL"] == selected


def test_start_redis_isolates_from_an_incompatible_default(monkeypatch):
    environment: dict[str, str] = {}
    ping_results = iter(
        [
            (False, "NOAUTH Authentication required"),
            (False, "connection refused"),
            (True, "PONG"),
        ]
    )
    monkeypatch.setattr(ces_dev, "redis_ping", lambda url: next(ping_results))
    monkeypatch.setattr(ces_dev, "_existing_compose_redis_url", lambda env: None)
    monkeypatch.setattr(ces_dev, "port_open", lambda host, port: port == 6379)
    monkeypatch.setattr(ces_dev, "_available_loopback_port", lambda: 6380)
    monkeypatch.setattr(ces_dev, "command_exists", lambda name: name == "docker")
    run_mock = Mock(return_value=Mock(returncode=0, stdout=""))
    monkeypatch.setattr(ces_dev, "run", run_mock)
    monkeypatch.setattr(ces_dev.time, "sleep", lambda seconds: None)

    selected = ces_dev.start_redis(environment)

    assert selected == "redis://127.0.0.1:6380/0"
    assert environment["CES_REDIS_URL"] == selected
    compose_environment = run_mock.call_args.kwargs["env"]
    assert compose_environment["CES_REDIS_PORT"] == "6380"


def test_rq_worker_command_uses_selected_redis_without_printing_credentials(monkeypatch):
    monkeypatch.setattr(ces_dev, "rq_command", lambda: ["rq"])
    redis_url = "redis://researcher:secret@queue.internal:6380/2"

    command, display_command = ces_dev.rq_worker_commands(
        "rq.worker.SimpleWorker", "ces_simulations", redis_url
    )

    assert redis_url in command
    assert "secret" not in " ".join(display_command)
    assert "queue.internal:6380/2" in display_command


@pytest.mark.parametrize(
    "argv",
    [
        ["--image", "ces-sim:named", "start"],
        ["start", "--image", "ces-sim:named"],
    ],
)
def test_start_runs_jobs_on_the_named_image(monkeypatch, argv):
    monkeypatch.setenv("CES_DOCKER_IMAGE", "ces-sim:inherited")
    args = ces_dev.parser().parse_args(argv)
    assert args.image == "ces-sim:named"

    seen: dict[str, str] = {}

    def stop_after_environment(environment):
        seen.update(environment)
        raise RuntimeError("stop before starting services")

    monkeypatch.setattr(ces_dev, "docker_image_present", lambda image: True)
    monkeypatch.setattr(ces_dev, "start_redis", stop_after_environment)

    assert ces_dev.start(args) == 1
    assert seen["CES_DOCKER_IMAGE"] == "ces-sim:named"
