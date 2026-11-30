"""
SQLite database module for persistent experiment storage.

This module provides durable storage for experiments that survives server restarts.
Uses aiosqlite for async operations compatible with FastAPI.

IMPORTANT: Log storage has been moved to Redis Streams for efficiency.
- Logs are now stored ONLY in Redis Streams (see metrics_streamer.py)
- SQLite only stores experiment metadata and metrics
- Log functions remain for backward compatibility but are deprecated
"""

import aiosqlite
import json
import os
import sqlite3
from typing import Dict, List, Any, Optional
from datetime import datetime
import asyncio

# Database file path
DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "data", "experiments.db"
)

# Ensure data directory exists
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

# Connection pool (single connection for SQLite)
_db_connection: Optional[aiosqlite.Connection] = None
_db_lock: Optional[asyncio.Lock] = None

# SQLite lock handling
_WRITE_RETRIES = 12
_WRITE_RETRY_BASE_SEC = 0.2
_READ_RETRIES = 20
_READ_RETRY_BASE_SEC = 0.1


def _get_db_lock() -> asyncio.Lock:
    """Get or create the database lock, ensuring it belongs to the current event loop."""
    global _db_lock
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # Fallback for sync contexts if absolutely necessary,
        # but shouldn't be used with aiosqlite.
        return asyncio.Lock()

    if _db_lock is None:
        _db_lock = asyncio.Lock()
    return _db_lock


async def get_connection() -> aiosqlite.Connection:
    """Get or create database connection."""
    global _db_connection
    if _db_connection is not None:
        # Connection can become stale/closed during rapid restarts.
        try:
            await _db_connection.execute("SELECT 1")
            return _db_connection
        except Exception as e:
            if "closed" in str(e).lower() or "no active connection" in str(e).lower():
                try:
                    await _db_connection.close()
                except Exception:
                    pass
                _db_connection = None
            else:
                raise

    if _db_connection is None:
        _db_connection = await aiosqlite.connect(DB_PATH, timeout=60.0)
        _db_connection.row_factory = aiosqlite.Row
        await _init_schema(_db_connection)
    return _db_connection


async def close_connection():
    """Close database connection."""
    global _db_connection
    if _db_connection:
        await _db_connection.close()
        _db_connection = None


