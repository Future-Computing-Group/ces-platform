"""
Unit tests for the SQLite database module.

Tests cover:
- Experiment CRUD operations
- Log operations
- Cache functionality
- Stale experiment cleanup
"""

import pytest
import asyncio
import os
import tempfile
from unittest.mock import patch, AsyncMock

# Patch the DB_PATH before importing the module
TEST_DB_PATH = os.path.join(tempfile.gettempdir(), "test_experiments.db")


@pytest.fixture(autouse=True)
def clean_db():
    """Clean up test database before and after each test."""
    if os.path.exists(TEST_DB_PATH):
        os.remove(TEST_DB_PATH)
    yield
    if os.path.exists(TEST_DB_PATH):
        os.remove(TEST_DB_PATH)


@pytest.fixture
def patch_db_path():
    """Patch the database path to use a test database and reset connection."""
    import services.database as db_module
    # Reset the module-level connection variable to force new connection
    db_module._db_connection = None
    with patch('services.database.DB_PATH', TEST_DB_PATH):
        yield
        # Reset connection after test to avoid leaking between tests
        db_module._db_connection = None


@pytest.mark.asyncio
async def test_create_experiment(patch_db_path):
    """Test creating a new experiment."""
    from services.database import create_experiment, get_connection, close_connection

    try:
        exp_id = "test-exp-123"
        config = {"topology": "C", "server_count": 20}

        result = await create_experiment(exp_id, config)

        assert result["id"] == exp_id
        assert result["status"] == "queued"
        assert result["config"] == config
        assert result["logs"] == []
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_get_experiment(patch_db_path):
    """Test retrieving an experiment."""
    from services.database import create_experiment, get_experiment, close_connection

    try:
        exp_id = "test-exp-456"
        config = {"topology": "H", "server_count": 100}

        await create_experiment(exp_id, config)
        result = await get_experiment(exp_id)

        assert result is not None
        assert result["id"] == exp_id
        assert result["config"]["topology"] == "H"
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_get_nonexistent_experiment(patch_db_path):
    """Test retrieving a non-existent experiment returns None."""
    from services.database import get_experiment, get_connection, close_connection

    try:
        # Initialize DB
        await get_connection()
        result = await get_experiment("nonexistent-id")
        assert result is None
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_update_experiment_status(patch_db_path):
    """Test updating experiment status."""
    from services.database import (
        create_experiment, get_experiment,
        update_experiment_status, close_connection
    )

    try:
        exp_id = "test-exp-789"
        await create_experiment(exp_id, {})

        # Update to running
        await update_experiment_status(exp_id, "running")
        result = await get_experiment(exp_id)
        assert result["status"] == "running"
        assert result["started_at"] is not None

        # Update to completed
        await update_experiment_status(exp_id, "completed")
        result = await get_experiment(exp_id)
        assert result["status"] == "completed"
        assert result["completed_at"] is not None
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_update_output_dirs(patch_db_path):
    """Test updating experiment output directories."""
    from services.database import (
        create_experiment, get_experiment,
        update_experiment_output_dirs, close_connection
    )

    try:
        exp_id = "test-exp-output"
        await create_experiment(exp_id, {})

        output_dirs = ["/path/to/train", "/path/to/eval", "/path/to/models"]
        await update_experiment_output_dirs(exp_id, output_dirs)

        result = await get_experiment(exp_id)
        assert result["output_dirs"] == output_dirs
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_replace_and_get_queue_summaries(patch_db_path):
    """Queue summaries are compact, typed, and replaceable per experiment."""
    from services.database import (
        close_connection,
        create_experiment,
        get_queue_summaries,
        replace_queue_summaries,
    )

    try:
        exp_id = "test-queue-summary"
        await create_experiment(exp_id, {"load_pattern": "burst"})
        summary = {
            "source_file": "/results/queue_telemetry_case.csv",
            "source_sha256": "a" * 64,
            "config_sha256": "b" * 64,
            "evidence_file": "/results/queue_evidence_case.json",
            "manifest_file": "/results/queue_evidence_manifest_case.json",
            "schema_version": 1,
            "scenario": "case",
            "load_pattern": "burst",
            "scope_type": "system",
            "scope_id": "all",
            "window_kind": "peak_load",
            "window_start": 300.0,
            "window_end": 600.0,
            "load_multiplier": 3.0,
            "sample_count": 3,
            "positive_queue_samples": 3,
            "positive_queue_fraction": 1.0,
            "average_queued_tasks": 4.0,
            "maximum_queued_tasks": 7,
            "average_queue_mi": 400.5,
            "maximum_queue_mi": 700.5,
            "average_running_tasks": 2.0,
            "maximum_running_tasks": 3,
            "average_running_mi": 200.5,
            "maximum_running_mi": 300.5,
            "average_service_capacity_mips": 20_000.0,
            "waiting_time_increase": 30.0,
            "evaluated_for_persistence": True,
            "persistent_queue": True,
            "minimum_samples": 2,
            "minimum_positive_fraction": 0.8,
            "minimum_queue_mi": 1.0,
        }

        await replace_queue_summaries(exp_id, [summary])
        rows = await get_queue_summaries(exp_id)

        assert len(rows) == 1
        assert rows[0]["average_queue_mi"] == pytest.approx(400.5)
        assert rows[0]["persistent_queue"] is True
        assert rows[0]["evaluated_for_persistence"] is True
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_append_and_get_logs_deprecated(patch_db_path):
    """Test that log functions are deprecated and return empty/no-op.

    NOTE: Logs are now stored in Redis Streams, not SQLite.
    These functions are kept for backward compatibility but do nothing.
    """
    from services.database import (
        create_experiment, append_log, get_logs, close_connection
    )

    try:
        exp_id = "test-exp-logs"
        await create_experiment(exp_id, {})

        # append_log is now a no-op (returns True)
        result = await append_log(exp_id, "Starting simulation...")
        assert result == True  # No-op succeeds

        # get_logs returns empty list (logs are in Redis)
        logs = await get_logs(exp_id)
        assert len(logs) == 0  # No logs in SQLite anymore
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_batch_append_logs_deprecated(patch_db_path):
    """Test that batch log functions are deprecated and return empty/no-op.

    NOTE: Logs are now stored in Redis Streams, not SQLite.
    These functions are kept for backward compatibility but do nothing.
    """
    from services.database import (
        create_experiment, append_logs_batch, get_logs, close_connection
    )

    try:
        exp_id = "test-exp-batch-logs"
        await create_experiment(exp_id, {})

        log_lines = [f"Log line {i}" for i in range(100)]
        # append_logs_batch is now a no-op (returns True)
        result = await append_logs_batch(exp_id, log_lines)
        assert result == True

        # get_logs returns empty list (logs are in Redis)
        logs = await get_logs(exp_id)
        assert len(logs) == 0  # No logs in SQLite anymore
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_get_all_experiments(patch_db_path):
    """Test retrieving all experiments."""
    from services.database import (
        create_experiment, get_all_experiments, close_connection
    )

    try:
        # Create multiple experiments
        for i in range(5):
            await create_experiment(f"exp-{i}", {"index": i})

        experiments = await get_all_experiments()
        assert len(experiments) == 5
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_get_experiments_by_status(patch_db_path):
    """Test retrieving experiments filtered by status."""
    from services.database import (
        create_experiment, update_experiment_status,
        get_experiments_by_status, close_connection
    )

    try:
        # Create experiments with different statuses
        await create_experiment("exp-queued-1", {})
        await create_experiment("exp-queued-2", {})
        await create_experiment("exp-running", {})
        await update_experiment_status("exp-running", "running")
        await create_experiment("exp-completed", {})
        await update_experiment_status("exp-completed", "completed")

        queued = await get_experiments_by_status("queued")
        running = await get_experiments_by_status("running")
        completed = await get_experiments_by_status("completed")

        assert len(queued) == 2
        assert len(running) == 1
        assert len(completed) == 1
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_delete_experiment(patch_db_path):
    """Test deleting an experiment."""
    from services.database import (
        create_experiment, delete_experiment, get_experiment, close_connection
    )

    try:
        exp_id = "exp-to-delete"
        await create_experiment(exp_id, {})

        # Verify it exists
        assert await get_experiment(exp_id) is not None

        # Delete it
        await delete_experiment(exp_id)

        # Verify it's gone
        assert await get_experiment(exp_id) is None
        # NOTE: Logs are stored in Redis Streams with TTL and auto-expire
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_cleanup_stale_experiments(patch_db_path):
    """Test cleanup of stale running experiments on startup."""
    from services.database import (
        create_experiment, update_experiment_status,
        cleanup_stale_running_experiments, get_experiment, close_connection
    )

    try:
        # Create experiments that are "running"
        await create_experiment("stale-1", {})
        await update_experiment_status("stale-1", "running")
        await create_experiment("stale-2", {})
        await update_experiment_status("stale-2", "running")
        await create_experiment("completed-1", {})
        await update_experiment_status("completed-1", "completed")

        # Cleanup
        cleaned = await cleanup_stale_running_experiments()

        assert cleaned == 2

        # Verify they're now failed
        stale1 = await get_experiment("stale-1")
        stale2 = await get_experiment("stale-2")
        completed = await get_experiment("completed-1")

        assert stale1["status"] == "failed"
        assert stale2["status"] == "failed"
        assert completed["status"] == "completed"
    finally:
        await close_connection()


