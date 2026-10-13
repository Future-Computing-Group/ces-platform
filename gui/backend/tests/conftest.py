"""
Pytest configuration and fixtures for CES backend tests.
"""

import os
import sys
import asyncio
from pathlib import Path

import pytest


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def pytest_configure(config):
    """Configure pytest."""
    config.addinivalue_line(
        "markers", "slow: marks tests as slow (deselect with '-m \"not slow\"')"
    )
    config.addinivalue_line(
        "markers", "integration: marks tests as integration tests requiring running backend"
    )


@pytest.fixture
def sample_config():
    """Provides a sample configuration for testing."""
    return {
        "topology": "C",
        "server_count": 10,
        "heterogeneous": False,
        "seed": 42,
        "map_length": 1100,
        "map_width": 1100,
        "coverage_radius": 45,
        "link_strategy": "tree",
        "placement_strategy": "degree"
    }


@pytest.fixture
def hetero_config():
    """Provides a sample heterogeneous configuration."""
    return {
        "topology": "C",
        "server_count": 20,
        "heterogeneous": True,
        "seed": 42,
        "map_length": 1100,
        "map_width": 1100,
        "coverage_radius": 45,
        "link_strategy": "tree",
        "placement_strategy": "degree",
        "hetero_configs": {
            "A": {"cores": 20, "mips": 23809, "ram": 115663, "storage": 1893492,
                  "idleConsumption": 125, "maxConsumption": 220, "count": 6},
            "B": {"cores": 15, "mips": 19048, "ram": 77108, "storage": 1211834,
                  "idleConsumption": 105, "maxConsumption": 185, "count": 8},
            "C": {"cores": 10, "mips": 14286, "ram": 48193, "storage": 757396,
                  "idleConsumption": 85, "maxConsumption": 150, "count": 6}
        }
    }


@pytest.fixture
def ddpg_config():
    """Provides a DDPG configuration."""
    return {
        "topology": "C",
        "server_count": 20,
        "heterogeneous": False,
        "pricing_model": "DDPG",
        "ddpg_config": {
            "randomDecisionSteps": 0,
            "replayBufferSize": 2000,
            "batchSize": 128,
            "discountFactor": 0.99,
            "learningRateActor": 0.001,
            "learningRateCritic": 0.001,
            "tau": 0.005,
            "modelUpdates": 1,
            "noiseSD": 0.5,
            "noiseDecay": 0.000001
        }
    }


@pytest.fixture(autouse=True)
def require_ces_backend_for_integration(request):
    """Refuse to run live tests against a non-CES service."""
    if request.node.get_closest_marker("integration") is None:
        return

    import httpx

    base_url = os.getenv("CES_BACKEND_URL", "http://localhost:8000").rstrip("/")
    try:
        response = httpx.get(f"{base_url}/", timeout=2.0)
    except httpx.RequestError:
        pytest.skip(f"CES backend is not running at {base_url}")

    try:
        payload = response.json()
        service_status = payload.get("status") if isinstance(payload, dict) else None
    except ValueError:
        service_status = None

    if response.status_code != 200 or service_status != "CES Backend is running":
        refusal = (
            f"Refusing to run mutating integration tests: {base_url} is not a CES backend"
        )
        print(refusal, flush=True)
        pytest.exit(refusal, returncode=2)


def pytest_sessionfinish(session, exitstatus):
    """Close the shared SQLite worker cleanly instead of forcing process exit."""
    from services.database import close_connection

    asyncio.run(close_connection())
