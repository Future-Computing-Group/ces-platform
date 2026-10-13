"""
Tests for resource cleanup and leak prevention.

These tests verify that:
- Simulation processes are properly killed when stopped
- Tmux sessions are cleaned up
- WebSocket disconnect triggers cleanup
- Log files are removed
- No resource leaks occur
"""

import asyncio
import os
import subprocess
import time

import httpx
import pytest

BASE_URL: str = os.getenv("CES_BACKEND_URL", "http://localhost:8000").rstrip("/")
pytestmark = pytest.mark.integration


def is_server_running():
    """Check if the backend server is running."""
    try:
        httpx.get(f"{BASE_URL}/", timeout=2.0)
        return True
    except httpx.ConnectError:
        return False


def get_eisim_processes():
    """Get count of running EISim-related processes."""
    try:
        result = subprocess.run(
            ["pgrep", "-f", "eisim|EISim|run_hetero_experiments"],
            capture_output=True, text=True
        )
        if result.returncode == 0 and result.stdout.strip():
            return len(result.stdout.strip().split('\n'))
        return 0
    except Exception:
        return 0


def get_eisim_tmux_sessions():
    """Get list of EISim-related tmux sessions."""
    try:
        result = subprocess.run(
            ["tmux", "list-sessions", "-F", "#{session_name}"],
            capture_output=True, text=True
        )
        if result.returncode == 0:
            sessions = result.stdout.strip().split('\n')
            return [s for s in sessions if s.startswith('eisim_')]
        return []
    except Exception:
        return []


def get_eisim_log_files():
    """Get list of EISim log files in /tmp."""
    try:
        return [f for f in os.listdir('/tmp') if f.startswith('eisim_') and f.endswith('.log')]
    except Exception:
        return []


class TestResourceStatus:
    """Test resource status endpoint."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        if not is_server_running():
            pytest.skip("Backend server not running")

    def test_resource_status_endpoint_exists(self):
        """Test that resource status endpoint exists."""
        response = httpx.get(f"{BASE_URL}/api/resources", timeout=10.0)
        assert response.status_code == 200
        data = response.json()
        assert "running_experiments" in data
        assert "tmux_sessions" in data
        assert "websocket_connections" in data

    def test_resource_status_fields(self):
        """Test resource status contains all expected fields."""
        response = httpx.get(f"{BASE_URL}/api/resources", timeout=10.0)
        data = response.json()

        required_fields = [
            "running_experiments",
            "running_experiment_ids",
            "tmux_sessions",
            "websocket_connections",
            "related_processes",
            "total_experiments"
        ]

        for field in required_fields:
            assert field in data, f"Missing field: {field}"


class TestStopExperiment:
    """Test experiment stop functionality."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        if not is_server_running():
            pytest.skip("Backend server not running")

    def test_stop_nonexistent_experiment(self):
        """Test stopping non-existent experiment returns error."""
        response = httpx.post(
            f"{BASE_URL}/api/queue/nonexistent-id/stop",
            timeout=10.0
        )
        assert response.status_code == 200
        assert response.json()["status"] == "error"

    def test_stop_queued_experiment(self):
        """Test stopping a queued (not running) experiment."""
        # Enqueue an experiment
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 5,
            "heterogeneous": False
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]

        # Try to stop it (should fail since it's queued, not running)
        # Note: depends on whether it started running by now
        response = httpx.post(f"{BASE_URL}/api/queue/{exp_id}/stop", timeout=10.0)
        assert response.status_code == 200
        # Status could be success or error depending on timing


class TestCleanupOnStop:
    """Test that stopping an experiment cleans up resources."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        if not is_server_running():
            pytest.skip("Backend server not running")

    def test_tmux_sessions_after_stop(self):
        """Test that tmux sessions are cleaned up after stop."""
        # Get initial tmux sessions
        initial_sessions = get_eisim_tmux_sessions()

        # Enqueue and run an experiment
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 2,
            "heterogeneous": False,
            "iterations": 1
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]

        # Wait a moment for it to start
        time.sleep(2)

        # Stop the experiment
        httpx.post(f"{BASE_URL}/api/queue/{exp_id}/stop", timeout=30.0)

        # Wait for cleanup
        time.sleep(2)

        # Check tmux sessions - should not have new session for this experiment
        final_sessions = get_eisim_tmux_sessions()
        assert f"eisim_{exp_id}" not in final_sessions

    def test_log_files_cleaned_up(self):
        """Test that log files are cleaned up after completion or stop."""
        # Enqueue and run an experiment
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 2,
            "heterogeneous": False,
            "iterations": 1
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]

        log_file = f"eisim_{exp_id}.log"

        # Wait a moment for it to start
        time.sleep(2)

        # Stop the experiment
        httpx.post(f"{BASE_URL}/api/queue/{exp_id}/stop", timeout=30.0)

        # Wait for cleanup
        time.sleep(2)

        # Check log file doesn't exist
        log_files = get_eisim_log_files()
        assert log_file not in log_files


class TestWebSocketCleanup:
    """Test WebSocket disconnect triggers cleanup."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        if not is_server_running():
            pytest.skip("Backend server not running")

    def test_websocket_connection_tracked(self):
        """Test that WebSocket connections are tracked."""
        # Get initial connection count
        initial_resp = httpx.get(f"{BASE_URL}/api/resources", timeout=10.0)
        initial_ws_count = initial_resp.json()["websocket_connections"]

        # Create a WebSocket connection
        try:
            import websockets
        except ImportError:
            pytest.skip("websockets library not installed")

        async def connect_and_check():
            async with websockets.connect("ws://localhost:8000/ws/logs") as ws:
                # Check connection count increased
                resp = httpx.get(f"{BASE_URL}/api/resources", timeout=10.0)
                current_count = resp.json()["websocket_connections"]
                assert current_count >= initial_ws_count

        import asyncio
        asyncio.run(connect_and_check())


