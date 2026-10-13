from fastapi.testclient import TestClient


def test_resource_estimate_includes_slurm_recommendation():
    from main import app

    client = TestClient(app)
    response = client.post(
        "/api/resources/estimate",
        json={
            "pricing_model": "DDPG",
            "topology": "D",
            "server_count": 100,
            "device_count": 1000,
            "duration": 60,
            "iterations": 100,
        },
    )

    assert response.status_code == 200
    body = response.json()
    plan = body["data"]["slurm_recommendation"]
    assert plan["slurm_cpus"] >= 4
    assert plan["slurm_mem_mb"] >= 8192
    assert plan["slurm_time"] == "1-12:00:00"


def test_slurm_auto_hydration_sets_scheduler_resources():
    from main import _hydrate_slurm_defaults

    payload = {
        "target": "remote",
        "remote_scheduler": "slurm",
        "container_runtime": "apptainer",
        "pricing_model": "Stackelberg",
        "topology": "C",
        "server_count": 20,
        "device_count": 1000,
        "duration": 60,
        "iterations": 1,
        "resource_mode": "auto",
        "backend_target": {"remoteScheduler": "slurm", "slurmResourceMode": "auto"},
    }

    _hydrate_slurm_defaults(payload)

    assert payload["slurm_cpus"] >= 1
    assert payload["slurm_mem_mb"] >= 8192
    assert payload["slurm_time"]
    assert payload["backend_target"]["slurm_cpus"] == payload["slurm_cpus"]
    assert payload["backend_target"]["slurmCpus"] == payload["slurm_cpus"]


def test_roihu_auto_hydration_uses_tmpdir_without_legacy_nvme_gres():
    from main import _hydrate_slurm_defaults

    payload = {
        "target": "remote",
        "target_host": "roihu-cpu.csc.fi",
        "remote_scheduler": "slurm",
        "container_runtime": "apptainer",
        "pricing_model": "Fixed",
        "topology": "C",
        "server_count": 20,
        "device_count": 1000,
        "duration": 60,
        "iterations": 1,
        "resource_mode": "auto",
    }

    _hydrate_slurm_defaults(payload)

    assert payload["slurm_nvme_gb"] == 0
    assert any("$TMPDIR" in warning for warning in payload["slurm_auto_resource_plan"]["warnings"])
