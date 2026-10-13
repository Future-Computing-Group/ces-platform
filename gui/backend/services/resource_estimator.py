"""
Docker Resource Estimator Service.

This module provides resource estimation for CES Docker containers based on
simulation configuration parameters. It supports auto-estimation and user overrides.
"""

from __future__ import annotations

import os
import asyncio
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from services.pricing_model import (
    DDPG,
    FIXED,
    STACKELBERG,
    LOAD_PROPORTIONAL,
    LYAPUNOV,
    canonicalize_pricing_model,
)
from services.subprocess_utils import communicate_with_timeout


class ResourceTier(str, Enum):
    """Pre-defined resource tiers for common use cases."""
    MINIMAL = "minimal"
    STANDARD = "standard"
    TRAINING = "training"
    HEAVY = "heavy"
    CUSTOM = "custom"


@dataclass
class ResourceSpec:
    """Specification for Docker container resources."""
    memory_mb: int
    cpu_cores: float
    storage_mb: int
    tier: ResourceTier = ResourceTier.CUSTOM
    confidence: str = "medium"  # low, medium, high
    warnings: List[str] = field(default_factory=list)

    def to_docker_config(self) -> Dict[str, Any]:
        """Convert to Docker SDK configuration parameters."""
        return {
            "mem_limit": f"{self.memory_mb}m",
            "cpus": self.cpu_cores,
            # Storage is handled via tmpfs or volume constraints
        }

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "memory_mb": self.memory_mb,
            "cpu_cores": self.cpu_cores,
            "storage_mb": self.storage_mb,
            "tier": self.tier.value,
            "confidence": self.confidence,
            "warnings": self.warnings,
        }


@dataclass
class HostResources:
    """Available resources on a host machine."""
    total_memory_mb: int
    available_memory_mb: int
    total_cpu_cores: int
    available_cpu_cores: float
    total_storage_mb: int
    available_storage_mb: int

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "total_memory_mb": self.total_memory_mb,
            "available_memory_mb": self.available_memory_mb,
            "total_cpu_cores": self.total_cpu_cores,
            "available_cpu_cores": self.available_cpu_cores,
            "total_storage_mb": self.total_storage_mb,
            "available_storage_mb": self.available_storage_mb,
        }


@dataclass
class ValidationResult:
    """Result of resource validation against host."""
    valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "valid": self.valid,
            "errors": self.errors,
            "warnings": self.warnings,
        }


# Resource tier presets
TIER_PRESETS: Dict[ResourceTier, ResourceSpec] = {
    ResourceTier.MINIMAL: ResourceSpec(
        memory_mb=8192,
        cpu_cores=1.0,
        storage_mb=512,
        tier=ResourceTier.MINIMAL,
        confidence="high",
    ),
    ResourceTier.STANDARD: ResourceSpec(
        memory_mb=8192,
        cpu_cores=2.0,
        storage_mb=2048,
        tier=ResourceTier.STANDARD,
        confidence="high",
    ),
    ResourceTier.TRAINING: ResourceSpec(
        memory_mb=16384,
        cpu_cores=4.0,
        storage_mb=10240,
        tier=ResourceTier.TRAINING,
        confidence="high",
    ),
    ResourceTier.HEAVY: ResourceSpec(
        memory_mb=32768,
        cpu_cores=8.0,
        storage_mb=20480,
        tier=ResourceTier.HEAVY,
        confidence="high",
    ),
}


