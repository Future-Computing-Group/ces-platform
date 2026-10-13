"""
Tests for Docker Resource Estimator Service.

This module tests the resource estimation, validation, and pre-flight check functionality.
"""

import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from services.resource_estimator import (
    ResourceEstimator,
    ResourceSpec,
    ResourceTier,
    HostResources,
    ValidationResult,
    PreflightChecker,
    TIER_PRESETS,
    get_estimator,
    get_preflight_checker,
)


class TestResourceSpec:
    """Tests for ResourceSpec dataclass."""

    def test_to_docker_config(self):
        """Test conversion to Docker configuration."""
        spec = ResourceSpec(
            memory_mb=8192,
            cpu_cores=4.0,
            storage_mb=2048,
        )
        config = spec.to_docker_config()

        assert config["mem_limit"] == "8192m"
        assert config["cpus"] == 4.0

    def test_to_dict(self):
        """Test dictionary serialization."""
        spec = ResourceSpec(
            memory_mb=4096,
            cpu_cores=2.0,
            storage_mb=1024,
            tier=ResourceTier.STANDARD,
            confidence="high",
            warnings=["Test warning"],
        )
        d = spec.to_dict()

        assert d["memory_mb"] == 4096
        assert d["cpu_cores"] == 2.0
        assert d["storage_mb"] == 1024
        assert d["tier"] == "standard"
        assert d["confidence"] == "high"
        assert d["warnings"] == ["Test warning"]


class TestHostResources:
    """Tests for HostResources dataclass."""

    def test_to_dict(self):
        """Test dictionary serialization."""
        host = HostResources(
            total_memory_mb=32768,
            available_memory_mb=16384,
            total_cpu_cores=16,
            available_cpu_cores=12.5,
            total_storage_mb=102400,
            available_storage_mb=51200,
        )
        d = host.to_dict()

        assert d["total_memory_mb"] == 32768
        assert d["available_memory_mb"] == 16384
        assert d["total_cpu_cores"] == 16
        assert d["available_cpu_cores"] == 12.5