async def _init_schema(conn: aiosqlite.Connection):
    """Initialize database schema and pragma settings."""
    # Enable WAL mode for better concurrency
    await conn.execute("PRAGMA journal_mode=WAL;")
    await conn.execute("PRAGMA synchronous=NORMAL;")
    await conn.execute("PRAGMA busy_timeout=120000;")
    await conn.execute("PRAGMA wal_autocheckpoint=1000;")

    await conn.executescript("""
        -- Experiments table
        CREATE TABLE IF NOT EXISTS experiments (
            id TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'queued',
            config TEXT NOT NULL,  -- JSON serialized
            output_dirs TEXT,  -- JSON array
            tmux_session TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            started_at TIMESTAMP,
            completed_at TIMESTAMP
        );

        -- Failure evidence is separate so experiment lists do not load log snapshots.
        CREATE TABLE IF NOT EXISTS experiment_failure_diagnostics (
            experiment_id TEXT PRIMARY KEY,
            report TEXT NOT NULL,
            FOREIGN KEY (experiment_id) REFERENCES experiments(id) ON DELETE CASCADE
        );

        -- Experiment logs table (separate for performance)
        CREATE TABLE IF NOT EXISTS experiment_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            experiment_id TEXT NOT NULL,
            log_line TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (experiment_id) REFERENCES experiments(id) ON DELETE CASCADE
        );

        -- Indexes for common queries
        CREATE INDEX IF NOT EXISTS idx_experiments_status ON experiments(status);
        CREATE INDEX IF NOT EXISTS idx_experiments_created ON experiments(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_logs_experiment ON experiment_logs(experiment_id);
        CREATE INDEX IF NOT EXISTS idx_logs_created ON experiment_logs(created_at);

        -- Trigger to update updated_at timestamp
        CREATE TRIGGER IF NOT EXISTS update_experiment_timestamp
        AFTER UPDATE ON experiments
        BEGIN
            UPDATE experiments SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
        END;

        -- Experiment metrics table (time-series)
        CREATE TABLE IF NOT EXISTS experiment_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            experiment_id TEXT NOT NULL,
            sim_time REAL NOT NULL,
            edge_profit REAL,
            marginal_profit REAL,
            user_utility REAL,
            active_ues INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (experiment_id) REFERENCES experiments(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_metrics_experiment ON experiment_metrics(experiment_id);
        CREATE INDEX IF NOT EXISTS idx_metrics_time ON experiment_metrics(experiment_id, sim_time);

        -- Compact publication summaries derived from raw queue telemetry. The
        -- raw samples remain CSV artifacts and are linked by SHA-256 below.
        CREATE TABLE IF NOT EXISTS experiment_queue_summaries (
            experiment_id TEXT NOT NULL,
            source_file TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            config_sha256 TEXT,
            evidence_file TEXT NOT NULL,
            manifest_file TEXT NOT NULL,
            schema_version INTEGER NOT NULL,
            scenario TEXT NOT NULL,
            load_pattern TEXT NOT NULL,
            scope_type TEXT NOT NULL,
            scope_id TEXT NOT NULL,
            window_kind TEXT NOT NULL,
            window_start REAL NOT NULL,
            window_end REAL NOT NULL,
            load_multiplier REAL NOT NULL,
            sample_count INTEGER NOT NULL,
            positive_queue_samples INTEGER NOT NULL,
            positive_queue_fraction REAL NOT NULL,
            average_queued_tasks REAL NOT NULL,
            maximum_queued_tasks INTEGER NOT NULL,
            average_queue_mi REAL NOT NULL,
            maximum_queue_mi REAL NOT NULL,
            average_running_tasks REAL NOT NULL,
            maximum_running_tasks INTEGER NOT NULL,
            average_running_mi REAL NOT NULL,
            maximum_running_mi REAL NOT NULL,
            average_service_capacity_mips REAL NOT NULL,
            waiting_time_increase REAL NOT NULL,
            evaluated_for_persistence INTEGER NOT NULL,
            persistent_queue INTEGER,
            minimum_samples INTEGER NOT NULL,
            minimum_positive_fraction REAL NOT NULL,
            minimum_queue_mi REAL NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (experiment_id, source_file, scenario, scope_type, scope_id),
            FOREIGN KEY (experiment_id) REFERENCES experiments(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_queue_summary_experiment
            ON experiment_queue_summaries(experiment_id);
        CREATE INDEX IF NOT EXISTS idx_queue_summary_scope
            ON experiment_queue_summaries(experiment_id, scope_type, scope_id);
    """)

    # Backward-compatible schema migrations for additional experiment columns.
    # We avoid IF NOT EXISTS on ALTER TABLE (not supported in SQLite) by checking pragma.
    async def _ensure_column(table: str, column: str, definition: str) -> None:
        cursor = None
        for attempt in range(_WRITE_RETRIES):
            try:
                cursor = await conn.execute(f"PRAGMA table_info({table});")
                break
            except (sqlite3.OperationalError, aiosqlite.OperationalError) as e:
                if not _is_locked_error(e) or attempt == _WRITE_RETRIES - 1:
                    raise
                await asyncio.sleep(_WRITE_RETRY_BASE_SEC * (attempt + 1))
        assert cursor is not None
        cols = [row[1] for row in await cursor.fetchall()]
        if column not in cols:
            for attempt in range(_WRITE_RETRIES):
                try:
                    await conn.execute(f"ALTER TABLE {table} ADD COLUMN {definition};")
                    break
                except (sqlite3.OperationalError, aiosqlite.OperationalError) as e:
                    if not _is_locked_error(e) or attempt == _WRITE_RETRIES - 1:
                        raise
                    await asyncio.sleep(_WRITE_RETRY_BASE_SEC * (attempt + 1))

    # failure_reason: classification of terminal failures (e.g., OOM, EXIT_NONZERO, TIMEOUT)
    await _ensure_column("experiments", "failure_reason", "failure_reason TEXT")
    # container_id: docker container identifier when using containerized execution
    await _ensure_column("experiments", "container_id", "container_id TEXT")

    # New research metrics columns in experiment_metrics
    await _ensure_column(
        "experiment_metrics", "marginal_profit", "marginal_profit REAL"
    )
    await _ensure_column("experiment_metrics", "user_utility", "user_utility REAL")
    await _ensure_column("experiment_metrics", "active_ues", "active_ues INTEGER")
    await _ensure_column(
        "experiment_metrics", "cumulative_net_profit", "cumulative_net_profit REAL"
    )

    for attempt in range(_WRITE_RETRIES):
        try:
            await conn.commit()
            break
        except (sqlite3.OperationalError, aiosqlite.OperationalError) as e:
            if not _is_locked_error(e) or attempt == _WRITE_RETRIES - 1:
                raise
            await asyncio.sleep(_WRITE_RETRY_BASE_SEC * (attempt + 1))


