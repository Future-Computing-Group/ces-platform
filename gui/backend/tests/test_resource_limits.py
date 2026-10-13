import pytest
from services.docker_runner import get_resource_limits_from_config, MIN_MEMORY_MB, MIN_CPU

def test_resource_limits_auto_default():
    # Load-Proportional (default heuristic) with 1000 devices
    config = {
        "pricing_model": "Load-Proportional",
        "device_count": 1000,
        "resource_mode": "auto"
    }
    cpu, mem = get_resource_limits_from_config(config)
    
    # Base 2048 (Load-Proportional) + 10 (Devices) + 1000 (Servers) = 3058 * 1.2 = 3669
    # Clamped to 8192
    assert mem == 8192
    assert cpu == 1.0

def test_resource_limits_auto_ddpg():
    config = {
        "pricing_model": "DDPG",
        "device_count": 2000,
        "resource_mode": "auto"
    }
    cpu, mem = get_resource_limits_from_config(config)
    
    # Base 8192 (DDPG) + 20 (Devices) + 1000 (Servers) = 9212 * 1.2 = 11054
    assert mem == 11054
    assert cpu == round((2.0 + 0.2) * 1.0 * 1.0, 1) # 2.2

def test_resource_limits_manual_clamped():
    # User tries to set 2GB and 0.5 CPU
    config = {
        "resource_mode": "manual",
        "resource_spec": {
            "memory_mb": 2048,
            "cpu_cores": 0.5
        }
    }
    cpu, mem = get_resource_limits_from_config(config)
    
    # Must be clamped to 8GB floor
    assert mem == MIN_MEMORY_MB
    assert cpu == MIN_CPU

def test_resource_limits_manual_high():
    # User sets 32GB
    config = {
        "resource_mode": "manual",
        "resource_spec": {
            "memory_mb": 32768,
            "cpu_cores": 8.0
        }
    }
    cpu, mem = get_resource_limits_from_config(config)
    
    assert mem == 32768
    assert cpu == 8.0

def test_resource_limits_empty_config():
    # Should fallback to defaults
    cpu, mem = get_resource_limits_from_config({})
    assert mem >= MIN_MEMORY_MB
    assert cpu >= MIN_CPU