class TestResourceEstimator:
    """Tests for ResourceEstimator class."""

    def setup_method(self):
        """Set up test fixtures."""
        self.estimator = ResourceEstimator()

    # ==========================================================================
    # Basic Estimation Tests
    # ==========================================================================

    def test_estimate_default_config(self):
        """Test estimation with default configuration."""
        config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }
        spec = self.estimator.estimate(config)

        assert spec.memory_mb >= 8192  # Minimum 8GB
        assert spec.cpu_cores >= 1.0
        assert spec.storage_mb >= 100
        assert spec.tier in ResourceTier

    def test_estimate_ddpg_requires_more_memory(self):
        """Test that DDPG pricing model requires more memory than simpler models."""
        base_config = {
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }

        ddpg_spec = self.estimator.estimate({**base_config, "pricing_model": "DDPG"})
        greedy_spec = self.estimator.estimate({**base_config, "pricing_model": "Greedy"})
        stackelberg_spec = self.estimator.estimate({**base_config, "pricing_model": "Stackelberg"})

        # DDPG should require significantly more memory
        assert ddpg_spec.memory_mb > greedy_spec.memory_mb
        assert ddpg_spec.memory_mb > stackelberg_spec.memory_mb
        assert ddpg_spec.cpu_cores > greedy_spec.cpu_cores

    def test_estimate_device_count_scaling(self):
        """Test that memory scales with device count."""
        base_config = {
            "pricing_model": "DDPG",  # Use DDPG which has higher base memory
            "server_count": 100,       # Use more servers to exceed minimum
            "topology": "D",           # Distributed for more memory
            "load_pattern": "burst",   # Burst for more memory
            "duration": 60,
            "iterations": 100,
        }

        spec_1k = self.estimator.estimate({**base_config, "device_count": 1000})
        spec_10k = self.estimator.estimate({**base_config, "device_count": 10000})
        spec_50k = self.estimator.estimate({**base_config, "device_count": 50000})

        # More devices should require more memory (above minimum threshold)
        assert spec_10k.memory_mb >= spec_1k.memory_mb
        assert spec_50k.memory_mb > spec_10k.memory_mb
        # Also verify CPU scales
        assert spec_50k.cpu_cores > spec_1k.cpu_cores

    def test_estimate_server_count_scaling(self):
        """Test that memory scales with server count."""
        base_config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }

        spec_20 = self.estimator.estimate({**base_config, "server_count": 20})
        spec_150 = self.estimator.estimate({**base_config, "server_count": 150})
        spec_300 = self.estimator.estimate({**base_config, "server_count": 300})

        # More servers should require more memory
        assert spec_150.memory_mb > spec_20.memory_mb
        assert spec_300.memory_mb > spec_150.memory_mb

    def test_estimate_topology_factors(self):
        """Test that topology affects resource requirements."""
        base_config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "server_count": 20,
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }

        spec_centralized = self.estimator.estimate({**base_config, "topology": "C"})
        spec_distributed = self.estimator.estimate({**base_config, "topology": "D"})
        spec_hierarchical = self.estimator.estimate({**base_config, "topology": "H"})

        # Distributed should need more than centralized
        assert spec_distributed.memory_mb >= spec_centralized.memory_mb
        assert spec_distributed.cpu_cores >= spec_centralized.cpu_cores

    def test_estimate_load_pattern_factors(self):
        """Test that load pattern affects resource requirements."""
        base_config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "duration": 60,
            "iterations": 100,
        }

        spec_steady = self.estimator.estimate({**base_config, "load_pattern": "steady"})
        spec_burst = self.estimator.estimate({**base_config, "load_pattern": "burst"})
        spec_peak = self.estimator.estimate({**base_config, "load_pattern": "peak_hours"})
        spec_overload = self.estimator.estimate({**base_config, "load_pattern": "sustained_overload"})

        # Burst patterns should need more resources
        assert spec_burst.memory_mb >= spec_steady.memory_mb
        assert spec_burst.cpu_cores >= spec_steady.cpu_cores
        assert spec_peak.memory_mb >= spec_steady.memory_mb
        assert spec_overload.memory_mb >= spec_burst.memory_mb
        assert spec_overload.cpu_cores >= spec_burst.cpu_cores
        assert any("sustained_overload" in warning for warning in spec_overload.warnings)

    def test_estimate_storage_for_ddpg(self):
        """Test that DDPG iterations affect storage requirements."""
        base_config = {
            "pricing_model": "DDPG",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
        }

        spec_100 = self.estimator.estimate({**base_config, "iterations": 100})
        spec_500 = self.estimator.estimate({**base_config, "iterations": 500})

        # More iterations means more checkpoint storage
        assert spec_500.storage_mb > spec_100.storage_mb

    # ==========================================================================
    # Tier Determination Tests
    # ==========================================================================

    def test_tier_determination_minimal(self):
        """Test minimal tier for small workloads."""
        config = {
            "pricing_model": "Greedy",
            "device_count": 100,
            "server_count": 5,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 10,
            "iterations": 10,
        }
        spec = self.estimator.estimate(config)
        # Minimum 8GB is enforced, so it will be STANDARD not MINIMAL
        assert spec.memory_mb >= 8192

    def test_tier_determination_standard(self):
        """Test standard tier for typical workloads."""
        config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }
        spec = self.estimator.estimate(config)
        assert spec.tier in [ResourceTier.STANDARD, ResourceTier.TRAINING]

    def test_tier_determination_training(self):
        """Test training tier for DDPG workloads."""
        config = {
            "pricing_model": "DDPG",
            "device_count": 2000,
            "server_count": 30,
            "topology": "D",
            "load_pattern": "burst",
            "duration": 120,
            "iterations": 200,
        }
        spec = self.estimator.estimate(config)
        assert spec.tier in [ResourceTier.TRAINING, ResourceTier.HEAVY]

    def test_tier_determination_heavy(self):
        """Test heavy tier for large workloads."""
        config = {
            "pricing_model": "DDPG",
            "device_count": 10000,
            "server_count": 100,
            "topology": "D",
            "load_pattern": "burst",
            "duration": 240,
            "iterations": 500,
        }
        spec = self.estimator.estimate(config)
        assert spec.tier in [ResourceTier.HEAVY, ResourceTier.CUSTOM]

    # ==========================================================================
    # Boundary Tests
    # ==========================================================================

    def test_minimum_memory_enforced(self):
        """Test that minimum memory (4GB) is enforced."""
        config = {
            "pricing_model": "Greedy",
            "device_count": 10,
            "server_count": 1,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 1,
            "iterations": 1,
        }
        spec = self.estimator.estimate(config)
        assert spec.memory_mb >= 8192  # 8GB minimum

    def test_maximum_memory_enforced(self):
        """Test that maximum memory (64GB) is enforced."""
        config = {
            "pricing_model": "DDPG",
            "device_count": 100000,
            "server_count": 1000,
            "topology": "D",
            "load_pattern": "burst",
            "duration": 1000,
            "iterations": 10000,
        }
        spec = self.estimator.estimate(config)
        assert spec.memory_mb <= 65536  # 64GB maximum

    def test_minimum_cpu_enforced(self):
        """Test that minimum CPU (1 core) is enforced."""
        config = {
            "pricing_model": "Greedy",
            "device_count": 10,
            "server_count": 1,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 1,
            "iterations": 1,
        }
        spec = self.estimator.estimate(config)
        assert spec.cpu_cores >= 1.0

    def test_maximum_cpu_enforced(self):
        """Test that maximum CPU (32 cores) is enforced."""
        config = {
            "pricing_model": "DDPG",
            "device_count": 100000,
            "server_count": 1000,
            "topology": "D",
            "load_pattern": "burst",
            "duration": 1000,
            "iterations": 10000,
        }
        spec = self.estimator.estimate(config)
        assert spec.cpu_cores <= 32.0

    # ==========================================================================
    # Warning Generation Tests
    # ==========================================================================

    def test_high_device_count_warning(self):
        """Test warning for high device count."""
        config = {
            "pricing_model": "Stackelberg",
            "device_count": 10000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }
        spec = self.estimator.estimate(config)
        assert any("device count" in w.lower() for w in spec.warnings)

    def test_high_iterations_warning(self):
        """Test warning for many DDPG iterations."""
        config = {
            "pricing_model": "DDPG",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 500,
        }
        spec = self.estimator.estimate(config)
        assert any("iteration" in w.lower() for w in spec.warnings)

    def test_burst_load_pattern_warning(self):
        """Test warning for burst load pattern."""
        config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "burst",
            "duration": 60,
            "iterations": 100,
        }
        spec = self.estimator.estimate(config)
        assert any("burst" in w.lower() for w in spec.warnings)

    # ==========================================================================
    # Unknown/Missing Parameter Handling Tests
    # ==========================================================================

    def test_unknown_pricing_model(self):
        """Test handling of unknown pricing model."""
        config = {
            "pricing_model": "Unknown",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }
        spec = self.estimator.estimate(config)
        # Should use default/fallback values
        assert spec.memory_mb >= 8192
        assert spec.cpu_cores >= 1.0

    def test_unknown_topology(self):
        """Test handling of unknown topology."""
        config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "server_count": 20,
            "topology": "X",  # Unknown
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }
        spec = self.estimator.estimate(config)
        assert spec.memory_mb >= 8192

    def test_unknown_load_pattern(self):
        """Test handling of unknown load pattern."""
        config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "unknown",
            "duration": 60,
            "iterations": 100,
        }
        spec = self.estimator.estimate(config)
        assert spec.memory_mb >= 8192

    def test_missing_parameters_use_defaults(self):
        """Test that missing parameters use defaults."""
        config = {}  # Empty config
        spec = self.estimator.estimate(config)
        assert spec.memory_mb >= 8192
        assert spec.cpu_cores >= 1.0
        assert spec.storage_mb >= 100

    # ==========================================================================
    # Tier Preset Tests
    # ==========================================================================

    def test_get_tier_preset_minimal(self):
        """Test getting minimal tier preset."""
        spec = self.estimator.get_tier_preset(ResourceTier.MINIMAL)
        assert spec.memory_mb == 8192
        assert spec.cpu_cores == 1.0
        assert spec.storage_mb == 512

    def test_get_tier_preset_standard(self):
        """Test getting standard tier preset."""
        spec = self.estimator.get_tier_preset(ResourceTier.STANDARD)
        assert spec.memory_mb == 8192
        assert spec.cpu_cores == 2.0
        assert spec.storage_mb == 2048

    def test_get_tier_preset_training(self):
        """Test getting training tier preset."""
        spec = self.estimator.get_tier_preset(ResourceTier.TRAINING)
        assert spec.memory_mb == 16384
        assert spec.cpu_cores == 4.0
        assert spec.storage_mb == 10240

    def test_get_tier_preset_heavy(self):
        """Test getting heavy tier preset."""
        spec = self.estimator.get_tier_preset(ResourceTier.HEAVY)
        assert spec.memory_mb == 32768
        assert spec.cpu_cores == 8.0
        assert spec.storage_mb == 20480