def _is_locked_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "database is locked" in msg
        or "database table is locked" in msg
        or "busy" in msg
    )


async def _execute_with_retry(
    conn: aiosqlite.Connection, sql: str, params: tuple = ()
) -> aiosqlite.Cursor:
    last_exc: Optional[Exception] = None
    for attempt in range(_WRITE_RETRIES):
        try:
            return await conn.execute(sql, params)
        except (sqlite3.OperationalError, aiosqlite.OperationalError) as e:
            if not _is_locked_error(e) or attempt == _WRITE_RETRIES - 1:
                raise
            last_exc = e
            await asyncio.sleep(_WRITE_RETRY_BASE_SEC * (attempt + 1))
    assert last_exc is not None
    raise last_exc


async def _executemany_with_retry(
    conn: aiosqlite.Connection, sql: str, params_seq
) -> aiosqlite.Cursor:
    last_exc: Optional[Exception] = None
    for attempt in range(_WRITE_RETRIES):
        try:
            return await conn.executemany(sql, params_seq)
        except (sqlite3.OperationalError, aiosqlite.OperationalError) as e:
            if not _is_locked_error(e) or attempt == _WRITE_RETRIES - 1:
                raise
            last_exc = e
            await asyncio.sleep(_WRITE_RETRY_BASE_SEC * (attempt + 1))
    assert last_exc is not None
    raise last_exc


async def _commit_with_retry(conn: aiosqlite.Connection) -> None:
    last_exc: Optional[Exception] = None
    for attempt in range(_WRITE_RETRIES):
        try:
            await conn.commit()
            return
        except (sqlite3.OperationalError, aiosqlite.OperationalError) as e:
            if not _is_locked_error(e) or attempt == _WRITE_RETRIES - 1:
                raise
            last_exc = e
            await asyncio.sleep(_WRITE_RETRY_BASE_SEC * (attempt + 1))
    assert last_exc is not None
    raise last_exc


async def _execute_read_with_retry(
    conn: aiosqlite.Connection, sql: str, params: tuple = ()
) -> aiosqlite.Cursor:
    last_exc: Optional[Exception] = None
    for attempt in range(_READ_RETRIES):
        try:
            return await conn.execute(sql, params)
        except (sqlite3.OperationalError, aiosqlite.OperationalError) as e:
            if not _is_locked_error(e) or attempt == _READ_RETRIES - 1:
                raise
            last_exc = e
            await asyncio.sleep(_READ_RETRY_BASE_SEC * (attempt + 1))
    assert last_exc is not None
    raise last_exc


# Experiment CRUD Operations
async def create_experiment(exp_id: str, config: dict) -> dict:
    """Create a new experiment record."""
    async with _get_db_lock():
        conn = await get_connection()
        await _execute_with_retry(
            conn,
            """
            INSERT INTO experiments (id, status, config, created_at)
            VALUES (?, 'queued', ?, CURRENT_TIMESTAMP)
            """,
            (exp_id, json.dumps(config)),
        )
        await _commit_with_retry(conn)

    return {
        "id": exp_id,
        "status": "queued",
        "config": config,
        "logs": [],
        "output_dirs": [],
        "created_at": datetime.now().isoformat(),
    }


async def get_experiment(exp_id: str) -> Optional[dict]:
    """Get experiment by ID."""
    conn = await get_connection()
    cursor = await _execute_read_with_retry(
        conn, "SELECT * FROM experiments WHERE id = ?", (exp_id,)
    )
    row = await cursor.fetchone()

    if not row:
        return None

    return _row_to_dict(row)


async def get_all_experiments(limit: int = 100, offset: int = 0) -> List[dict]:
    """Get all experiments, ordered by creation date (newest first)."""
    conn = await get_connection()
    cursor = await _execute_read_with_retry(
        conn,
        """
        SELECT * FROM experiments
        ORDER BY created_at DESC
        LIMIT ? OFFSET ?
        """,
        (limit, offset),
    )
    rows = await cursor.fetchall()
    return [_row_to_dict(row) for row in rows]


async def get_experiments_by_status(status: str) -> List[dict]:
    """Get experiments by status."""
    conn = await get_connection()
    cursor = await _execute_read_with_retry(
        conn,
        "SELECT * FROM experiments WHERE status = ? ORDER BY created_at DESC",
        (status,),
    )
    rows = await cursor.fetchall()
    return [_row_to_dict(row) for row in rows]


