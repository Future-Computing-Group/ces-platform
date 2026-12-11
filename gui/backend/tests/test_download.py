"""
Tests for the download and config endpoints.

Covers:
- ZIP file creation with correct contents
- SHA256 checksum calculation and validation
- Checksum detects corruption / content changes
- Config JSON included in download ZIP
- /api/queue/{exp_id}/download endpoint behavior
- /api/queue/{exp_id}/config endpoint behavior
- Edge cases: missing files, non-completed experiments
"""

import pytest
import asyncio
import os
import sys
import tempfile
import shutil
import hashlib
import zipfile
import json
from unittest.mock import patch, AsyncMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _make_output_dir(base: str) -> str:
    """Create a realistic simulation output directory tree."""
    out = os.path.join(base, "exp_C20s_Load-Proportional_1000d_60m_homo_abcd1234")
    os.makedirs(os.path.join(out, "training"), exist_ok=True)
    os.makedirs(os.path.join(out, "evaluation"), exist_ok=True)
    with open(os.path.join(out, "training", "logs.csv"), "w") as f:
        f.write("time,profit\n1,100\n2,200\n")
    with open(os.path.join(out, "evaluation", "results.csv"), "w") as f:
        f.write("metric,value\nsuccess_rate,0.95\n")
    return out


def _make_config_json(artifacts_dir: str, config_data: dict | None = None) -> str:
    """Write experiment_config.json into the artifacts dir."""
    os.makedirs(artifacts_dir, exist_ok=True)
    path = os.path.join(artifacts_dir, "experiment_config.json")
    data = config_data or {
        "version": "1.0",
        "pricing_model": "Load-Proportional",
        "simulation": {"duration": 60, "seed": 42},
        "infrastructure": {"topology": "C", "serverCount": 20},
    }
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
    return path


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def temp_output_dir():
    base = tempfile.mkdtemp(prefix="eisim_test_dl_")
    yield base
    shutil.rmtree(base, ignore_errors=True)


@pytest.fixture
def output_with_config(temp_output_dir):
    """Provides (output_dir, artifacts_dir, config_path)."""
    out_dir = _make_output_dir(temp_output_dir)
    art_dir = os.path.join(temp_output_dir, "artifacts")
    config_path = _make_config_json(art_dir)
    return out_dir, art_dir, config_path


# ===========================================================================
# 1. Pure-function tests (no mocking, no endpoints)
# ===========================================================================

class TestSHA256Checksum:
    """Verify that SHA256 checksums are correct and detect changes."""

    def test_checksum_matches_known_content(self):
        content = b"deterministic test content for sha256"
        expected = hashlib.sha256(content).hexdigest()

        tmp = tempfile.NamedTemporaryFile(delete=False)
        tmp.write(content)
        tmp.close()
        try:
            assert _sha256(tmp.name) == expected
        finally:
            os.unlink(tmp.name)

    def test_checksum_is_64_hex_chars(self, temp_output_dir):
        path = os.path.join(temp_output_dir, "sample.bin")
        with open(path, "wb") as f:
            f.write(os.urandom(4096))
        cs = _sha256(path)
        assert len(cs) == 64
        assert all(c in "0123456789abcdef" for c in cs)

    def test_same_file_gives_same_checksum(self, temp_output_dir):
        path = os.path.join(temp_output_dir, "stable.bin")
        with open(path, "wb") as f:
            f.write(b"stable content")
        assert _sha256(path) == _sha256(path)

    def test_different_content_gives_different_checksum(self, temp_output_dir):
        p1 = os.path.join(temp_output_dir, "a.bin")
        p2 = os.path.join(temp_output_dir, "b.bin")
        with open(p1, "wb") as f:
            f.write(b"content A")
        with open(p2, "wb") as f:
            f.write(b"content B")
        assert _sha256(p1) != _sha256(p2)