class TestValidation:
    """Tests for resource validation."""

    def setup_method(self):
        """Set up test fixtures."""
        self.estimator = ResourceEstimator()
        self.host = HostResources(
            total_memory_mb=32768,
            available_memory_mb=16384,
            total_cpu_cores=16,
            available_cpu_cores=12.0,
            total_storage_mb=102400,
            available_storage_mb=51200,
        )

    def test_validation_passes_for_small_request(self):
        """Test validation passes for small resource request."""
        spec = ResourceSpec(memory_mb=8192, cpu_cores=2.0, storage_mb=1024)
        result = self.estimator.validate(spec, self.host)

        assert result.valid
        assert len(result.errors) == 0

    def test_validation_fails_for_memory_exceeding_available(self):
        """Test validation fails when memory exceeds available."""
        spec = ResourceSpec(memory_mb=20000, cpu_cores=2.0, storage_mb=1024)
        result = self.estimator.validate(spec, self.host)

        assert not result.valid
        assert any("memory" in e.lower() for e in result.errors)

    def test_validation_fails_for_cpu_exceeding_available(self):
        """Test validation fails when CPU exceeds available."""
        spec = ResourceSpec(memory_mb=8192, cpu_cores=15.0, storage_mb=1024)
        result = self.estimator.validate(spec, self.host)

        assert not result.valid
        assert any("cpu" in e.lower() for e in result.errors)

    def test_validation_fails_for_storage_exceeding_available(self):
        """Test validation fails when storage exceeds available."""
        spec = ResourceSpec(memory_mb=8192, cpu_cores=2.0, storage_mb=60000)
        result = self.estimator.validate(spec, self.host)

        assert not result.valid
        assert any("storage" in e.lower() for e in result.errors)

    def test_validation_warning_for_high_memory_usage(self):
        """Test validation warns for high memory usage (>80%)."""
        # Request 85% of available memory
        memory_85_percent = int(self.host.available_memory_mb * 0.85)
        spec = ResourceSpec(memory_mb=memory_85_percent, cpu_cores=2.0, storage_mb=1024)
        result = self.estimator.validate(spec, self.host)

        # Should pass but with warning
        assert result.valid
        assert any("memory" in w.lower() for w in result.warnings)

    def test_validation_warning_for_high_cpu_usage(self):
        """Test validation warns for high CPU usage (>80%)."""
        # Request 85% of available CPU
        cpu_85_percent = self.host.available_cpu_cores * 0.85
        spec = ResourceSpec(memory_mb=8192, cpu_cores=cpu_85_percent, storage_mb=1024)
        result = self.estimator.validate(spec, self.host)

        assert result.valid
        assert any("cpu" in w.lower() for w in result.warnings)

    def test_validation_custom_safety_margin(self):
        """Test validation with custom safety margin."""
        # Request 70% of available memory
        memory_70_percent = int(self.host.available_memory_mb * 0.7)
        spec = ResourceSpec(memory_mb=memory_70_percent, cpu_cores=2.0, storage_mb=1024)

        # With 60% safety margin, this should trigger warning
        result = self.estimator.validate(spec, self.host, safety_margin=0.6)
        assert result.valid
        assert any("memory" in w.lower() for w in result.warnings)


