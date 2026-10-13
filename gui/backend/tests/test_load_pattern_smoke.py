import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts.smoke_load_patterns import _patterns_in_config_order, _resolve_patterns


def test_resolve_all_patterns_uses_registry_order():
    patterns = _resolve_patterns("all")
    assert patterns == _patterns_in_config_order()
    assert "steady" in patterns
    assert "burst" in patterns


def test_resolve_patterns_rejects_unknown():
    with pytest.raises(ValueError, match="Unknown load patterns"):
        _resolve_patterns("steady,does_not_exist")


@pytest.mark.skipif(
    os.getenv("EISIM_RUN_NON_MOCK_SMOKE") != "1",
    reason="Set EISIM_RUN_NON_MOCK_SMOKE=1 to run real Java smoke simulations.",
)
def test_non_mocked_smoke_runs_all_patterns(tmp_path: Path):
    backend_root = BACKEND_ROOT
    script = backend_root / "scripts" / "smoke_load_patterns.py"
    run_id = "pytest_non_mocked_all_patterns"
    output_root = tmp_path / "smoke_runs"

    cmd = [
        sys.executable,
        str(script),
        "--patterns",
        "all",
        "--duration-minutes",
        "1",
        "--device-count",
        "120",
        "--server-count",
        "8",
        "--pricing-model",
        "Stackelberg",
        "--output-root",
        str(output_root),
        "--run-id",
        run_id,
    ]
    completed = subprocess.run(
        cmd,
        cwd=str(backend_root),
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0, (
        f"Smoke script failed.\nSTDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
    )

    summary_path = output_root / run_id / "summary.json"
    assert summary_path.exists()

    with summary_path.open("r", encoding="utf-8") as f:
        rows = json.load(f)

    assert len(rows) >= 2
    generated = {int(r["generated_tasks"]) for r in rows}
    assert len(generated) > 1