async def update_experiment_status(
    exp_id: str, status: str, failure_reason: Optional[str] = None
) -> bool:
    """Update experiment status."""
    async with _get_db_lock():
        conn = await get_connection()

        # Set appropriate timestamp based on status
        if status == "running":
            await _execute_with_retry(
                conn,
                "UPDATE experiments SET status = ?, started_at = CURRENT_TIMESTAMP WHERE id = ?",
                (status, exp_id),
            )
        elif status in ("completed", "failed", "cancelled"):
            await _execute_with_retry(
                conn,
                "UPDATE experiments SET status = ?, completed_at = CURRENT_TIMESTAMP WHERE id = ?",
                (status, exp_id),
            )
        else:
            await _execute_with_retry(
                conn, "UPDATE experiments SET status = ? WHERE id = ?", (status, exp_id)
            )

        await _commit_with_retry(conn)
    if status == "failed":
        from services.diagnostics import capture_failure_safely

        await capture_failure_safely(exp_id, reason=failure_reason or "")
    return True


async def get_failure_diagnostics(exp_id: str) -> Optional[Dict[str, Any]]:
    conn = await get_connection()
    cursor = await _execute_read_with_retry(
        conn,
        "SELECT report FROM experiment_failure_diagnostics WHERE experiment_id = ?",
        (exp_id,),
    )
    row = await cursor.fetchone()
    return json.loads(row["report"]) if row else None


async def save_failure_diagnostics(exp_id: str, report: Dict[str, Any]) -> bool:
    """Atomically persist redacted evidence only while the run remains failed."""
    async with _get_db_lock():
        conn = await get_connection()
        # Serialize the read/merge/write across backend and worker processes, too.
        await _execute_with_retry(conn, "BEGIN IMMEDIATE")
        try:
            previous_cursor = await _execute_read_with_retry(
                conn,
                "SELECT report FROM experiment_failure_diagnostics WHERE experiment_id = ?",
                (exp_id,),
            )
            previous_row = await previous_cursor.fetchone()
            if previous_row:
                previous = json.loads(previous_row["report"])
                # A concurrent backfill with incomplete logs must not erase a known cause.
                if (
                    previous["failure"]["certainty"] == "confirmed"
                    and report["failure"]["certainty"] != "confirmed"
                ):
                    report["failure"] = previous["failure"]
                    report["capture"]["reason"] = previous["capture"].get("reason", "")
                report["first_captured_at"] = previous.get(
                    "first_captured_at", previous["collected_at"]
                )
            cursor = await _execute_with_retry(
                conn,
                "INSERT INTO experiment_failure_diagnostics (experiment_id, report) "
                "SELECT id, ? FROM experiments WHERE id = ? AND status = 'failed' "
                "ON CONFLICT(experiment_id) DO UPDATE SET report = excluded.report",
                (json.dumps(report, default=str), exp_id),
            )
            await _execute_with_retry(
                conn,
                "UPDATE experiments SET failure_reason = ? WHERE id = ? AND status = 'failed'",
                (report["failure"]["code"], exp_id),
            )
            await _commit_with_retry(conn)
            return cursor.rowcount > 0
        except BaseException:
            await conn.rollback()
            raise


async def bulk_update_experiment_status(status: str, from_statuses: List[str]) -> int:
    """
    Update multiple experiments' status in a single transaction.

    Returns:
        Number of experiments updated
    """
    if not from_statuses:
        return 0

    async with _get_db_lock():
        conn = await get_connection()
        placeholders = ",".join("?" for _ in from_statuses)

        failed_ids: List[str] = []
        if status == "failed":
            affected = await _execute_read_with_retry(
                conn,
                f"SELECT id FROM experiments WHERE status IN ({placeholders})",
                tuple(from_statuses),
            )
            failed_ids = [str(row["id"]) for row in await affected.fetchall()]
        # Set appropriate timestamp based on status
        if status == "running":
            cursor = await _execute_with_retry(
                conn,
                f"UPDATE experiments SET status = ?, started_at = CURRENT_TIMESTAMP WHERE status IN ({placeholders})",
                (status, *from_statuses),
            )
        elif status in ("completed", "failed", "cancelled"):
            cursor = await _execute_with_retry(
                conn,
                f"UPDATE experiments SET status = ?, completed_at = CURRENT_TIMESTAMP WHERE status IN ({placeholders})",
                (status, *from_statuses),
            )
        else:
            cursor = await _execute_with_retry(
                conn,
                f"UPDATE experiments SET status = ? WHERE status IN ({placeholders})",
                (status, *from_statuses),
            )

        await _commit_with_retry(conn)
        count = cursor.rowcount
    if failed_ids:
        from services.diagnostics import capture_failure_safely

        for exp_id in failed_ids:
            await capture_failure_safely(exp_id)
    return count