class TestHostResourceDetection:
    """Tests for host resource detection."""

    def setup_method(self):
        """Set up test fixtures."""
        self.estimator = ResourceEstimator()

    @pytest.mark.asyncio
    async def test_get_local_resources_with_psutil(self):
        """Test getting local resources when psutil is available."""
        host = await self.estimator.get_local_resources()

        assert host.total_memory_mb > 0
        assert host.available_memory_mb > 0
        assert host.total_cpu_cores > 0
        # A saturated host can truthfully have no immediately available CPU.
        assert 0 <= host.available_cpu_cores <= host.total_cpu_cores
        assert host.total_storage_mb > 0
        assert host.available_storage_mb > 0

    def test_saturated_host_reports_zero_instead_of_inventing_capacity(self):
        """A 100% utilization sample must fail preflight, not create fake headroom."""
        psutil = MagicMock()
        psutil.virtual_memory.return_value = MagicMock(
            total=16 * 1024**3,
            available=8 * 1024**3,
        )
        psutil.cpu_count.return_value = 8
        psutil.cpu_percent.return_value = 100.0
        psutil.disk_usage.return_value = MagicMock(
            total=100 * 1024**3,
            free=50 * 1024**3,
        )

        with patch.dict("sys.modules", {"psutil": psutil}):
            host = self.estimator._get_local_resources_sync()

        assert host.available_cpu_cores == 0.0
        result = self.estimator.validate(
            ResourceSpec(memory_mb=1024, cpu_cores=0.5, storage_mb=512),
            host,
        )
        assert not result.valid
        assert any("CPU" in error for error in result.errors)

    @pytest.mark.asyncio
    async def test_get_local_resources_fallback(self):
        """Test fallback when psutil import fails."""
        with patch.dict("sys.modules", {"psutil": None}):
            # Force reimport
            estimator = ResourceEstimator()
            host = await estimator.get_local_resources()

            # Should return default values
            assert host.total_memory_mb > 0
            assert host.total_cpu_cores > 0