@pytest.mark.asyncio
async def test_experiments_summary(patch_db_path):
    """Test getting experiment summary statistics."""
    from services.database import (
        create_experiment, update_experiment_status,
        get_experiments_summary, close_connection
    )

    try:
        # Create experiments with various statuses
        await create_experiment("q1", {})
        await create_experiment("q2", {})
        await create_experiment("r1", {})
        await update_experiment_status("r1", "running")
        await create_experiment("c1", {})
        await update_experiment_status("c1", "completed")
        await create_experiment("f1", {})
        await update_experiment_status("f1", "failed")

        summary = await get_experiments_summary()

        assert summary["total"] == 5
        assert summary["queued"] == 2
        assert summary["running"] == 1
        assert summary["completed"] == 1
        assert summary["failed"] == 1
    finally:
        await close_connection()


class TestExperimentCache:
    """Tests for the ExperimentCache class."""

    @pytest.mark.asyncio
    async def test_cache_add_and_get(self, patch_db_path):
        """Test adding and retrieving from cache."""
        from services.database import ExperimentCache, close_connection

        try:
            cache = ExperimentCache()

            experiment = {
                "id": "cache-test",
                "status": "running",
                "config": {},
                "output_dirs": [],
                "logs": []
            }

            await cache.add("cache-test", experiment)
            result = await cache.get("cache-test")

            assert result is not None
            assert result["id"] == "cache-test"
            assert result["status"] == "running"
        finally:
            await close_connection()

    @pytest.mark.asyncio
    async def test_cache_update_status(self, patch_db_path):
        """Test updating status through cache."""
        from services.database import (
            ExperimentCache, create_experiment, get_experiment, close_connection
        )

        try:
            cache = ExperimentCache()

            # Create in DB first
            await create_experiment("status-test", {})

            # Add to cache
            await cache.add("status-test", {
                "id": "status-test",
                "status": "queued",
                "config": {},
                "output_dirs": [],
                "logs": []
            })

            # Update through cache
            await cache.update_status("status-test", "running")

            # Verify cache is updated
            cached = await cache.get("status-test")
            assert cached["status"] == "running"

            # Verify DB is updated
            from_db = await get_experiment("status-test")
            assert from_db["status"] == "running"
        finally:
            await close_connection()

    @pytest.mark.asyncio
    async def test_cache_logs_deprecated(self, patch_db_path):
        """Test that log caching is deprecated.

        NOTE: Logs are now stored in Redis Streams, not in ExperimentCache.
        The cache methods remain for backward compatibility but do nothing.
        """
        from services.database import (
            ExperimentCache, create_experiment, close_connection
        )

        try:
            cache = ExperimentCache()

            await create_experiment("log-test", {})
            await cache.add("log-test", {
                "id": "log-test",
                "status": "running",
                "config": {},
                "output_dirs": []
            })

            # Log caching is removed - cache doesn't store logs anymore
            # Logs are stored directly in Redis Streams
            exp = await cache.get("log-test")
            assert exp is not None
            assert exp["status"] == "running"
        finally:
            await close_connection()

    @pytest.mark.asyncio
    async def test_cache_remove(self, patch_db_path):
        """Test removing from cache keeps data in DB."""
        from services.database import (
            ExperimentCache, create_experiment, get_experiment, close_connection
        )

        try:
            cache = ExperimentCache()

            await create_experiment("remove-test", {"key": "value"})
            await cache.add("remove-test", {
                "id": "remove-test",
                "status": "running",
                "config": {"key": "value"},
                "output_dirs": [],
                "logs": []
            })

            # Remove from cache
            await cache.remove("remove-test")

            # Should still be in DB
            from_db = await get_experiment("remove-test")
            assert from_db is not None
            assert from_db["config"]["key"] == "value"
        finally:
            await close_connection()

    def test_get_running_ids(self, patch_db_path):
        """Test getting running experiment IDs from cache."""
        from services.database import ExperimentCache

        cache = ExperimentCache()
        cache._cache = {
            "exp-1": {"status": "running"},
            "exp-2": {"status": "completed"},
            "exp-3": {"status": "running"},
            "exp-4": {"status": "queued"}
        }

        running = cache.get_running_ids()

        assert len(running) == 2
        assert "exp-1" in running
        assert "exp-3" in running
        assert "exp-2" not in running


