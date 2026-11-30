import json
from pathlib import Path

from services import scientific_workflows

import pytest
from fastapi.testclient import TestClient

from main import app
from services.scientific_workflows import (
    create_launch_plan,
    inspect_protocol,
    list_protocols,
)

client = TestClient(app)


@pytest.fixture(autouse=True)
def protocol_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    protocols = tmp_path / "protocols"
    runners = tmp_path / "tools"
    protocols.mkdir()
    runners.mkdir()
    for identity in (
        "rq1_v12_compute_replay_protocol", "rq1_v10_network_evaluation_protocol",
        "rq1_v11_compute_oracle_protocol", "rq1_confirmatory_v3_protocol",
        "rq1_confirmatory_protocol",
    ):
        (protocols / f"{identity}.json").write_text(json.dumps({
            "schema": "ces-test-protocol/v1", "frozenBeforeHoldout": True,
            "claimBoundary": "Synthetic test fixture; no experimental evidence.",
        }))
    for runner in scientific_workflows.RUNNERS.values():
        (runners / runner.script).write_text("# synthetic runner fixture\n")
    monkeypatch.setattr(scientific_workflows, "EXPERIMENTS_ROOT", protocols)
    monkeypatch.setattr(scientific_workflows, "RQ1_RUNNERS_ROOT", runners)


def test_catalog_exposes_immutable_protocols_and_runner_contracts() -> None:
    protocols = list_protocols()
    by_id = {item["id"]: item for item in protocols}

    v12 = by_id["rq1_v12_compute_replay_protocol"]
    assert v12["state"] == "frozen"
    assert len(v12["sha256"]) == 64
    assert v12["runner"]["script"] == "run_rq1_v12_compute_holdout.py"
    assert any(
        field["key"] == "calibration_source" for field in v12["runner"]["inputs"]
    )

    # Historical protocols remain inspectable without pretending that a
    # currently compatible managed runner exists.
    assert by_id["rq1_confirmatory_v3_protocol"]["runner"] is None
    assert by_id["rq1_confirmatory_protocol"]["runner"] is None

    v10_fields = {
        field["key"]: field
        for field in by_id["rq1_v10_network_evaluation_protocol"]["runner"]["inputs"]
    }
    assert v10_fields["v9_results"]["required"] is True
    assert "endpoint" not in v10_fields


def test_imported_protocol_is_inspected_but_not_registered_for_execution() -> None:
    inspected = inspect_protocol(
        {
            "schema": "ces-example-protocol/v1",
            "status": "DEVELOPMENT_ONLY",
            "claimBoundary": "diagnostic only",
        }
    )

    assert inspected["registered"] is False
    assert inspected["state"] == "development"
    assert inspected["runner"] is None


def test_plan_fails_closed_on_changed_hash_and_missing_inputs() -> None:
    protocol = next(
        item
        for item in list_protocols()
        if item["id"] == "rq1_v11_compute_oracle_protocol"
    )

    with pytest.raises(ValueError, match="changed after selection"):
        create_launch_plan(protocol["id"], "0" * 64, {})

    plan = create_launch_plan(protocol["id"], protocol["sha256"], {})
    assert plan["valid"] is False
    assert {issue["field"] for issue in plan["issues"]} == {"source", "output"}
    assert plan["argv"] == []


def test_plan_builds_argv_without_shell_interpolation(tmp_path: Path) -> None:
    protocol = next(
        item
        for item in list_protocols()
        if item["id"] == "rq1_v11_compute_oracle_protocol"
    )
    source = tmp_path / "source with spaces"
    source.mkdir()

    plan = create_launch_plan(
        protocol["id"],
        protocol["sha256"],
        {
            "source": str(source),
            "output": str(tmp_path / "output;still-one-argument"),
        },
    )

    assert plan["valid"] is True
    runner = Path(plan["argv"][1])
    assert runner.is_file()
    assert runner == scientific_workflows.RQ1_RUNNERS_ROOT / protocol["runner"]["script"]
    assert plan["launch_supported"] is False
    assert str(source) in plan["argv"]
    assert str(tmp_path / "output;still-one-argument") in plan["argv"]
    assert "--protocol" in plan["argv"]


def test_protocol_api_lists_and_validates_plans(tmp_path: Path) -> None:
    response = client.get("/api/scientific-workflows/protocols")
    assert response.status_code == 200
    protocols = response.json()["data"]["protocols"]
    selected = next(
        item for item in protocols if item["id"] == "rq1_v11_compute_oracle_protocol"
    )

    source = tmp_path / "sealed"
    source.mkdir()
    planned = client.post(
        "/api/scientific-workflows/plan",
        json={
            "protocol_id": selected["id"],
            "expected_sha256": selected["sha256"],
            "inputs": {"source": str(source), "output": str(tmp_path / "new-output")},
        },
    )
    assert planned.status_code == 200
    assert planned.json()["data"]["valid"] is True


def test_empty_catalog_is_valid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scientific_workflows, "EXPERIMENTS_ROOT", tmp_path / "absent")
    assert list_protocols() == []