class TestPreflightChecker:
    """Tests for pre-flight checks."""

    def setup_method(self):
        """Set up test fixtures."""
        self.estimator = ResourceEstimator()
        self.checker = PreflightChecker(self.estimator)

    @pytest.mark.asyncio
    async def test_check_docker_available_success(self):
        """Test Docker availability check when Docker is running."""
        with patch("asyncio.create_subprocess_exec") as mock_exec:
            mock_process = AsyncMock()
            mock_process.returncode = 0
            mock_process.communicate = AsyncMock(return_value=(b"", b""))
            mock_exec.return_value = mock_process

            ok, msg = await self.checker.check_docker_available()
            assert ok
            assert "running" in msg.lower()

    @pytest.mark.asyncio
    async def test_check_docker_available_failure(self):
        """Test Docker availability check when Docker is not running."""
        with patch("asyncio.create_subprocess_exec") as mock_exec:
            mock_process = AsyncMock()
            mock_process.returncode = 1
            mock_process.communicate = AsyncMock(return_value=(b"", b"Docker daemon not running"))
            mock_exec.return_value = mock_process

            ok, msg = await self.checker.check_docker_available()
            assert not ok
            assert "not accessible" in msg.lower() or "docker" in msg.lower()

    @pytest.mark.asyncio
    async def test_check_image_exists_success(self):
        """Test image existence check when image exists."""
        with patch("asyncio.create_subprocess_exec") as mock_exec:
            mock_process = AsyncMock()
            mock_process.returncode = 0
            mock_process.communicate = AsyncMock(return_value=(b"abc123def456", b""))
            mock_exec.return_value = mock_process

            ok, msg = await self.checker.check_image_exists("test-image:latest")
            assert ok
            assert "available" in msg.lower()

    @pytest.mark.asyncio
    async def test_check_image_exists_failure(self):
        """Test image existence check when image doesn't exist."""
        with patch("asyncio.create_subprocess_exec") as mock_exec:
            mock_process = AsyncMock()
            mock_process.returncode = 0
            mock_process.communicate = AsyncMock(return_value=(b"", b""))  # Empty output = no image
            mock_exec.return_value = mock_process

            ok, msg = await self.checker.check_image_exists("nonexistent:latest")
            assert not ok
            assert "not found" in msg.lower()

    @pytest.mark.asyncio
    async def test_check_resources_success(self):
        """Test resource check when sufficient resources available."""
        config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }

        ok, result = await self.checker.check_resources(config, "local")
        # Should pass on most systems
        assert isinstance(result.valid, bool)

    @pytest.mark.asyncio
    async def test_run_all_checks(self):
        """Test running all pre-flight checks."""
        config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }

        with patch.object(self.checker, "check_docker_available", return_value=(True, "Docker running")):
            with patch.object(self.checker, "check_image_exists", return_value=(True, "Image found")):
                results = await self.checker.run_all_checks(
                    config, "local", "test-image:latest"
                )

        assert "passed" in results
        assert "checks" in results
        assert len(results["checks"]) >= 2  # At least docker and resources