class ResourceEstimator:
    """
    Estimates Docker container resources based on simulation configuration.

    The estimator uses a formula-based approach with the following factors:
    - Pricing model (DDPG requires more resources than simpler models)
    - Device count (linear scaling)
    - Server count (linear scaling)
    - Load pattern (burst patterns need buffer)
    - Topology (distributed needs more than centralized)
    - Duration (affects storage for logs)
    - Iterations (DDPG checkpoints)
    """

    # Base memory requirements per pricing model (in MB)
    BASE_MEMORY: Dict[str, int] = {
        DDPG: 8192,               # Neural networks need significant memory
        STACKELBERG: 4096,        # Game theory solver
        LYAPUNOV: 4096,           # Optimization based
        LOAD_PROPORTIONAL: 2048,  # Simple heuristic
        FIXED: 2048,              # Experimental control without model training
    }

    # Base CPU requirements per pricing model (in cores)
    BASE_CPU: Dict[str, float] = {
        DDPG: 2.0,
        STACKELBERG: 1.0,
        LYAPUNOV: 1.0,
        LOAD_PROPORTIONAL: 0.5,
        FIXED: 0.5,
    }

    # Topology multipliers
    TOPOLOGY_FACTORS: Dict[str, Dict[str, float]] = {
        "C": {"memory": 1.0, "cpu": 1.0},      # Centralized (baseline)
        "D": {"memory": 1.15, "cpu": 1.2},     # Distributed
        "H": {"memory": 1.08, "cpu": 1.1},     # Hierarchical
    }

    # Load pattern multipliers
    LOAD_PATTERN_FACTORS: Dict[str, Dict[str, float]] = {
        "steady": {"memory": 1.0, "cpu": 1.0},
        "ramp_up": {"memory": 1.1, "cpu": 1.1},
        "burst": {"memory": 1.25, "cpu": 1.35},
        "peak_hours": {"memory": 1.2, "cpu": 1.25},
        "sustained_overload": {"memory": 1.35, "cpu": 1.45},
    }

    # Minimum resources (baseline with 8GB RAM as default)
    MIN_MEMORY_MB = 8192
    MIN_CPU_CORES = 1.0
    MIN_STORAGE_MB = 512

    # Maximum resources (safety limits)
    MAX_MEMORY_MB = 65536  # 64 GB
    MAX_CPU_CORES = 32.0
    MAX_STORAGE_MB = 102400  # 100 GB

    def __init__(self) -> None:
        """Initialize the resource estimator."""
        pass

    def estimate(self, config: Dict[str, Any]) -> ResourceSpec:
        """
        Estimate resources needed for the given simulation configuration.

        Args:
            config: Simulation configuration dictionary containing:
                - pricing_model: str (DDPG, Stackelberg, Lyapunov, Load-Proportional)
                - device_count: int
                - server_count: int
                - topology: str (C, D, H)
                - load_pattern: str
                - duration: int (minutes)
                - iterations: int (for DDPG)

        Returns:
            ResourceSpec with estimated resources
        """
        pricing_model = canonicalize_pricing_model(config.get("pricing_model"), default=STACKELBERG) or STACKELBERG
        device_count = config.get("device_count") or 1000
        server_count = config.get("server_count") or 20
        topology = config.get("topology") or "C"
        load_pattern = config.get("load_pattern") or "steady"
        duration = config.get("duration") or 60
        iterations = config.get("iterations") or 100

        # Ensure numeric types
        device_count = int(device_count) if device_count else 1000
        server_count = int(server_count) if server_count else 20
        duration = int(duration) if duration else 60
        iterations = int(iterations) if iterations else 100

        warnings: List[str] = []

        # Calculate memory estimate
        memory_mb = self._estimate_memory(
            pricing_model, device_count, server_count, topology, load_pattern
        )

        # Calculate CPU estimate
        cpu_cores = self._estimate_cpu(
            pricing_model, device_count, topology, load_pattern
        )

        # Calculate storage estimate
        storage_mb = self._estimate_storage(
            pricing_model, duration, iterations
        )

        # Apply bounds
        memory_mb = max(self.MIN_MEMORY_MB, min(self.MAX_MEMORY_MB, memory_mb))
        cpu_cores = max(self.MIN_CPU_CORES, min(self.MAX_CPU_CORES, cpu_cores))
        storage_mb = max(self.MIN_STORAGE_MB, min(self.MAX_STORAGE_MB, storage_mb))

        # Determine tier
        tier = self._determine_tier(memory_mb, cpu_cores)

        if device_count > 5000:
            warnings.append(f"High device count ({device_count}) may require extended runtime")
        if pricing_model == DDPG and iterations > 200:
            warnings.append(f"Many DDPG iterations ({iterations}) will generate large checkpoints")
        if load_pattern in ("burst", "peak_hours", "sustained_overload"):
            warnings.append(f"'{load_pattern}' load pattern may cause resource spikes")

        # Confidence based on whether we have good heuristics
        confidence = "high" if pricing_model in self.BASE_MEMORY else "medium"

        return ResourceSpec(
            memory_mb=int(memory_mb),
            cpu_cores=round(cpu_cores, 1),
            storage_mb=int(storage_mb),
            tier=tier,
            confidence=confidence,
            warnings=warnings,
        )

    def _estimate_memory(
        self,
        pricing_model: str,
        device_count: int,
        server_count: int,
        topology: str,
        load_pattern: str,
    ) -> float:
        """Estimate memory requirements in MB."""
        # Base memory for pricing model
        base = self.BASE_MEMORY.get(pricing_model, 1024)

        # Add memory for devices (~10KB per device for state tracking)
        device_memory = device_count * 0.01  # 10 KB = 0.01 MB

        # Add memory for servers (~50MB per server for orchestration)
        server_memory = server_count * 50

        # Apply topology factor
        topo_factor = self.TOPOLOGY_FACTORS.get(topology, {"memory": 1.0})["memory"]

        # Apply load pattern factor
        load_factor = self.LOAD_PATTERN_FACTORS.get(load_pattern, {"memory": 1.0})["memory"]

        # Calculate total with 20% safety buffer
        total = (base + device_memory + server_memory) * topo_factor * load_factor
        return total * 1.2

    def _estimate_cpu(
        self,
        pricing_model: str,
        device_count: int,
        topology: str,
        load_pattern: str,
    ) -> float:
        """Estimate CPU requirements in cores."""
        # Base CPU for pricing model
        base = self.BASE_CPU.get(pricing_model, 1.0)

        # Scale with device count 
        device_cpu = (device_count / 5000) * 0.5

        # Apply topology factor
        topo_factor = self.TOPOLOGY_FACTORS.get(topology, {"cpu": 1.0})["cpu"]

        # Apply load pattern factor
        load_factor = self.LOAD_PATTERN_FACTORS.get(load_pattern, {"cpu": 1.0})["cpu"]

        return (base + device_cpu) * topo_factor * load_factor

    def _estimate_storage(
        self,
        pricing_model: str,
        duration: int,
        iterations: int,
    ) -> float:
        """Estimate storage requirements in MB."""
        # Base storage for logs (~0.5MB per minute)
        log_storage = duration * 0.5

        # Base storage (100MB)
        base = 100

        # DDPG checkpoint storage (~5MB per checkpoint/iteration)
        checkpoint_storage = 0
        if pricing_model == DDPG:
            checkpoint_storage = iterations * 5

        return base + log_storage + checkpoint_storage

    def _determine_tier(self, memory_mb: int, cpu_cores: float) -> ResourceTier:
        """Determine the closest resource tier based on requirements."""
        if memory_mb <= 8192 and cpu_cores <= 2.0:
            return ResourceTier.STANDARD
        elif memory_mb <= 16384 and cpu_cores <= 4.0:
            return ResourceTier.TRAINING
        elif memory_mb <= 32768 and cpu_cores <= 8.0:
            return ResourceTier.HEAVY
        else:
            return ResourceTier.CUSTOM

    def get_tier_preset(self, tier: ResourceTier) -> ResourceSpec:
        """Get the preset resources for a tier."""
        if tier in TIER_PRESETS:
            return TIER_PRESETS[tier]
        return TIER_PRESETS[ResourceTier.STANDARD]

    async def get_local_resources(self) -> HostResources:
        """Get available resources on the local machine."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_local_resources_sync)

    def _get_local_resources_sync(self) -> HostResources:
        """Synchronous helper to get local machine resources."""
        try:
            import psutil

            # Memory info
            mem = psutil.virtual_memory()
            total_memory_mb = int(mem.total / (1024 * 1024))
            available_memory_mb = int(mem.available / (1024 * 1024))

            # CPU info
            total_cpu_cores = psutil.cpu_count(logical=True) or 1
            # Estimate available CPU based on current usage
            cpu_percent = psutil.cpu_percent(interval=0.1)
            available_cpu_cores = total_cpu_cores * (1 - cpu_percent / 100)

            # Disk info (check the Docker data root or / by default)
            docker_root = os.getenv("DOCKER_DATA_ROOT", "/")
            disk = psutil.disk_usage(docker_root)
            total_storage_mb = int(disk.total / (1024 * 1024))
            available_storage_mb = int(disk.free / (1024 * 1024))

            return HostResources(
                total_memory_mb=total_memory_mb,
                available_memory_mb=available_memory_mb,
                total_cpu_cores=total_cpu_cores,
                available_cpu_cores=round(available_cpu_cores, 1),
                total_storage_mb=total_storage_mb,
                available_storage_mb=available_storage_mb,
            )
        except ImportError:
            return HostResources(
                total_memory_mb=16384,
                available_memory_mb=8192,
                total_cpu_cores=os.cpu_count() or 4,
                available_cpu_cores=float(os.cpu_count() or 4),
                total_storage_mb=102400,
                available_storage_mb=51200,
            )
        except Exception as e:
            print(f"Error getting local resources: {e}")
            return HostResources(
                total_memory_mb=16384,
                available_memory_mb=8192,
                total_cpu_cores=os.cpu_count() or 4,
                available_cpu_cores=float(os.cpu_count() or 4),
                total_storage_mb=102400,
                available_storage_mb=51200,
            )

    async def get_remote_resources(
        self, target_host: str, target_user: str, ssh_key_path: Optional[str] = None,
        bastion_host: Optional[str] = None, bastion_user: Optional[str] = None,
        bastion_port: int = 22, use_ssh_config: bool = False,
    ) -> HostResources:
        """
        Get available resources on a remote machine via SSH.

        Args:
            target_host: Remote host to query
            target_user: SSH username
            ssh_key_path: Path to SSH private key
            bastion_host: Jump host (if needed)
            bastion_user: Jump host username
            bastion_port: Jump host port
            use_ssh_config: Use SSH config file for host alias

        Returns:
            HostResources with remote machine info
        """
        probe_cmd = (
            "echo MEM_KB=$(awk '/MemTotal/ {print $2}' /proc/meminfo 2>/dev/null || echo 0);"
            "echo MEM_AVAIL_KB=$(awk '/MemAvailable/ {print $2}' /proc/meminfo 2>/dev/null || echo 0);"
            "echo CPU_CORES=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN || echo 4);"
            "echo DISK_TOTAL=$(df -k /var/lib/docker 2>/dev/null | tail -1 | awk '{print $2}' || echo 0);"
            "echo DISK_AVAIL=$(df -k /var/lib/docker 2>/dev/null | tail -1 | awk '{print $4}' || echo 0)"
        )

        if use_ssh_config:
            ssh_cmd = [
                "ssh",
                "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=10",
                target_host,
                probe_cmd,
            ]
        else:
            ssh_cmd = [
                "ssh",
                "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=10",
            ]
            if ssh_key_path:
                ssh_cmd.extend(["-i", os.path.expanduser(ssh_key_path)])
            if bastion_host and bastion_user:
                jump = f"{bastion_user}@{bastion_host}:{bastion_port}"
                ssh_cmd.extend(["-J", jump])
            ssh_cmd.extend([f"{target_user}@{target_host}", probe_cmd])

        try:
            proc = await asyncio.create_subprocess_exec(
                *ssh_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await communicate_with_timeout(proc, timeout=30.0)

            if proc.returncode != 0:
                raise RuntimeError(f"SSH probe failed: {stderr.decode()}")

            # Parse output
            output = stdout.decode()
            parsed = {}
            for line in output.splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    try:
                        parsed[key.strip()] = int(value.strip())
                    except ValueError:
                        parsed[key.strip()] = 0

            total_memory_mb = parsed.get("MEM_KB", 0) // 1024
            available_memory_mb = parsed.get("MEM_AVAIL_KB", 0) // 1024
            total_cpu_cores = parsed.get("CPU_CORES", 4)
            total_storage_mb = parsed.get("DISK_TOTAL", 0) // 1024
            available_storage_mb = parsed.get("DISK_AVAIL", 0) // 1024

            return HostResources(
                total_memory_mb=total_memory_mb,
                available_memory_mb=available_memory_mb,
                total_cpu_cores=total_cpu_cores,
                available_cpu_cores=float(total_cpu_cores),  # Can't easily get CPU usage remotely
                total_storage_mb=total_storage_mb,
                available_storage_mb=available_storage_mb,
            )

        except asyncio.TimeoutError:
            raise RuntimeError("SSH probe timed out")
        except Exception as e:
            raise RuntimeError(f"Failed to get remote resources: {e}")

    def validate(
        self,
        spec: ResourceSpec,
        host: HostResources,
        safety_margin: float = 0.8,
    ) -> ValidationResult:
        """
        Validate that requested resources are available on the host.

        Args:
            spec: Requested resource specification
            host: Available host resources
            safety_margin: Fraction of resources to consider safe (default 80%)

        Returns:
            ValidationResult with errors and warnings
        """
        errors: List[str] = []
        warnings: List[str] = []

        safe_memory = int(host.available_memory_mb * safety_margin)
        safe_cpu = host.available_cpu_cores * safety_margin
        safe_storage = int(host.available_storage_mb * safety_margin)

        # Check memory
        if spec.memory_mb > host.available_memory_mb:
            errors.append(
                f"Requested memory ({spec.memory_mb}MB) exceeds available ({host.available_memory_mb}MB)"
            )
        elif spec.memory_mb > safe_memory:
            usage_pct = (spec.memory_mb / host.available_memory_mb) * 100
            warnings.append(
                f"Memory usage will be {usage_pct:.0f}% of available ({spec.memory_mb}MB / {host.available_memory_mb}MB)"
            )

        # Check CPU
        if spec.cpu_cores > host.available_cpu_cores:
            errors.append(
                f"Requested CPU ({spec.cpu_cores} cores) exceeds available ({host.available_cpu_cores} cores)"
            )
        elif spec.cpu_cores > safe_cpu:
            usage_pct = (spec.cpu_cores / host.available_cpu_cores) * 100
            warnings.append(
                f"CPU usage will be {usage_pct:.0f}% of available ({spec.cpu_cores} / {host.available_cpu_cores} cores)"
            )

        # Check storage
        if spec.storage_mb > host.available_storage_mb:
            errors.append(
                f"Requested storage ({spec.storage_mb}MB) exceeds available ({host.available_storage_mb}MB)"
            )
        elif spec.storage_mb > safe_storage:
            usage_pct = (spec.storage_mb / host.available_storage_mb) * 100
            warnings.append(
                f"Storage usage will be {usage_pct:.0f}% of available ({spec.storage_mb}MB / {host.available_storage_mb}MB)"
            )

        return ValidationResult(
            valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
        )


class PreflightChecker:
    """
    Pre-flight checks before starting a simulation.

    Verifies that Docker is available and resources are sufficient.
    """

    def __init__(self, estimator: ResourceEstimator) -> None:
        self.estimator = estimator

    async def check_docker_available(self) -> Tuple[bool, str]:
        """Check if Docker daemon is running and accessible."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "docker", "info",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await communicate_with_timeout(proc, timeout=10.0)

            if proc.returncode == 0:
                return True, "Docker daemon is running"
            else:
                return False, f"Docker daemon not accessible: {stderr.decode().strip()}"
        except asyncio.TimeoutError:
            return False, "Docker daemon check timed out"
        except FileNotFoundError:
            return False, "Docker command not found"
        except Exception as e:
            return False, f"Docker check failed: {e}"

    async def check_image_exists(self, image_name: str) -> Tuple[bool, str]:
        """Check if the required Docker image exists locally."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "docker", "images", "-q", image_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await communicate_with_timeout(proc, timeout=10.0)

            if stdout.strip():
                return True, f"Image {image_name} is available"
            else:
                return False, f"Image {image_name} not found locally"
        except Exception as e:
            return False, f"Image check failed: {e}"

    async def check_resources(
        self,
        config: Dict[str, Any],
        target: str = "local",
    ) -> Tuple[bool, ValidationResult]:
        """
        Check if sufficient resources are available for the simulation.

        Args:
            config: Simulation configuration
            target: "local" or remote target identifier

        Returns:
            Tuple of (success, ValidationResult)
        """
        try:
            # Estimate required resources
            spec = self.estimator.estimate(config)

            # Get available resources
            if target == "local":
                host = await self.estimator.get_local_resources()
            else:
                # For remote, we'd need SSH details from config
                # For now, assume sufficient resources
                return True, ValidationResult(valid=True, warnings=["Remote resource check not implemented"])

            # Validate
            result = self.estimator.validate(spec, host)
            return result.valid, result

        except Exception as e:
            return False, ValidationResult(
                valid=False,
                errors=[f"Resource check failed: {e}"],
            )

    async def run_all_checks(
        self,
        config: Dict[str, Any],
        target: str = "local",
        image_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Run all pre-flight checks.

        Args:
            config: Simulation configuration
            target: Execution target
            image_name: Docker image to check (optional)

        Returns:
            Dictionary with check results
        """
        results: Dict[str, Any] = {
            "passed": True,
            "checks": [],
        }

        # Check Docker
        docker_ok, docker_msg = await self.check_docker_available()
        results["checks"].append({
            "name": "docker_daemon",
            "passed": docker_ok,
            "message": docker_msg,
        })
        if not docker_ok:
            results["passed"] = False

        # Check image if specified
        if image_name:
            image_ok, image_msg = await self.check_image_exists(image_name)
            results["checks"].append({
                "name": "docker_image",
                "passed": image_ok,
                "message": image_msg,
            })
            if not image_ok:
                results["passed"] = False

        # Check resources
        resource_ok, resource_result = await self.check_resources(config, target)
        results["checks"].append({
            "name": "resources",
            "passed": resource_ok,
            "message": "Sufficient resources available" if resource_ok else "Insufficient resources",
            "details": resource_result.to_dict(),
        })
        if not resource_ok:
            results["passed"] = False

        return results


# Global estimator instance
_estimator: Optional[ResourceEstimator] = None
_preflight_checker: Optional[PreflightChecker] = None


def get_estimator() -> ResourceEstimator:
    """Get the global resource estimator instance."""
    global _estimator
    if _estimator is None:
        _estimator = ResourceEstimator()
    return _estimator


def get_preflight_checker() -> PreflightChecker:
    """Get the global pre-flight checker instance."""
    global _preflight_checker
    if _preflight_checker is None:
        _preflight_checker = PreflightChecker(get_estimator())
    return _preflight_checker