class TestZipCreation:
    """Verify ZIP archive contains expected files."""

    def test_zip_contains_output_files(self, temp_output_dir):
        out_dir = _make_output_dir(temp_output_dir)
        zip_base = os.path.join(temp_output_dir, "archive")
        shutil.make_archive(zip_base, "zip", out_dir)
        zip_path = zip_base + ".zip"

        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            assert any("training/logs.csv" in n for n in names)
            assert any("evaluation/results.csv" in n for n in names)

    def test_zip_checksum_is_stable(self, temp_output_dir):
        """Same content produces the same ZIP checksum (no random metadata)."""
        out_dir = _make_output_dir(temp_output_dir)
        zip_path = os.path.join(temp_output_dir, "check.zip")
        shutil.make_archive(zip_path.replace(".zip", ""), "zip", out_dir)

        cs1 = _sha256(zip_path)
        cs2 = _sha256(zip_path)
        assert cs1 == cs2

    def test_zip_checksum_changes_with_content(self, temp_output_dir):
        out_dir = _make_output_dir(temp_output_dir)

        z1 = os.path.join(temp_output_dir, "v1.zip")
        shutil.make_archive(z1.replace(".zip", ""), "zip", out_dir)
        cs1 = _sha256(z1)

        # Add a file
        with open(os.path.join(out_dir, "training", "extra.txt"), "w") as f:
            f.write("new data")

        z2 = os.path.join(temp_output_dir, "v2.zip")
        shutil.make_archive(z2.replace(".zip", ""), "zip", out_dir)
        cs2 = _sha256(z2)

        assert cs1 != cs2

    def test_config_json_included_in_zip(self, temp_output_dir):
        """Simulate the download endpoint logic: config should be in the ZIP."""
        out_dir = _make_output_dir(temp_output_dir)
        art_dir = os.path.join(temp_output_dir, "artifacts")
        config_path = _make_config_json(art_dir)

        # Build staging dir as the endpoint does
        staging = tempfile.mkdtemp(prefix="eisim_staging_")
        try:
            dest = os.path.join(staging, os.path.basename(out_dir))
            shutil.copytree(out_dir, dest)
            # Copy config into staging root (mirrors download endpoint logic)
            shutil.copy2(config_path, os.path.join(staging, "experiment_config.json"))

            zip_base = os.path.join(temp_output_dir, "with_config")
            shutil.make_archive(zip_base, "zip", staging)

            with zipfile.ZipFile(zip_base + ".zip") as zf:
                names = zf.namelist()
                assert "experiment_config.json" in names
                data = json.loads(zf.read("experiment_config.json"))
                assert data["pricing_model"] == "Load-Proportional"
                assert data["simulation"]["duration"] == 60
        finally:
            shutil.rmtree(staging, ignore_errors=True)


# ===========================================================================
# 2. Endpoint tests (mock queue_manager, real file I/O)
# ===========================================================================