class TestExperimentHighlights:
    """Tests for the get_experiment_highlights() function."""

    @pytest.mark.asyncio
    async def test_highlights_returns_correct_aggregates(self, patch_db_path):
        """Highlights should return MAX(profit), AVG(utility), COUNT(*)."""
        from services.database import (
            create_experiment, append_metric, get_experiment_highlights,
            get_connection, close_connection,
        )

        try:
            exp_id = "hl-agg"
            await create_experiment(exp_id, {})

            await append_metric(exp_id, sim_time=10.0, edge_profit=100.0, user_utility=0.80)
            await append_metric(exp_id, sim_time=20.0, edge_profit=200.0, user_utility=0.90)
            await append_metric(exp_id, sim_time=30.0, edge_profit=150.0, user_utility=0.70)

            highlights = await get_experiment_highlights([exp_id])

            assert exp_id in highlights
            hl = highlights[exp_id]
            assert hl["maxProfit"] == 200.0
            assert abs(hl["avgUtility"] - 0.80) < 0.01
            assert hl["dataPoints"] == 3
        finally:
            await close_connection()

    @pytest.mark.asyncio
    async def test_highlights_handles_no_metrics(self, patch_db_path):
        """Highlights should return empty dict for experiments with no metrics."""
        from services.database import (
            create_experiment, get_experiment_highlights, get_connection, close_connection,
        )

        try:
            exp_id = "hl-empty"
            await create_experiment(exp_id, {})
            await get_connection()

            highlights = await get_experiment_highlights([exp_id])
            assert exp_id not in highlights
        finally:
            await close_connection()

    @pytest.mark.asyncio
    async def test_highlights_empty_ids_list(self, patch_db_path):
        """Highlights with empty ID list should return empty dict."""
        from services.database import get_experiment_highlights, get_connection, close_connection

        try:
            await get_connection()
            highlights = await get_experiment_highlights([])
            assert highlights == {}
        finally:
            await close_connection()

    @pytest.mark.asyncio
    async def test_highlights_batch_query_multiple_experiments(self, patch_db_path):
        """Highlights should batch-query metrics for multiple experiments."""
        from services.database import (
            create_experiment, append_metric, get_experiment_highlights, close_connection,
        )

        try:
            for i in range(3):
                eid = f"hl-batch-{i}"
                await create_experiment(eid, {})
                await append_metric(eid, sim_time=10.0, edge_profit=float(i * 100), user_utility=0.5 + i * 0.1)

            ids = [f"hl-batch-{i}" for i in range(3)]
            highlights = await get_experiment_highlights(ids)

            assert len(highlights) == 3
            assert highlights["hl-batch-0"]["maxProfit"] == 0.0
            assert highlights["hl-batch-2"]["maxProfit"] == 200.0
        finally:
            await close_connection()