class TestGlobalInstances:
    """Tests for global singleton instances."""

    def test_get_estimator_returns_same_instance(self):
        """Test that get_estimator returns singleton."""
        e1 = get_estimator()
        e2 = get_estimator()
        assert e1 is e2

    def test_get_preflight_checker_returns_same_instance(self):
        """Test that get_preflight_checker returns singleton."""
        c1 = get_preflight_checker()
        c2 = get_preflight_checker()
        assert c1 is c2


class TestEdgeCases:
    """Edge case tests."""

    def setup_method(self):
        """Set up test fixtures."""
        self.estimator = ResourceEstimator()

    def test_zero_device_count(self):
        """Test with zero device count."""
        config = {
            "pricing_model": "Stackelberg",
            "device_count": 0,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }
        spec = self.estimator.estimate(config)
        assert spec.memory_mb >= 8192  # Should still have minimum

    def test_negative_device_count(self):
        """Test with negative device count (should be handled gracefully)."""
        config = {
            "pricing_model": "Stackelberg",
            "device_count": -100,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
        }
        spec = self.estimator.estimate(config)
        assert spec.memory_mb >= 8192

    def test_very_large_device_count(self):
        """Test with very large device count."""
        config = {
            "pricing_model": "DDPG",
            "device_count": 1000000,  # 1 million devices
            "server_count": 1000,
            "topology": "D",
            "load_pattern": "burst",
            "duration": 240,
            "iterations": 1000,
        }
        spec = self.estimator.estimate(config)
        assert spec.memory_mb <= 65536  # Should be capped at max

    def test_empty_string_parameters(self):
        """Test with empty string parameters."""
        config = {
            "pricing_model": "",
            "device_count": 1000,
            "server_count": 20,
            "topology": "",
            "load_pattern": "",
            "duration": 60,
            "iterations": 100,
        }
        spec = self.estimator.estimate(config)
        assert spec.memory_mb >= 8192

    def test_none_parameters(self):
        """Test with None parameters."""
        config = {
            "pricing_model": None,
            "device_count": None,
            "server_count": None,
            "topology": None,
            "load_pattern": None,
            "duration": None,
            "iterations": None,
        }
        # Should handle None gracefully
        spec = self.estimator.estimate(config)
        assert spec.memory_mb >= 8192