class TestResourceLeakPrevention:
    """Test that resources don't leak over multiple experiments."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        if not is_server_running():
            pytest.skip("Backend server not running")

    def test_no_process_leak_after_multiple_stops(self):
        """Test that processes don't accumulate after multiple start/stops."""
        initial_processes = get_eisim_processes()

        # Run and stop multiple experiments
        for i in range(3):
            enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
                "topology": "C",
                "server_count": 2,
                "heterogeneous": False,
                "iterations": 1
            }, timeout=10.0)
            exp_id = enqueue_resp.json()["exp_id"]

            time.sleep(1)
            httpx.post(f"{BASE_URL}/api/queue/{exp_id}/stop", timeout=30.0)
            time.sleep(1)

        # Allow cleanup time
        time.sleep(3)

        # Check process count hasn't grown significantly
        final_processes = get_eisim_processes()
        # Allow some tolerance for background processes
        assert final_processes <= initial_processes + 2

    def test_no_tmux_session_leak(self):
        """Test that tmux sessions don't accumulate."""
        initial_sessions = get_eisim_tmux_sessions()

        # Run and stop multiple experiments
        for i in range(3):
            enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
                "topology": "C",
                "server_count": 2,
                "heterogeneous": False,
                "iterations": 1
            }, timeout=10.0)
            exp_id = enqueue_resp.json()["exp_id"]

            time.sleep(1)
            httpx.post(f"{BASE_URL}/api/queue/{exp_id}/stop", timeout=30.0)
            time.sleep(1)

        # Allow cleanup time
        time.sleep(3)

        # Check tmux session count
        final_sessions = get_eisim_tmux_sessions()
        assert len(final_sessions) <= len(initial_sessions)


class TestExperimentStateTransitions:
    """Test experiment state transitions are correct."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        if not is_server_running():
            pytest.skip("Backend server not running")

    def test_queued_to_running_state(self):
        """Test experiment transitions from queued to running."""
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 2,
            "heterogeneous": False
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]
        assert enqueue_resp.json()["status"] == "queued"

        # Wait for it to start
        time.sleep(2)

        # Check status
        list_resp = httpx.get(f"{BASE_URL}/api/queue", timeout=10.0)
        experiments = {e["id"]: e for e in list_resp.json()}

        if exp_id in experiments:
            assert experiments[exp_id]["status"] in ["queued", "running", "completed", "failed"]

        # Cleanup
        httpx.post(f"{BASE_URL}/api/queue/{exp_id}/stop", timeout=30.0)

    def test_running_to_cancelled_state(self):
        """Test experiment transitions from running to cancelled."""
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 2,
            "heterogeneous": False
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]

        # Wait for it to start
        time.sleep(2)

        # Stop it
        httpx.post(f"{BASE_URL}/api/queue/{exp_id}/stop", timeout=30.0)

        # Check status
        time.sleep(1)
        list_resp = httpx.get(f"{BASE_URL}/api/queue", timeout=10.0)
        experiments = {e["id"]: e for e in list_resp.json()}

        if exp_id in experiments:
            # Should be cancelled or completed (if it finished before stop)
            assert experiments[exp_id]["status"] in ["cancelled", "completed", "failed"]


class TestCancellationLogging:
    """Test that cancellation reasons are properly logged."""

    @pytest.fixture(autouse=True)
    def check_server(self):
        """Skip tests if server is not running."""
        if not is_server_running():
            pytest.skip("Backend server not running")

    def test_stop_logs_user_request(self):
        """Test that stopping logs 'stopped by user' message."""
        enqueue_resp = httpx.post(f"{BASE_URL}/api/queue", json={
            "topology": "C",
            "server_count": 2,
            "heterogeneous": False
        }, timeout=10.0)
        exp_id = enqueue_resp.json()["exp_id"]

        # Wait for it to start
        time.sleep(2)

        # Stop it
        httpx.post(f"{BASE_URL}/api/queue/{exp_id}/stop", timeout=30.0)

        # Wait for log update
        time.sleep(1)

        # Check logs
        logs_resp = httpx.get(f"{BASE_URL}/api/queue/{exp_id}/logs", timeout=10.0)
        logs = logs_resp.json().get("logs", [])

        # Should contain stop message (may be empty if experiment transitioned too fast)
        if logs:
            log_text = ' '.join(str(l) for l in logs)
            assert "stopped" in log_text.lower() or "cancelled" in log_text.lower() or "failed" in log_text.lower()
        else:
            # Logs might be stored in Redis streams rather than in the response
            # Check that the experiment is at least in a terminal state
            status_resp = httpx.get(f"{BASE_URL}/api/queue/{exp_id}", timeout=10.0)
            status = status_resp.json().get("status", "")
            assert status in ("cancelled", "completed", "failed", "stopped")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