class TestMetricsTimeseriesPersistence:
    """Tests for metric time-series persistence and retrieval semantics."""

    @pytest.mark.asyncio
    async def test_metrics_batch_preserves_zero_and_cumulative_profit(self, patch_db_path):
        from services.database import (
            create_experiment,
            append_metrics_batch,
            get_metrics_timeseries,
            close_connection,
        )

        try:
            exp_id = "metrics-persist-1"
            await create_experiment(exp_id, {})
            await append_metrics_batch(exp_id, [
                {
                    "sim_time": 1.0,
                    "edge_profit": 0.0,
                    "marginal_profit": 0.0,
                    "cumulative_net_profit": 0.0,
                    "user_utility": 0.1,
                    "active_ues": 10,
                },
                {
                    "sim_time": 2.0,
                    "edge_profit": 5.0,
                    "marginal_profit": 5.0,
                    "cumulative_net_profit": 5.0,
                    "user_utility": 0.2,
                    "active_ues": 11,
                },
            ])

            ts = await get_metrics_timeseries(exp_id)
            assert len(ts) == 2
            assert ts[0]["edge_profit"] == 0.0
            assert ts[0]["cumulative_net_profit"] == 0.0
            assert ts[1]["edge_profit"] == 5.0
            assert ts[1]["cumulative_net_profit"] == 5.0
        finally:
            await close_connection()