async def update_experiment_output_dirs(exp_id: str, output_dirs: List[str]) -> bool:
    """Update experiment output directories."""
    async with _get_db_lock():
        conn = await get_connection()
        await _execute_with_retry(
            conn,
            "UPDATE experiments SET output_dirs = ? WHERE id = ?",
            (json.dumps(output_dirs), exp_id),
        )
        await _commit_with_retry(conn)
        return True


async def update_experiment_container_id(exp_id: str, container_id: str) -> bool:
    """Update experiment Docker container id (for containerized execution)."""
    async with _get_db_lock():
        conn = await get_connection()
        await _execute_with_retry(
            conn,
            "UPDATE experiments SET container_id = ? WHERE id = ?",
            (container_id, exp_id),
        )
        await _commit_with_retry(conn)
        return True


async def update_experiment_tmux_session(exp_id: str, tmux_session: str) -> bool:
    """Update experiment tmux session name."""
    async with _get_db_lock():
        conn = await get_connection()
        await _execute_with_retry(
            conn,
            "UPDATE experiments SET tmux_session = ? WHERE id = ?",
            (tmux_session, exp_id),
        )
        await _commit_with_retry(conn)
        return True


async def delete_experiment(exp_id: str) -> bool:
    """Delete an experiment and its logs."""
    async with _get_db_lock():
        conn = await get_connection()
        await _execute_with_retry(
            conn,
            "DELETE FROM experiment_failure_diagnostics WHERE experiment_id = ?",
            (exp_id,),
        )
        await _execute_with_retry(
            conn, "DELETE FROM experiment_logs WHERE experiment_id = ?", (exp_id,)
        )
        await _execute_with_retry(
            conn, "DELETE FROM experiments WHERE id = ?", (exp_id,)
        )
        await _commit_with_retry(conn)
        return True


# =============================================================================
# Log Operations (DEPRECATED - logs now stored in Redis Streams)
# =============================================================================
# These functions remain for backward compatibility but are no longer used.
# Logs are now stored in Redis Streams for better performance.
# See metrics_streamer.py for the new log storage implementation.


async def append_log(exp_id: str, log_line: str) -> bool:
    """
    DEPRECATED: Logs are now stored in Redis Streams, not SQLite.
    This function is kept for backward compatibility.
    Use metrics_streamer.publish_log() instead.
    """
    # No-op: logs are now in Redis Streams
    return True


async def append_logs_batch(exp_id: str, log_lines: List[str]) -> bool:
    """
    DEPRECATED: Logs are now stored in Redis Streams, not SQLite.
    Use metrics_streamer.publish_logs_batch() instead.
    """
    # No-op: logs are now in Redis Streams
    return True


async def get_logs(exp_id: str, limit: int = 1000, offset: int = 0) -> List[str]:
    """
    DEPRECATED: Logs are now stored in Redis Streams.
    Use metrics_streamer.get_logs_for_experiment() instead.

    This function now returns empty list - logs are in Redis.
    """
    # Return empty - logs are now in Redis Streams
    # Callers should use metrics_streamer.get_logs_for_experiment() instead
    return []


async def get_log_count(exp_id: str) -> int:
    """
    DEPRECATED: Logs are now stored in Redis Streams.
    """
    return 0


async def clear_logs(exp_id: str) -> bool:
    """
    DEPRECATED: Logs are now stored in Redis Streams.
    Use metrics_streamer.delete_experiment_streams() instead.
    """
    return True


# =============================================================================
# Metrics Operations (time-series of objective functions)
# =============================================================================