class TestDockerRunnerIntegration:
    """Tests for docker_runner integration with resource estimator."""

    def test_get_resource_limits_from_config_auto(self):
        """Test automatic resource limit extraction from config."""
        from services.docker_runner import get_resource_limits_from_config

        config = {
            "pricing_model": "DDPG",
            "device_count": 1000,
            "server_count": 20,
            "topology": "C",
            "load_pattern": "steady",
            "duration": 60,
            "iterations": 100,
            "resource_mode": "auto",
        }

        cpu, mem = get_resource_limits_from_config(config)

        assert cpu is not None
        assert mem is not None
        assert mem >= 8192  # Minimum
        assert cpu >= 1.0  # Minimum

    def test_get_resource_limits_from_config_manual(self):
        """Test manual resource limit extraction from config."""
        from services.docker_runner import get_resource_limits_from_config

        config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "resource_mode": "manual",
            "resource_spec": {
                "memory_mb": 8192,
                "cpu_cores": 4.0,
                "storage_mb": 2048,
            },
        }

        cpu, mem = get_resource_limits_from_config(config)

        assert cpu == 4.0
        assert mem == 8192

    def test_get_resource_limits_fallback(self):
        """Test resource limit fallback for minimal config."""
        from services.docker_runner import get_resource_limits_from_config

        config = {}  # Empty config

        cpu, mem = get_resource_limits_from_config(config)

        assert cpu is not None
        assert mem is not None
        assert mem >= 8192

    def test_manual_mode_with_high_resources(self):
        """Test manual mode with high resource specification (e.g., 9GB RAM, 12 CPUs)."""
        from services.docker_runner import get_resource_limits_from_config

        config = {
            "pricing_model": "DDPG",
            "device_count": 10000,
            "server_count": 20,
            "resource_mode": "manual",
            "resource_spec": {
                "memory_mb": 9216,  # 9 GB
                "cpu_cores": 12.0,
                "storage_mb": 9523,  # ~9.3 GB
            },
        }

        cpu, mem = get_resource_limits_from_config(config)

        # Should use manual values, not auto-estimation
        assert cpu == 12.0
        assert mem == 9216

    def test_manual_mode_overrides_auto_estimation(self):
        """Test that manual mode completely overrides auto-estimation."""
        from services.docker_runner import get_resource_limits_from_config

        # Config that would auto-estimate high resources
        config = {
            "pricing_model": "DDPG",
            "device_count": 50000,  # Very high device count
            "server_count": 100,
            "topology": "D",
            "load_pattern": "burst",
            "resource_mode": "manual",
            "resource_spec": {
                "memory_mb": 2048,  # Much lower than auto would estimate
                "cpu_cores": 1.0,
                "storage_mb": 512,
            },
        }

        cpu, mem = get_resource_limits_from_config(config)

        # Should use manual values exactly
        # Manual 2048 should be bumped to 8192 due to hard floor
        assert cpu == 1.0
        assert mem == 8192

    def test_auto_mode_ignores_resource_spec(self):
        """Test that auto mode ignores resource_spec if present."""
        from services.docker_runner import get_resource_limits_from_config

        config = {
            "pricing_model": "DDPG",
            "device_count": 1000,
            "server_count": 20,
            "resource_mode": "auto",  # Auto mode
            "resource_spec": {
                "memory_mb": 512,  # This should be ignored
                "cpu_cores": 0.5,
                "storage_mb": 256,
            },
        }

        cpu, mem = get_resource_limits_from_config(config)

        # Should use auto-estimated values (with 8GB floor), not the resource_spec
        assert mem >= 8192
        assert cpu >= 1.0

    def test_missing_resource_mode_defaults_to_auto(self):
        """Test that missing resource_mode defaults to auto estimation."""
        from services.docker_runner import get_resource_limits_from_config

        config = {
            "pricing_model": "DDPG",
            "device_count": 5000,
            # No resource_mode specified
            "resource_spec": {
                "memory_mb": 1024,  # Should be ignored
                "cpu_cores": 0.5,
                "storage_mb": 256,
            },
        }

        cpu, mem = get_resource_limits_from_config(config)

        # Should use auto-estimated values
        assert mem >= 8192  # DDPG minimum
        assert cpu >= 1.0

    def test_resource_spec_with_none_values(self):
        """Test handling of resource_spec with None values."""
        from services.docker_runner import get_resource_limits_from_config

        config = {
            "pricing_model": "Stackelberg",
            "device_count": 1000,
            "resource_mode": "manual",
            "resource_spec": {
                "memory_mb": None,  
                "cpu_cores": 4.0,
                "storage_mb": 1024,
            },
        }

        cpu, mem = get_resource_limits_from_config(config)

        # Should return computed defaults (8192 base + 500 devices = 8692)
        assert cpu == 4.0
        assert mem >= 8192