class TestGetExperimentsByStatuses:
    """Tests for the get_experiments_by_statuses() function."""

    @pytest.mark.asyncio
    async def test_returns_matching_statuses(self, patch_db_path):
        """Should return experiments matching any of the given statuses."""
        from services.database import (
            create_experiment, update_experiment_status,
            get_experiments_by_statuses, close_connection,
        )

        try:
            await create_experiment("s-q1", {})
            await create_experiment("s-r1", {})
            await update_experiment_status("s-r1", "running")
            await create_experiment("s-c1", {})
            await update_experiment_status("s-c1", "completed")

            results = await get_experiments_by_statuses(["running", "queued"])
            ids = [r["id"] for r in results]
            assert "s-q1" in ids
            assert "s-r1" in ids
            assert "s-c1" not in ids
        finally:
            await close_connection()

    @pytest.mark.asyncio
    async def test_returns_empty_for_no_match(self, patch_db_path):
        """Should return empty list when no experiments match."""
        from services.database import (
            create_experiment, get_experiments_by_statuses, close_connection,
        )

        try:
            await create_experiment("s-none", {})

            results = await get_experiments_by_statuses(["running", "completed"])
            assert results == []
        finally:
            await close_connection()

    @pytest.mark.asyncio
    async def test_respects_limit(self, patch_db_path):
        """Should respect the limit parameter."""
        from services.database import (
            create_experiment, get_experiments_by_statuses, close_connection,
        )

        try:
            for i in range(10):
                await create_experiment(f"s-lim-{i}", {})

            results = await get_experiments_by_statuses(["queued"], limit=3)
            assert len(results) == 3
        finally:
            await close_connection()

    @pytest.mark.asyncio
    async def test_empty_statuses_returns_empty(self, patch_db_path):
        """Empty statuses list should return empty results."""
        from services.database import get_experiments_by_statuses, close_connection

        try:
            results = await get_experiments_by_statuses([])
            assert results == []
        finally:
            await close_connection()
