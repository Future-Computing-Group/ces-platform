"""
Redis Streams-based log and metrics streaming.

Uses Redis Streams (XADD/XREAD) instead of pub/sub for:
- Persistent log history with configurable TTL
- Late-connecting clients can retrieve history
- Efficient batch operations
- Automatic stream trimming

Streams:
  - logs:<experiment_id>     - Log messages
  - metrics:<experiment_id>  - Objective-function metrics
  - state:<experiment_id>    - State transitions
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, AsyncIterator, Dict, List, Optional

from redis.asyncio import Redis

# Configuration
LOG_STREAM_MAX_LEN = 100000  # Increased to 100k for 60m simulation safety
LOG_STREAM_TTL_SECONDS = 3600 * 24  # 24 hours TTL for streams
BATCH_SIZE = 50  # Default batch size for operations


_redis_async: Redis | None = None
_loop: Any | None = None


def _get_redis_url() -> str:
    return os.getenv("CES_REDIS_URL") or os.getenv(
        "EISIM_REDIS_URL", "redis://localhost:6379/0"
    )


async def close_redis() -> None:
    """Explicitly close the Redis connection to avoid hanging on shutdown."""
    global _redis_async
    if _redis_async is not None:
        try:
            await _redis_async.aclose()
        except Exception:
            pass
        _redis_async = None


def get_async_redis() -> Redis:
    """Get or create async Redis connection for the current event loop."""
    global _redis_async, _loop
    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    if _redis_async is None or _loop != current_loop:
        if _redis_async is not None:
            # Explicitly close the old one if it belongs to a different loop
            # Note: This is rare in production but common in pytest
            pass
        _redis_async = Redis.from_url(
            _get_redis_url(), encoding="utf-8", decode_responses=True
        )
        _loop = current_loop
    return _redis_async


def _create_fresh_redis() -> Redis:
    """Create a fresh Redis connection (for subscriptions)."""
    return Redis.from_url(_get_redis_url(), encoding="utf-8", decode_responses=True)


# =============================================================================
# Single-item publish functions (backward compatible API)
# =============================================================================


async def publish_log(exp_id: str, payload: Dict[str, Any]) -> None:
    """Publish a log frame for an experiment using Redis Streams."""
    r = get_async_redis()
    stream_key = f"logs:{exp_id}"
    await r.xadd(
        stream_key,
        {"data": json.dumps(payload)},
        maxlen=LOG_STREAM_MAX_LEN,
        approximate=True,
    )


async def publish_metrics(exp_id: str, payload: Dict[str, Any]) -> None:
    """Publish a metrics frame for an experiment using Redis Streams."""
    r = get_async_redis()
    stream_key = f"metrics:{exp_id}"
    await r.xadd(
        stream_key,
        {"data": json.dumps(payload)},
        maxlen=LOG_STREAM_MAX_LEN,
        approximate=True,
    )


async def publish_state(exp_id: str, payload: Dict[str, Any]) -> None:
    """Publish a state frame, saving terminal failure evidence before Redis I/O."""
    if str(payload.get("status", "")).lower() == "failed":
        from services.diagnostics import capture_failure_safely

        report = await capture_failure_safely(
            exp_id, str(payload.get("reason") or ""), include_live=True
        )
        if report:
            payload = {**payload, "failure": report["failure"]}
    r = get_async_redis()
    stream_key = f"state:{exp_id}"
    await r.xadd(
        stream_key,
        {"data": json.dumps(payload)},
        maxlen=1000,  # State changes are less frequent
        approximate=True,
    )


# =============================================================================
# Batch publish functions (optimized for high throughput)
# =============================================================================


async def publish_logs_batch(exp_id: str, payloads: List[Dict[str, Any]]) -> None:
    """
    Publish multiple log frames in a single Redis pipeline.

    This is much more efficient than calling publish_log() in a loop.
    """
    if not payloads:
        return

    r = get_async_redis()
    stream_key = f"logs:{exp_id}"

    # Use pipeline for batch operations
    async with r.pipeline(transaction=False) as pipe:
        for payload in payloads:
            pipe.xadd(
                stream_key,
                {"data": json.dumps(payload)},
                maxlen=LOG_STREAM_MAX_LEN,
                approximate=True,
            )
        await pipe.execute()


async def publish_metrics_batch(exp_id: str, payloads: List[Dict[str, Any]]) -> None:
    """
    Publish multiple metrics frames in a single Redis pipeline.
    """
    if not payloads:
        return

    r = get_async_redis()
    stream_key = f"metrics:{exp_id}"

    async with r.pipeline(transaction=False) as pipe:
        for payload in payloads:
            pipe.xadd(
                stream_key,
                {"data": json.dumps(payload)},
                maxlen=LOG_STREAM_MAX_LEN,
                approximate=True,
            )
        await pipe.execute()


# =============================================================================
# History retrieval functions (new capability with Streams)
# =============================================================================


async def get_log_history(
    exp_id: str, count: int = 1000, start_id: str = "-", end_id: str = "+"
) -> List[Dict[str, Any]]:
    """
    Retrieve log history from Redis Streams.

    Args:
        exp_id: Experiment ID
        count: Maximum number of entries to retrieve
        start_id: Start stream ID (default: oldest)
        end_id: End stream ID (default: newest)

    Returns:
        List of log entries with their stream IDs
    """
    r = get_async_redis()
    stream_key = f"logs:{exp_id}"

    try:
        entries = await r.xrange(stream_key, min=start_id, max=end_id, count=count)
        result = []
        for entry_id, fields in entries:
            try:
                payload = json.loads(fields.get("data", "{}"))
                payload["_stream_id"] = entry_id
                payload.setdefault("type", "log")
                result.append(payload)
            except json.JSONDecodeError:
                result.append(
                    {
                        "type": "log",
                        "raw": fields.get("data", ""),
                        "_stream_id": entry_id,
                    }
                )
        return result
    except Exception:
        return []


async def get_metrics_history(
    exp_id: str, count: int = 5000, start_id: str = "-", end_id: str = "+"
) -> List[Dict[str, Any]]:
    """
    Retrieve metrics history from Redis Streams.
    """
    r = get_async_redis()
    stream_key = f"metrics:{exp_id}"

    try:
        entries = await r.xrange(stream_key, min=start_id, max=end_id, count=count)
        result = []
        for entry_id, fields in entries:
            try:
                payload = json.loads(fields.get("data", "{}"))
                payload["_stream_id"] = entry_id
                payload.setdefault("type", "metrics")
                result.append(payload)
            except json.JSONDecodeError:
                pass
        return result
    except Exception:
        return []


async def get_state_history(exp_id: str) -> List[Dict[str, Any]]:
    """
    Retrieve state transition history from Redis Streams.
    """
    r = get_async_redis()
    stream_key = f"state:{exp_id}"

    try:
        entries = await r.xrange(stream_key, min="-", max="+", count=100)
        result = []
        for entry_id, fields in entries:
            try:
                payload = json.loads(fields.get("data", "{}"))
                payload["_stream_id"] = entry_id
                payload.setdefault("type", "state")
                result.append(payload)
            except json.JSONDecodeError:
                pass
        return result
    except Exception:
        return []


async def get_latest_state(exp_id: str) -> Optional[Dict[str, Any]]:
    """
    Get the most recent state for an experiment.
    """
    r = get_async_redis()
    stream_key = f"state:{exp_id}"

    try:
        # XREVRANGE returns newest first
        entries = await r.xrevrange(stream_key, max="+", min="-", count=1)
        if entries:
            entry_id, fields = entries[0]
            payload = json.loads(fields.get("data", "{}"))
            payload["_stream_id"] = entry_id
            payload.setdefault("type", "state")
            return payload
        return None
    except Exception:
        return None


# =============================================================================
# Real-time subscription (using XREAD with blocking)
# =============================================================================


async def subscribe_experiment(
    exp_id: str, include_history: bool = True
) -> AsyncIterator[Dict[str, Any]]:
    """
    Subscribe to all streams for a single experiment and yield decoded frames.

    Uses Redis Streams XREAD for real-time updates with history backfill.

    Yields objects of the form:
        {"type": "log" | "metrics" | "state", ...}
    """
    # Create a fresh Redis connection for this subscription to avoid
    # connection sharing issues across different async contexts
    r = _create_fresh_redis()

    # Track last seen IDs for each stream.
    # "0" starts from beginning; "$" starts from new entries only.
    start_id = "0" if include_history else "$"
    last_ids = {
        f"logs:{exp_id}": start_id,
        f"metrics:{exp_id}": start_id,
        f"state:{exp_id}": start_id,
    }

    try:
        while True:
            try:
                # Block for up to 5 seconds waiting for new messages
                # Use last seen IDs to only get new messages
                result = await r.xread(
                    streams=last_ids, count=100, block=5000  # 5 second timeout
                )

                if not result:
                    # No new messages, continue waiting
                    continue

                for stream_name, messages in result:
                    for msg_id, fields in messages:
                        # Update last seen ID for this stream
                        last_ids[stream_name] = msg_id

                        try:
                            payload = json.loads(fields.get("data", "{}"))
                        except json.JSONDecodeError:
                            payload = {"raw": fields.get("data", "")}

                        # Determine message type from stream name
                        if stream_name.startswith("logs:"):
                            payload.setdefault("type", "log")
                        elif stream_name.startswith("metrics:"):
                            payload.setdefault("type", "metrics")
                        elif stream_name.startswith("state:"):
                            payload.setdefault("type", "state")

                        payload["_stream_id"] = msg_id
                        yield payload

            except asyncio.CancelledError:
                break
            except Exception:
                # Log error but continue trying
                await asyncio.sleep(1)
                continue

    finally:
        await r.aclose()


async def subscribe_experiment_from(
    exp_id: str,
    last_log_id: str = "0",
    last_metrics_id: str = "0",
    last_state_id: str = "0",
) -> AsyncIterator[Dict[str, Any]]:
    """
    Subscribe starting from specific stream IDs (for resuming connections).

    Useful when a client reconnects and wants to continue from where it left off.
    """
    r = _create_fresh_redis()

    last_ids = {
        f"logs:{exp_id}": last_log_id,
        f"metrics:{exp_id}": last_metrics_id,
        f"state:{exp_id}": last_state_id,
    }

    try:
        while True:
            try:
                result = await r.xread(streams=last_ids, count=100, block=5000)

                if not result:
                    continue

                for stream_name, messages in result:
                    for msg_id, fields in messages:
                        last_ids[stream_name] = msg_id

                        try:
                            payload = json.loads(fields.get("data", "{}"))
                        except json.JSONDecodeError:
                            payload = {"raw": fields.get("data", "")}

                        if stream_name.startswith("logs:"):
                            payload.setdefault("type", "log")
                        elif stream_name.startswith("metrics:"):
                            payload.setdefault("type", "metrics")
                        elif stream_name.startswith("state:"):
                            payload.setdefault("type", "state")

                        payload["_stream_id"] = msg_id
                        yield payload

            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(1)
                continue

    finally:
        await r.aclose()


# =============================================================================
# Stream management functions
# =============================================================================


async def delete_experiment_streams(exp_id: str) -> bool:
    """
    Delete all streams for an experiment (cleanup after completion/TTL).
    """
    r = get_async_redis()
    try:
        await r.delete(f"logs:{exp_id}", f"metrics:{exp_id}", f"state:{exp_id}")
        return True
    except Exception:
        return False


async def set_stream_ttl(
    exp_id: str, ttl_seconds: int = LOG_STREAM_TTL_SECONDS
) -> bool:
    """
    Set TTL on experiment streams for automatic cleanup.
    """
    r = get_async_redis()
    try:
        async with r.pipeline(transaction=False) as pipe:
            pipe.expire(f"logs:{exp_id}", ttl_seconds)
            pipe.expire(f"metrics:{exp_id}", ttl_seconds)
            pipe.expire(f"state:{exp_id}", ttl_seconds)
            await pipe.execute()
        return True
    except Exception:
        return False


async def get_stream_info(exp_id: str) -> Dict[str, Any]:
    """
    Get information about experiment streams (for debugging/monitoring).
    """
    r = get_async_redis()
    info = {}

    for stream_type in ["logs", "metrics", "state"]:
        stream_key = f"{stream_type}:{exp_id}"
        try:
            length = await r.xlen(stream_key)
            info[stream_type] = {"length": length, "exists": True}
        except Exception:
            info[stream_type] = {"length": 0, "exists": False}

    return info


# =============================================================================
# Backward compatibility: get_logs function for API endpoints
# =============================================================================


async def get_logs_for_experiment(exp_id: str, limit: int = 10000) -> List[str]:
    """
    Get log lines for an experiment from Redis Streams.

    This replaces the old database.get_logs() function for running experiments.
    Returns just the message text, not the full payload.
    """
    history = await get_log_history(exp_id, count=limit)
    return [entry.get("message", "") for entry in history if entry.get("message")]
