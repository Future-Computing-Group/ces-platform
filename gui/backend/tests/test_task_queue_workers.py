from unittest.mock import MagicMock

from services import task_queue


def _worker(
    state: str, heartbeat: str = "2026-08-12T05:28:38Z", queues: str = "ces_simulations"
):
    return {
        b"state": state.encode(),
        b"last_heartbeat": heartbeat.encode(),
        b"queues": queues.encode(),
    }


def test_active_worker_discovery_excludes_stale_shutdown_markers(monkeypatch):
    redis = MagicMock()
    live = b"rq:worker:live-worker"
    stale = b"rq:worker:stale-worker"
    redis.scan_iter.return_value = [stale, live]
    redis.hgetall.side_effect = lambda key: (
        {b"shutdown_requested_date": b"2026-08-12T04:47:37Z"}
        if key == stale
        else _worker("idle")
    )
    redis.ttl.return_value = 300
    monkeypatch.setattr(task_queue, "_get_redis", lambda: redis)

    assert task_queue.get_active_worker_ids() == ["live-worker"]
    assert task_queue.count_active_workers() == 1


def test_active_worker_discovery_requires_fresh_expiring_heartbeat_and_queue(
    monkeypatch,
):
    redis = MagicMock()
    keys = [
        b"rq:worker:busy",
        b"rq:worker:expired",
        b"rq:worker:other-queue",
        b"rq:worker:suspended",
        b"rq:worker:dead-with-ttl",
    ]
    redis.scan_iter.return_value = keys
    redis.hgetall.side_effect = lambda key: {
        keys[0]: _worker("busy"),
        keys[1]: _worker("idle"),
        keys[2]: _worker("idle", queues="another_queue"),
        keys[3]: _worker("suspended"),
        keys[4]: {**_worker("idle"), b"death": b"2026-08-12T05:35:06Z"},
    }[key]
    redis.ttl.side_effect = lambda key: -1 if key == keys[1] else 300
    monkeypatch.setattr(task_queue, "_get_redis", lambda: redis)

    assert task_queue.get_active_worker_ids() == ["busy"]


def test_active_worker_limit_is_applied_after_deterministic_sort(monkeypatch):
    redis = MagicMock()
    redis.scan_iter.return_value = [b"rq:worker:z", b"rq:worker:a"]
    redis.hgetall.return_value = _worker("idle")
    redis.ttl.return_value = 300
    monkeypatch.setattr(task_queue, "_get_redis", lambda: redis)

    assert task_queue.get_active_worker_ids(limit=1) == ["a"]


def test_queue_position_is_one_based_and_missing_jobs_return_none(monkeypatch):
    queue = MagicMock()
    queue.job_ids = ["first", "second"]
    monkeypatch.setattr(task_queue, "get_queue", lambda: queue)

    assert task_queue.get_job_queue_position("first") == 1
    assert task_queue.get_job_queue_position("second") == 2
    assert task_queue.get_job_queue_position("missing") is None


def test_rq_enum_status_is_normalized_for_failure_reconciliation(monkeypatch):
    from rq.job import JobStatus
    from unittest.mock import Mock

    job = Mock()
    job.get_status.return_value = JobStatus.FAILED
    monkeypatch.setattr(task_queue, "_get_redis", lambda: Mock())
    monkeypatch.setattr(task_queue.Job, "fetch", lambda *args, **kwargs: job)
    assert task_queue.get_job_status("failed") == "failed"
    job.get_status.return_value = JobStatus.STARTED
    assert task_queue.get_job_status("running") == "started"
    job.get_status.return_value = "finished"
    assert task_queue.get_job_status("completed") == "finished"


def test_retained_rq_exception_details_are_bounded(monkeypatch):
    from unittest.mock import Mock

    job = Mock(exc_info="x" * 20000)
    monkeypatch.setattr(task_queue, "_get_redis", lambda: Mock())
    monkeypatch.setattr(task_queue.Job, "fetch", lambda *args, **kwargs: job)
    assert len(task_queue.get_job_failure_details("failed")) == 16000
