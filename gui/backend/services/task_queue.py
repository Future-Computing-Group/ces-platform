"""
Redis-backed task queue abstraction for simulation jobs.

This module is intentionally thin: FastAPI only enqueues jobs here.
RQ workers (see worker/worker.py) actually execute the simulations.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from redis import Redis
from redis.exceptions import RedisError
from rq import Queue
from rq.job import Job

try:
    from rq.command import send_stop_job_command  # RQ >= 1.7
except Exception:  # pragma: no cover
    send_stop_job_command = None


_redis_client: Redis | None = None
_queue: Queue | None = None


def _get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        url = os.getenv("CES_REDIS_URL") or os.getenv(
            "EISIM_REDIS_URL", "redis://localhost:6379/0"
        )
        _redis_client = Redis.from_url(url)
    return _redis_client


def get_queue() -> Queue:
    """Return the RQ queue used for simulation jobs."""
    global _queue

    if _queue is None:
        redis = _get_redis()
        queue_name = (
            os.getenv("CES_QUEUE_NAME")
            or os.getenv("EISIM_QUEUE_NAME")
            or "ces_simulations"
        )
        _queue = Queue(name=queue_name, connection=redis)
    return _queue


def _queue_name() -> str:
    return (
        os.getenv("CES_QUEUE_NAME")
        or os.getenv("EISIM_QUEUE_NAME")
        or "ces_simulations"
    )


def enqueue_simulation_job(experiment_id: str, payload: Dict[str, Any]) -> str:
    """
    Enqueue a simulation job for execution by a worker.

    The worker entrypoint is sim_worker.tasks.run_simulation_job.
    """
    q = get_queue()

    # We import lazily so that FastAPI startup does not require worker pkg for basic operations.
    job = q.enqueue(
        "sim_worker.tasks.run_simulation_job",
        kwargs={"experiment_id": experiment_id, "payload": payload},
        job_id=experiment_id,
        job_timeout=-1,  # Prevent default 180s timeout
        failure_ttl=7 * 24 * 3600,  # keep failure info for 7 days
        result_ttl=0,  # we store results in SQLite, no need for RQ result
    )
    return job.id


def cancel_simulation_job(experiment_id: str) -> bool:
    """
    Cancel a queued/started RQ job for the given experiment ID.

    Returns True when a cancel/stop signal is issued, False otherwise.
    """
    redis = _get_redis()
    try:
        job = Job.fetch(experiment_id, connection=redis)
    except Exception:
        return False

    try:
        status = job.get_status(refresh=True)
    except Exception:
        status = None

    # Queued/deferred jobs can be cancelled directly.
    if status in {"queued", "deferred", "scheduled"}:
        try:
            job.cancel()
            return True
        except Exception:
            return False

    # Started jobs require a stop command to the worker.
    if status == "started":
        if send_stop_job_command is None:
            return False
        try:
            send_stop_job_command(redis, job.id)
            return True
        except Exception:
            return False

    return False


def get_all_queued_job_ids() -> list[str]:
    """
    Get all job IDs currently in the queue (queued status).

    Returns:
        List of experiment IDs that are queued
    """
    q = get_queue()
    return q.job_ids


def clear_all_queued_jobs() -> int:
    """
    Clear all queued jobs from the RQ queue.
    This is a bulk operation that is much faster than cancelling jobs individually.

    Returns:
        Number of jobs cleared
    """
    q = get_queue()
    count = len(q)
    q.empty()
    return count


def get_queue_length() -> int:
    """Get the number of jobs currently in the queue."""
    q = get_queue()
    return len(q)


def get_job_queue_position(experiment_id: str) -> Optional[int]:
    """Return a one-based RQ queue position, or None when the job is not queued."""
    try:
        return get_queue().job_ids.index(experiment_id) + 1
    except (ValueError, RedisError):
        return None


def get_job_status(experiment_id: str) -> Optional[str]:
    """
    Return the current RQ status for a job id.

    Returns None when the job does not exist in Redis anymore.
    """
    redis = _get_redis()
    try:
        job = Job.fetch(experiment_id, connection=redis)
    except Exception:
        return None
    try:
        status = job.get_status(refresh=True)
        return str(getattr(status, "value", status)) if status is not None else None
    except Exception:
        return None


def get_job_failure_details(experiment_id: str) -> str:
    """Return retained RQ exception evidence; redaction occurs before persistence."""
    try:
        job = Job.fetch(experiment_id, connection=_get_redis())
        return str(job.exc_info or "")[-16000:]
    except Exception:
        return ""


def count_active_workers() -> int:
    """
    Count live RQ worker heartbeats.

    RQ 2.x stores workers under `rq:worker:<id>` keys.
    """
    return len(_active_worker_ids())


def get_active_worker_ids(limit: int = 200) -> List[str]:
    """Return active worker IDs from Redis heartbeat keys."""
    return _active_worker_ids()[: max(1, int(limit))]


def _decode_redis(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _active_worker_ids() -> List[str]:
    """Return live workers for this queue, excluding stale shutdown-marker hashes."""
    redis = _get_redis()
    out: List[str] = []
    for key in redis.scan_iter(match="rq:worker:*", count=200):
        fields = {
            _decode_redis(name): _decode_redis(value)
            for name, value in redis.hgetall(key).items()
        }
        if fields.get("state") not in {"idle", "busy"}:
            continue
        if fields.get("death"):
            continue
        if not fields.get("last_heartbeat") or redis.ttl(key) <= 0:
            continue
        queues = {
            name.strip() for name in fields.get("queues", "").split(",") if name.strip()
        }
        if _queue_name() not in queues:
            continue
        raw = _decode_redis(key)
        out.append(raw.split("rq:worker:", 1)[-1])
    out.sort()
    return out