async def append_metric(
    exp_id: str,
    sim_time: float,
    edge_profit: Optional[float] = None,
    marginal_profit: Optional[float] = None,
    cumulative_net_profit: Optional[float] = None,
    user_utility: Optional[float] = None,
    active_ues: Optional[int] = None,
) -> bool:
    """Append a single metrics point for an experiment."""
    async with _get_db_lock():
        conn = await get_connection()
        await _execute_with_retry(
            conn,
            """
            INSERT INTO experiment_metrics (experiment_id, sim_time, edge_profit, marginal_profit, cumulative_net_profit, user_utility, active_ues)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                exp_id,
                sim_time,
                edge_profit,
                marginal_profit,
                cumulative_net_profit,
                user_utility,
                active_ues,
            ),
        )
        await _commit_with_retry(conn)
        return True


async def append_metrics_batch(
    exp_id: str,
    points: List[Dict[str, Any]],
) -> bool:
    """Append multiple metric points efficiently."""
    if not points:
        return True

    async with _get_db_lock():
        conn = await get_connection()
        await _executemany_with_retry(
            conn,
            """
            INSERT INTO experiment_metrics (experiment_id, sim_time, edge_profit, marginal_profit, cumulative_net_profit, user_utility, active_ues)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    exp_id,
                    float(p.get("sim_time")),
                    p.get("edge_profit", p.get("profit")),
                    p.get("marginal_profit"),
                    p.get("cumulative_net_profit"),
                    p.get("user_utility", p.get("avg_user_utility")),
                    p.get("active_ues"),
                )
                for p in points
            ],
        )
        await _commit_with_retry(conn)
        return True


async def get_metrics_timeseries(exp_id: str) -> List[Dict[str, Any]]:
    """Get full metrics timeseries ordered by sim_time for an experiment."""
    conn = await get_connection()
    cursor = await _execute_read_with_retry(
        conn,
        """
        SELECT sim_time, edge_profit, marginal_profit, cumulative_net_profit, user_utility, active_ues
        FROM experiment_metrics
        WHERE experiment_id = ?
        ORDER BY sim_time ASC
        """,
        (exp_id,),
    )
    rows = await cursor.fetchall()
    return [
        {
            "sim_time": row["sim_time"],
            "edge_profit": row["edge_profit"],
            "marginal_profit": row["marginal_profit"],
            "cumulative_net_profit": row["cumulative_net_profit"],
            "user_utility": row["user_utility"],
            "active_ues": row["active_ues"],
        }
        for row in rows
    ]


# =============================================================================
# Queue telemetry summaries (raw samples remain filesystem artifacts)
# =============================================================================

_QUEUE_SUMMARY_COLUMNS = (
    "source_file",
    "source_sha256",
    "config_sha256",
    "evidence_file",
    "manifest_file",
    "schema_version",
    "scenario",
    "load_pattern",
    "scope_type",
    "scope_id",
    "window_kind",
    "window_start",
    "window_end",
    "load_multiplier",
    "sample_count",
    "positive_queue_samples",
    "positive_queue_fraction",
    "average_queued_tasks",
    "maximum_queued_tasks",
    "average_queue_mi",
    "maximum_queue_mi",
    "average_running_tasks",
    "maximum_running_tasks",
    "average_running_mi",
    "maximum_running_mi",
    "average_service_capacity_mips",
    "waiting_time_increase",
    "evaluated_for_persistence",
    "persistent_queue",
    "minimum_samples",
    "minimum_positive_fraction",
    "minimum_queue_mi",
)


async def replace_queue_summaries(exp_id: str, summaries: List[Dict[str, Any]]) -> bool:
    """Atomically replace derived queue summaries for one experiment."""
    values = []
    for summary in summaries:
        missing = [column for column in _QUEUE_SUMMARY_COLUMNS if column not in summary]
        if missing:
            raise ValueError(f"queue summary missing fields: {', '.join(missing)}")
        normalized = dict(summary)
        normalized["evaluated_for_persistence"] = int(
            bool(summary["evaluated_for_persistence"])
        )
        persistent = summary["persistent_queue"]
        normalized["persistent_queue"] = (
            None if persistent is None else int(bool(persistent))
        )
        values.append(
            (exp_id, *(normalized[column] for column in _QUEUE_SUMMARY_COLUMNS))
        )

    columns = ", ".join(("experiment_id", *_QUEUE_SUMMARY_COLUMNS))
    placeholders = ", ".join("?" for _ in range(len(_QUEUE_SUMMARY_COLUMNS) + 1))
    async with _get_db_lock():
        conn = await get_connection()
        try:
            await _execute_with_retry(
                conn,
                "DELETE FROM experiment_queue_summaries WHERE experiment_id = ?",
                (exp_id,),
            )
            if values:
                await _executemany_with_retry(
                    conn,
                    f"INSERT INTO experiment_queue_summaries ({columns}) VALUES ({placeholders})",
                    values,
                )
            await _commit_with_retry(conn)
        except Exception:
            await conn.rollback()
            raise
    return True