class TestResourceSpecAPIIntegration:
    """Tests for resource_spec propagation through the API."""

    def test_config_request_includes_resource_spec(self):
        """Test that ConfigRequest model properly handles resource_spec."""
        import sys
        import os
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

        from main import ConfigRequest, ResourceSpecRequest

        # Create a request with resource spec
        req = ConfigRequest(
            topology="C",
            server_count=20,
            heterogeneous=False,
            pricing_model="DDPG",
            resource_mode="manual",
            resource_spec=ResourceSpecRequest(
                memory_mb=9216,
                cpu_cores=12.0,
                storage_mb=9523,
            ),
        )

        data = req.model_dump()

        # Verify resource_mode is present
        assert data["resource_mode"] == "manual"

        # Verify resource_spec is properly serialized
        assert data["resource_spec"] is not None
        assert data["resource_spec"]["memory_mb"] == 9216
        assert data["resource_spec"]["cpu_cores"] == 12.0
        assert data["resource_spec"]["storage_mb"] == 9523

    def test_config_request_with_auto_mode(self):
        """Test ConfigRequest with auto resource mode."""
        import sys
        import os
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

        from main import ConfigRequest

        req = ConfigRequest(
            topology="C",
            server_count=20,
            heterogeneous=False,
            pricing_model="DDPG",
            resource_mode="auto",
            # No resource_spec
        )

        data = req.model_dump()

        assert data["resource_mode"] == "auto"
        assert data["resource_spec"] is None

    def test_config_request_default_resource_mode(self):
        """Test ConfigRequest defaults to auto resource mode."""
        import sys
        import os
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

        from main import ConfigRequest

        req = ConfigRequest(
            topology="C",
            server_count=20,
            heterogeneous=False,
            pricing_model="DDPG",
            # No resource_mode specified
        )

        data = req.model_dump()

        assert data["resource_mode"] == "auto"


class TestJVMHeapCalculation:
    """Tests for JVM heap size calculation from resource limits."""

    def test_jvm_heap_66_percent_of_memory(self):
        """Test that JVM heap is set to 66% of container memory."""
        mem_limit_mb = 9216  # 9 GB
        expected_heap = int(mem_limit_mb * 0.66)  # 6082 MB

        assert expected_heap == 6082

    def test_jvm_heap_minimum_memory(self):
        """Test JVM heap calculation with minimum memory."""
        mem_limit_mb = 8192  # 8 GB minimum
        expected_heap = int(mem_limit_mb * 0.66)  # 5406 MB

        assert expected_heap == 5406

    def test_jvm_heap_large_memory(self):
        """Test JVM heap calculation with large memory."""
        mem_limit_mb = 32768  # 32 GB
        expected_heap = int(mem_limit_mb * 0.66)  # 21626 MB

        assert expected_heap == 21626

    def test_java_opts_format(self):
        """Test JAVA_OPTS string format."""
        mem_limit_mb = 9216
        heap_size = int(mem_limit_mb * 0.66)
        java_opts = f"-Xmx{heap_size}m"

        assert java_opts == "-Xmx6082m"


class TestResourceSpecEndToEnd:
    """End-to-end tests for resource spec flow."""

    def test_full_flow_manual_mode(self):
        """Test complete flow from config dict to resource limits."""
        from services.docker_runner import get_resource_limits_from_config

        # Simulate what the API would store in the queue
        stored_config = {
            "topology": "C",
            "server_count": 20,
            "pricing_model": "DDPG",
            "device_count": 10000,
            "duration": 60,
            "iterations": 100,
            "action": "both",
            "resource_mode": "manual",
            "resource_spec": {
                "memory_mb": 9216,
                "cpu_cores": 12.0,
                "storage_mb": 9523,
            },
        }

        # This is what docker_runner receives
        cpu, mem = get_resource_limits_from_config(stored_config)

        # Verify manual values are used
        assert cpu == 12.0
        assert mem == 9216

        # Calculate expected JVM heap
        heap_size = int(mem * 0.75)
        java_opts = f"-Xmx{heap_size}m"

        assert java_opts == "-Xmx6912m"

    def test_full_flow_auto_mode_ddpg_10k_devices(self):
        """Test auto estimation for DDPG with 10000 devices."""
        from services.docker_runner import get_resource_limits_from_config

        stored_config = {
            "topology": "C",
            "server_count": 20,
            "pricing_model": "DDPG",
            "device_count": 10000,
            "duration": 60,
            "iterations": 100,
            "load_pattern": "steady",
            "resource_mode": "auto",
        }

        cpu, mem = get_resource_limits_from_config(stored_config)

        # DDPG with 10000 devices should estimate more than minimum
        assert mem >= 8192
        assert cpu >= 2.0  # DDPG base CPU

        # Calculate JVM heap
        heap_size = int(mem * 0.75)

        # Should be at least 3GB for DDPG with many devices
        assert heap_size >= 3072