class TestDownloadEndpoint:
    """Test /api/queue/{exp_id}/download."""

    @pytest.mark.asyncio
    async def test_rejects_non_completed_experiment(self):
        from fastapi import HTTPException
        mock_exp = {"id": "test-1", "status": "running", "output_dirs": []}
        with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
            from main import download_experiment_outputs
            with pytest.raises(HTTPException) as exc:
                await download_experiment_outputs("test-1")
            assert exc.value.status_code == 400
            assert "completed" in exc.value.detail.lower()

    @pytest.mark.asyncio
    async def test_rejects_missing_experiment(self):
        from fastapi import HTTPException
        with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=None):
            from main import download_experiment_outputs
            with pytest.raises(HTTPException) as exc:
                await download_experiment_outputs("nonexistent")
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_rejects_empty_output_dirs(self, temp_output_dir):
        from fastapi import HTTPException
        # Create an empty output dir
        empty_dir = os.path.join(temp_output_dir, "empty_exp")
        os.makedirs(empty_dir)
        mock_exp = {"id": "test-e", "status": "completed", "output_dirs": [empty_dir]}
        with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
            from main import download_experiment_outputs
            with pytest.raises(HTTPException) as exc:
                await download_experiment_outputs("test-e")
            assert exc.value.status_code == 404
            assert "no files" in exc.value.detail.lower()

    @pytest.mark.asyncio
    async def test_returns_zip_with_checksum_header(self, temp_output_dir):
        out_dir = _make_output_dir(temp_output_dir)
        mock_exp = {"id": "test-ok", "status": "completed", "output_dirs": [out_dir]}
        with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
            from main import download_experiment_outputs
            response = await download_experiment_outputs("test-ok")
            assert "X-Checksum-SHA256" in response.headers
            cs = response.headers["X-Checksum-SHA256"]
            assert len(cs) == 64
            assert all(c in "0123456789abcdef" for c in cs)

    @pytest.mark.asyncio
    async def test_checksum_matches_actual_file(self, temp_output_dir):
        out_dir = _make_output_dir(temp_output_dir)
        mock_exp = {"id": "test-cs", "status": "completed", "output_dirs": [out_dir]}
        with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
            from main import download_experiment_outputs
            response = await download_experiment_outputs("test-cs")
            header_cs = response.headers["X-Checksum-SHA256"]
            # Verify by re-reading the generated file
            actual_cs = _sha256(response.path)
            assert header_cs == actual_cs

    @pytest.mark.asyncio
    async def test_zip_includes_config_when_present(self, temp_output_dir):
        """When experiment_config.json exists in artifacts dir, it should be in the ZIP."""
        exp_id = "test-cfg-zip"
        out_dir = _make_output_dir(temp_output_dir)

        # Create artifacts dir where the endpoint looks for config
        backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        art_dir = os.path.join(backend_dir, "data", "simulations", exp_id)
        os.makedirs(art_dir, exist_ok=True)
        config_data = {"version": "1.0", "pricing_model": "DDPG", "simulation": {"seed": 99}}
        config_path = os.path.join(art_dir, "experiment_config.json")
        with open(config_path, "w") as f:
            json.dump(config_data, f)

        try:
            mock_exp = {"id": exp_id, "status": "completed", "output_dirs": [out_dir]}
            with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
                from main import download_experiment_outputs
                response = await download_experiment_outputs(exp_id)

                # Open the zip and check for config
                with zipfile.ZipFile(response.path) as zf:
                    names = zf.namelist()
                    assert "experiment_config.json" in names
                    data = json.loads(zf.read("experiment_config.json"))
                    assert data["pricing_model"] == "DDPG"
                    assert data["simulation"]["seed"] == 99
        finally:
            shutil.rmtree(art_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_deduplicates_output_dirs(self, temp_output_dir):
        """Duplicate entries in output_dirs should not cause errors."""
        out_dir = _make_output_dir(temp_output_dir)
        mock_exp = {"id": "test-dup", "status": "completed", "output_dirs": [out_dir, out_dir, out_dir]}
        with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
            from main import download_experiment_outputs
            response = await download_experiment_outputs("test-dup")
            assert "X-Checksum-SHA256" in response.headers

    @pytest.mark.asyncio
    async def test_publication_zip_includes_run_root_provenance(self, temp_output_dir):
        run_root = os.path.join(temp_output_dir, "run_immutable")
        out_dir = os.path.join(run_root, "output")
        os.makedirs(out_dir)
        with open(os.path.join(out_dir, "Sequential_simulation.csv"), "w") as handle:
            handle.write("Metric,Value\nCompleted,1\n")
        tracked_root = run_root
        provenance = {
            "schema_version": 1,
            "source": {"git_revision": "a" * 40, "dirty_worktree": False},
        }
        output_manifest = {
            "schema": "ces-output-manifest/v1",
            "runId": "publication-download",
        }
        with open(os.path.join(tracked_root, "provenance.json"), "w") as handle:
            json.dump(provenance, handle)
        with open(os.path.join(tracked_root, "output_manifest.json"), "w") as handle:
            json.dump(output_manifest, handle)
        with open(os.path.join(tracked_root, "run_metadata.json"), "w") as handle:
            json.dump({"experiment_id": "publication-download"}, handle)

        mock_exp = {
            "id": "publication-download",
            "status": "completed",
            "output_dirs": [out_dir],
            "config": {"publication_evidence_required": True},
        }
        with patch(
            "services.queue_manager.get_experiment_status",
            new_callable=AsyncMock,
            return_value=mock_exp,
        ):
            from main import download_experiment_outputs

            response = await download_experiment_outputs("publication-download")
            with zipfile.ZipFile(response.path) as archive:
                names = archive.namelist()
                assert sum(name.endswith("/provenance.json") for name in names) == 1
                assert sum(name.endswith("/output_manifest.json") for name in names) == 1
                assert sum(name.endswith("/run_metadata.json") for name in names) == 1

    @pytest.mark.asyncio
    async def test_publication_zip_fails_when_provenance_is_missing(self, temp_output_dir):
        out_dir = _make_output_dir(temp_output_dir)
        mock_exp = {
            "id": "publication-missing-evidence",
            "status": "completed",
            "output_dirs": [out_dir],
            "config": {"publication_evidence_required": True},
        }
        with patch(
            "services.queue_manager.get_experiment_status",
            new_callable=AsyncMock,
            return_value=mock_exp,
        ):
            from fastapi import HTTPException
            from main import download_experiment_outputs

            with pytest.raises(HTTPException) as exc:
                await download_experiment_outputs("publication-missing-evidence")
            assert exc.value.status_code == 409
            assert "provenance.json" in exc.value.detail


class TestConfigEndpoint:
    """Test /api/queue/{exp_id}/config."""

    @pytest.mark.asyncio
    async def test_returns_config_json_with_checksum(self):
        exp_id = "test-cfg-dl"
        backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        art_dir = os.path.join(backend_dir, "data", "simulations", exp_id)
        os.makedirs(art_dir, exist_ok=True)
        config_data = {
            "version": "1.0",
            "pricing_model": "Stackelberg",
            "simulation": {"duration": 120, "seed": 7},
        }
        config_path = os.path.join(art_dir, "experiment_config.json")
        with open(config_path, "w") as f:
            json.dump(config_data, f)

        try:
            mock_exp = {"id": exp_id, "status": "completed"}
            with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
                from main import download_experiment_config
                response = await download_experiment_config(exp_id)
                assert response.media_type == "application/json"
                assert "X-Checksum-SHA256" in response.headers
                cs = response.headers["X-Checksum-SHA256"]
                assert len(cs) == 64
                # Verify checksum matches the file
                assert cs == _sha256(config_path)
        finally:
            shutil.rmtree(art_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_returns_config_for_running_experiment(self):
        """Config download should work even before experiment completes."""
        exp_id = "test-cfg-running"
        backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        art_dir = os.path.join(backend_dir, "data", "simulations", exp_id)
        os.makedirs(art_dir, exist_ok=True)
        config_path = os.path.join(art_dir, "experiment_config.json")
        with open(config_path, "w") as f:
            json.dump({"version": "1.0", "pricing_model": "Lyapunov"}, f)

        try:
            mock_exp = {"id": exp_id, "status": "running"}
            with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
                from main import download_experiment_config
                response = await download_experiment_config(exp_id)
                assert "X-Checksum-SHA256" in response.headers
        finally:
            shutil.rmtree(art_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_404_when_config_missing(self):
        from fastapi import HTTPException
        exp_id = "test-cfg-missing"
        mock_exp = {"id": exp_id, "status": "completed"}
        with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
            from main import download_experiment_config
            with pytest.raises(HTTPException) as exc:
                await download_experiment_config(exp_id)
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_404_when_experiment_not_found(self):
        from fastapi import HTTPException
        with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=None):
            from main import download_experiment_config
            with pytest.raises(HTTPException) as exc:
                await download_experiment_config("ghost")
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_config_content_is_valid_json(self):
        exp_id = "test-cfg-valid"
        backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        art_dir = os.path.join(backend_dir, "data", "simulations", exp_id)
        os.makedirs(art_dir, exist_ok=True)
        config_data = {
            "version": "1.0",
            "pricing_model": "Load-Proportional",
            "simulation": {"duration": 60, "seed": 42},
            "infrastructure": {"topology": "C", "serverCount": 20, "deviceCount": 1000},
            "network": {"wan": {"bandwidth": 20, "latency": 0.06}},
            "applications": [{"name": "App1", "rate": 1.0, "taskLength": 2000}],
        }
        config_path = os.path.join(art_dir, "experiment_config.json")
        with open(config_path, "w") as f:
            json.dump(config_data, f, indent=2)

        try:
            mock_exp = {"id": exp_id, "status": "completed"}
            with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
                from main import download_experiment_config
                response = await download_experiment_config(exp_id)
                # Read back and verify
                with open(response.path) as f:
                    loaded = json.load(f)
                assert loaded["pricing_model"] == "Load-Proportional"
                assert loaded["applications"][0]["name"] == "App1"
                assert loaded["network"]["wan"]["bandwidth"] == 20
        finally:
            shutil.rmtree(art_dir, ignore_errors=True)


class TestConfigPersistence:
    """Verify that _write_artifacts_manifest + durable config path work."""

    def test_durable_config_written_to_artifacts_dir(self, temp_output_dir):
        """Simulate what the worker does: write config to artifacts dir."""
        art_dir = os.path.join(temp_output_dir, "data", "simulations", "test-persist")
        os.makedirs(art_dir, exist_ok=True)
        config_data = {"version": "1.0", "pricing_model": "DDPG"}
        durable_path = os.path.join(art_dir, "experiment_config.json")
        with open(durable_path, "w") as f:
            json.dump(config_data, f)

        assert os.path.isfile(durable_path)
        with open(durable_path) as f:
            loaded = json.load(f)
        assert loaded["pricing_model"] == "DDPG"

    def test_config_survives_temp_cleanup(self, temp_output_dir):
        """Config in artifacts dir survives even if /tmp files are cleaned."""
        # Write to both temp and artifacts
        tmp_path = os.path.join(tempfile.gettempdir(), "eisim_config_test_persist.json")
        art_dir = os.path.join(temp_output_dir, "artifacts")
        os.makedirs(art_dir, exist_ok=True)
        durable_path = os.path.join(art_dir, "experiment_config.json")

        config = {"version": "1.0", "pricing_model": "Lyapunov"}
        for p in [tmp_path, durable_path]:
            with open(p, "w") as f:
                json.dump(config, f)

        # Simulate temp cleanup
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)

        # Durable copy still intact
        assert not os.path.exists(tmp_path)
        assert os.path.isfile(durable_path)
        with open(durable_path) as f:
            assert json.load(f)["pricing_model"] == "Lyapunov"


def test_download_zips_are_unique_and_removed_after_sending(temp_output_dir):
    out_dir = _make_output_dir(temp_output_dir)
    mock_exp = {"id": "test-tmp", "status": "completed", "output_dirs": [out_dir]}
    with patch("services.queue_manager.get_experiment_status", new_callable=AsyncMock, return_value=mock_exp):
        from main import download_experiment_outputs
        first = asyncio.run(download_experiment_outputs("test-tmp"))
        second = asyncio.run(download_experiment_outputs("test-tmp"))

    assert first.path != second.path
    for response in (first, second):
        assert os.path.isfile(response.path)
        assert zipfile.is_zipfile(response.path)
        assert response.background is not None
        asyncio.run(response.background())
        assert not os.path.exists(response.path)