async def get_queue_summaries(exp_id: str) -> List[Dict[str, Any]]:
    """Get compact queue evidence summaries ordered by scenario and scope."""
    conn = await get_connection()
    cursor = await _execute_read_with_retry(
        conn,
        """
        SELECT *
        FROM experiment_queue_summaries
        WHERE experiment_id = ?
        ORDER BY source_file, scenario, scope_type, scope_id
        """,
        (exp_id,),
    )
    result: List[Dict[str, Any]] = []
    for row in await cursor.fetchall():
        item = dict(row)
        item["evaluated_for_persistence"] = bool(item["evaluated_for_persistence"])
        if item["persistent_queue"] is not None:
            item["persistent_queue"] = bool(item["persistent_queue"])
        result.append(item)
    return result


async def get_experiment_highlights(exp_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """Batch-query lightweight metric highlights for a list of experiments.

    Returns a dict keyed by experiment_id with aggregated values from the
    experiment_metrics table.  Runs a single SQL query regardless of the
    number of IDs.
    """
    if not exp_ids:
        return {}

    conn = await get_connection()
    placeholders = ",".join("?" for _ in exp_ids)
    cursor = await _execute_read_with_retry(
        conn,
        f"""
        SELECT experiment_id,
               MAX(edge_profit) AS max_profit,
               MAX(marginal_profit) AS max_marginal_profit,
               AVG(user_utility) AS avg_utility,
               MAX(active_ues) AS max_active_ues,
               COUNT(*) AS data_points,
               (SELECT m2.cumulative_net_profit FROM experiment_metrics m2
                WHERE m2.experiment_id = experiment_metrics.experiment_id
                ORDER BY m2.sim_time DESC LIMIT 1) AS final_net_profit
        FROM experiment_metrics
        WHERE experiment_id IN ({placeholders})
        GROUP BY experiment_id
        """,
        exp_ids,
    )
    rows = await cursor.fetchall()
    return {
        row["experiment_id"]: {
            "maxProfit": row["max_profit"],
            "maxMarginalProfit": row["max_marginal_profit"],
            "avgUtility": row["avg_utility"],
            "maxActiveUes": row["max_active_ues"],
            "dataPoints": row["data_points"],
            "finalNetProfit": row["final_net_profit"],
        }
        for row in rows
    }


async def get_experiments_by_statuses(
    statuses: List[str], limit: int = 50
) -> List[dict]:
    """Get experiments matching any of the given statuses."""
    if not statuses:
        return []
    conn = await get_connection()
    placeholders = ",".join("?" for _ in statuses)
    cursor = await _execute_read_with_retry(
        conn,
        f"""
        SELECT * FROM experiments
        WHERE status IN ({placeholders})
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (*statuses, limit),
    )
    rows = await cursor.fetchall()
    return [_row_to_dict(row) for row in rows]


# =============================================================================
# Query Helpers
# =============================================================================


async def get_running_experiment_ids() -> List[str]:
    """Get IDs of all running experiments."""
    conn = await get_connection()
    cursor = await _execute_read_with_retry(
        conn, "SELECT id FROM experiments WHERE status = 'running'"
    )
    rows = await cursor.fetchall()
    return [row[0] for row in rows]


async def get_experiment_count() -> int:
    """Get total experiment count."""
    conn = await get_connection()
    cursor = await _execute_read_with_retry(conn, "SELECT COUNT(*) FROM experiments")
    row = await cursor.fetchone()
    return row[0] if row else 0


async def get_experiments_summary() -> dict:
    """Get summary statistics of experiments."""
    conn = await get_connection()
    cursor = await _execute_read_with_retry(
        conn,
        """
        SELECT
            status,
            COUNT(*) as count
        FROM experiments
        GROUP BY status
    """,
    )
    rows = await cursor.fetchall()

    summary = {
        "total": 0,
        "queued": 0,
        "running": 0,
        "completed": 0,
        "failed": 0,
        "cancelled": 0,
    }

    for row in rows:
        summary[row[0]] = row[1]
        summary["total"] += row[1]

    return summary


async def cleanup_stale_running_experiments() -> int:
    """
    Mark any experiments still marked as 'running' as 'failed' on startup.
    This handles cases where the server crashed without proper cleanup.
    Returns number of experiments cleaned up.
    """
    async with _get_db_lock():
        conn = await get_connection()
        cursor = await _execute_read_with_retry(
            conn,
            "SELECT id, config, container_id FROM experiments WHERE status = 'running'",
        )
        rows = await cursor.fetchall()
        if not rows:
            return 0

        stale_ids: List[str] = []
        for row in rows:
            try:
                cid = str(row["container_id"] or "")
                # Detached remote SLURM runs continue outside local RQ workers.
                if cid.startswith("slurm:"):
                    continue
            except Exception:
                pass
            stale_ids.append(str(row["id"]))

        if not stale_ids:
            return 0

        placeholders = ",".join("?" for _ in stale_ids)
        update_cursor = await _execute_with_retry(
            conn,
            f"""
            UPDATE experiments
            SET status = 'failed', completed_at = CURRENT_TIMESTAMP
            WHERE id IN ({placeholders})
            """,
            tuple(stale_ids),
        )
        await _commit_with_retry(conn)
        count = update_cursor.rowcount
    from services.diagnostics import capture_failure_safely

    for exp_id in stale_ids:
        await capture_failure_safely(exp_id, "BACKEND_RESTART")
    return count


def _row_to_dict(row: aiosqlite.Row) -> dict:
    """Convert database row to experiment dict."""
    config = json.loads(row["config"]) if row["config"] else {}
    output_dirs = json.loads(row["output_dirs"]) if row["output_dirs"] else []

    return {
        "id": row["id"],
        "status": row["status"],
        "config": config,
        "output_dirs": output_dirs,
        "container_id": row["container_id"] if "container_id" in row.keys() else None,
        "failure_reason": (
            row["failure_reason"] if "failure_reason" in row.keys() else None
        ),
        "tmux_session": row["tmux_session"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        # logs are fetched separately for performance
        "logs": [],
    }


class ExperimentCache:
    """
    In-memory cache for active experiments.
    Provides fast access to running experiments while maintaining
    durability through the database.

    NOTE: Log caching has been removed. Logs are now stored in Redis Streams.
    Use metrics_streamer.get_logs_for_experiment() to retrieve logs.
    """

    def __init__(self):
        self._cache: Dict[str, dict] = {}
        self._lock: Optional[asyncio.Lock] = None

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def load_running_experiments(self):
        """Load running experiments from database into cache on startup."""
        experiments = await get_experiments_by_status("running")
        async with self._get_lock():
            for exp in experiments:
                self._cache[exp["id"]] = exp

    async def add(self, exp_id: str, experiment: dict):
        """Add experiment to cache."""
        async with self._get_lock():
            self._cache[exp_id] = experiment

    async def get(self, exp_id: str) -> Optional[dict]:
        """Get experiment from cache or database."""
        async with self._get_lock():
            if exp_id in self._cache:
                exp = self._cache[exp_id].copy()
                exp["logs"] = []  # Logs are in Redis Streams
                return exp

        # Fall back to database
        exp = await get_experiment(exp_id)
        if exp:
            exp["logs"] = []  # Logs are in Redis Streams
        return exp

    async def update_status(self, exp_id: str, status: str):
        """Update experiment status in cache and database."""
        await update_experiment_status(exp_id, status)
        async with self._get_lock():
            if exp_id in self._cache:
                self._cache[exp_id]["status"] = status

    async def update_output_dirs(self, exp_id: str, output_dirs: List[str]):
        """Update output directories in cache and database."""
        await update_experiment_output_dirs(exp_id, output_dirs)
        async with self._get_lock():
            if exp_id in self._cache:
                self._cache[exp_id]["output_dirs"] = output_dirs

    async def update_tmux_session(self, exp_id: str, tmux_session: str):
        """Update tmux session in cache and database."""
        await update_experiment_tmux_session(exp_id, tmux_session)
        async with self._get_lock():
            if exp_id in self._cache:
                self._cache[exp_id]["tmux_session"] = tmux_session

    async def append_log(self, exp_id: str, log_line: str):
        """
        DEPRECATED: Logs are now stored in Redis Streams.
        Use metrics_streamer.publish_log() instead.
        """
        # No-op: logs are now in Redis Streams
        pass

    async def get_logs(self, exp_id: str) -> List[str]:
        """
        DEPRECATED: Logs are now stored in Redis Streams.
        Use metrics_streamer.get_logs_for_experiment() instead.
        """
        # Return empty - logs are in Redis Streams
        return []

    async def remove(self, exp_id: str):
        """Remove experiment from active cache (keeps in database)."""
        async with self._get_lock():
            self._cache.pop(exp_id, None)

    def get_running_ids(self) -> List[str]:
        """Get IDs of running experiments from cache."""
        return [
            exp_id
            for exp_id, exp in self._cache.items()
            if exp.get("status") == "running"
        ]


# Global cache instance
experiment_cache = ExperimentCache()
