import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

def test_check_local_target():
    response = client.post("/api/targets/check", json={
        "name": "Local Test",
        "mode": "local",
        "access_method": "ssh"
    })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["data"]["reachable"] is True
    assert "specs" in data["data"]
    assert data["data"]["specs"]["hostname"] != ""

def test_check_remote_invalid():
    # Test with a definitely invalid host to check error handling
    response = client.post("/api/targets/check", json={
        "name": "Invalid Remote",
        "mode": "remote",
        "access_method": "ssh",
        "target_host": "non-existent-host-999-debug",
        "use_ssh_config": True
    })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "error"
    assert data["data"]["reachable"] is False
    assert "Could not resolve hostname" in data["data"]["message"] or "Name or service not known" in data["data"]["message"] or "Temporary failure in name resolution" in data["data"]["message"]

def test_check_remote_missing_host():
    response = client.post("/api/targets/check", json={
        "mode": "remote",
        "access_method": "ssh",
        "target_host": None
    })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "error"
    assert "Missing target_host" in data["data"]["message"]


@pytest.mark.asyncio
async def test_remote_probe_exports_runtime_image_env(monkeypatch):
    from main import TargetCheckRequest, _probe_remote_target

    captured = {}

    async def fake_run_subprocess(cmd, timeout_sec=45.0):
        captured["cmd"] = cmd
        return {
            "ok": True,
            "stdout": "\n".join([
                "HOSTNAME=puhti-login",
                "OS=Linux test",
                "CPU_CORES=4",
                "MEM_KB=1024",
                "DOCKER=not-installed",
                "TMUX=tmux 2.7",
                "APPTAINER=apptainer version 1.3.6",
                "SLURM_SBATCH=/usr/bin/sbatch",
                "SLURM_SQUEUE=/usr/bin/squeue",
                "IMAGE_FOUND=yes",
            ]),
            "stderr": "",
        }

    monkeypatch.setattr("main._run_subprocess", fake_run_subprocess)

    result = await _probe_remote_target(TargetCheckRequest(
        name="Puhti",
        mode="remote",
        access_method="ssh",
        target_host="puhti.csc.fi",
        target_user="vdo",
        ssh_key_path="/tmp/.ssh/id_ed25519_puhti",
        container_runtime="apptainer",
        remote_scheduler="slurm",
        apptainer_sif_path="/scratch/project/image.sif",
    ))

    remote_script = captured["cmd"][-1]
    assert "export CHECK_RUNTIME=apptainer;" in remote_script
    assert "export CHECK_IMAGE=/scratch/project/image.sif;" in remote_script
    assert result["reachable"] is True
    assert result["specs"]["image_found"] == "yes"


@pytest.mark.asyncio
async def test_remote_probe_rejects_missing_unmaterializable_sif(monkeypatch):
    from main import TargetCheckRequest, _probe_remote_target

    async def fake_run_subprocess(cmd, timeout_sec=45.0):
        return {
            "ok": True,
            "stdout": "\n".join([
                "HOSTNAME=hpc-login",
                "OS=Linux test",
                "CPU_CORES=4",
                "MEM_KB=1024",
                "DOCKER=not-installed",
                "TMUX=tmux 3.0",
                "APPTAINER=apptainer version 1.3.6",
                "SLURM_SBATCH=/usr/bin/sbatch",
                "SLURM_SQUEUE=/usr/bin/squeue",
                "IMAGE_FOUND=no",
            ]),
            "stderr": "",
        }

    monkeypatch.setattr("main._run_subprocess", fake_run_subprocess)
    result = await _probe_remote_target(TargetCheckRequest(
        name="HPC",
        mode="remote",
        access_method="ssh",
        target_host="hpc.example",
        target_user="researcher",
        container_runtime="apptainer",
        remote_scheduler="slurm",
        apptainer_sif_path="/scratch/project/images/ces.sif",
    ))

    assert result["reachable"] is False
    assert result["status"] == "not-ready"
    assert "no registry source" in result["message"]
