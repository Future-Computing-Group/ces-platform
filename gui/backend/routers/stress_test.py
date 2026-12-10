"""
Stress Test API Router.

Provides endpoints for creating, monitoring, and analyzing stress tests.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

from services.stress_test_manager import (
    StressTestConfig,
    StressTestManager,
    LoadPattern,
    stress_test_manager,
    get_load_pattern_config,
)
from services.pricing_model import PUBLIC_PRICING_MODELS, canonicalize_pricing_model

router = APIRouter(prefix="/api/stress-test", tags=["stress-test"])


class StressTestCreateRequest(BaseModel):
    """Request model for creating a stress test."""
    name: str = Field(default="Stress Test", description="Name for the stress test")
    pricing_models: List[str] = Field(
        default=PUBLIC_PRICING_MODELS,
        description="Pricing models to test"
    )
    topologies: List[str] = Field(
        default=["C"],
        description="Topologies to test (C=Centralized, H=Hybrid, D=Decentralized)"
    )
    server_configs: List[str] = Field(
        default=["heterogeneous"],
        description="Server configurations (homogeneous, heterogeneous)"
    )
    server_counts: List[int] = Field(
        default=[20, 50, 100],
        description="Server counts to test"
    )
    device_counts: List[int] = Field(
        default=[1000],
        description="Device counts to test"
    )
    durations: List[int] = Field(
        default=[60],
        description="Simulation durations in minutes"
    )
    load_pattern: str = Field(
        default="steady",
        description="Load pattern: steady, ramp_up, burst, sustained_overload, peak_hours"
    )
    seed: int = Field(default=42, description="Random seed for reproducibility")
    parallel_limit: int = Field(default=1, description="Max concurrent experiments")

    map_length: int = Field(default=1100)
    map_width: int = Field(default=1100)
    coverage_radius: int = Field(default=48)
    link_strategy: str = Field(default="tree")
    placement_strategy: str = Field(default="degree")


class StressTestResponse(BaseModel):
    """Response model for stress test operations."""
    status: str
    message: Optional[str] = None
    data: Optional[Dict[str, Any]] = None


@router.post("/create", response_model=StressTestResponse)
async def create_stress_test(request: StressTestCreateRequest):
    """
    Create a new stress test with the specified configuration.

    Returns the stress test ID and list of experiment configurations.
    """
    try:
        # Validate inputs
        valid_pricing = set(PUBLIC_PRICING_MODELS)
        normalized_pricing_models = []
        for pm in request.pricing_models:
            normalized = canonicalize_pricing_model(pm)
            if normalized not in valid_pricing:
                raise HTTPException(400, f"Invalid pricing model: {pm}")
            normalized_pricing_models.append(normalized)

        valid_topologies = {"C", "H", "D"}
        for t in request.topologies:
            if t not in valid_topologies:
                raise HTTPException(400, f"Invalid topology: {t}")

        valid_server_configs = {"homogeneous", "heterogeneous"}
        for sc in request.server_configs:
            if sc not in valid_server_configs:
                raise HTTPException(400, f"Invalid server config: {sc}")

        # Parse load pattern
        try:
            load_pattern = LoadPattern(request.load_pattern.strip().lower())
        except ValueError:
            raise HTTPException(
                400,
                f"Invalid load pattern: {request.load_pattern}; expected one of: "
                f"{', '.join(pattern.value for pattern in LoadPattern)}",
            )

        # Create config
        config = StressTestConfig(
            name=request.name,
            pricing_models=normalized_pricing_models,
            topologies=request.topologies,
            server_configs=request.server_configs,
            server_counts=request.server_counts,
            device_counts=request.device_counts,
            durations=request.durations,
            load_pattern=load_pattern,
            seed=request.seed,
            parallel_limit=request.parallel_limit,
            map_length=request.map_length,
            map_width=request.map_width,
            coverage_radius=request.coverage_radius,
            link_strategy=request.link_strategy,
            placement_strategy=request.placement_strategy,
        )

        # Register with manager
        test_id = stress_test_manager.create_stress_test(config)

        # Generate experiment combinations
        combinations = config.generate_combinations()

        return StressTestResponse(
            status="success",
            message=f"Created stress test with {len(combinations)} experiments",
            data={
                "test_id": test_id,
                "name": config.name,
                "total_experiments": len(combinations),
                "experiments": combinations,
                "load_pattern": get_load_pattern_config(load_pattern, request.durations[0] if request.durations else 60),
            }
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Failed to create stress test: {str(e)}")


@router.get("/list", response_model=StressTestResponse)
async def list_stress_tests():
    """List all stress tests."""
    tests = stress_test_manager.list_stress_tests()
    return StressTestResponse(
        status="success",
        data={"tests": tests}
    )


@router.get("/{test_id}", response_model=StressTestResponse)
async def get_stress_test(test_id: str):
    """Get stress test details."""
    config = stress_test_manager.get_stress_test(test_id)
    if not config:
        raise HTTPException(404, "Stress test not found")

    return StressTestResponse(
        status="success",
        data={
            "id": config.id,
            "name": config.name,
            "pricing_models": config.pricing_models,
            "topologies": config.topologies,
            "server_configs": config.server_configs,
            "server_counts": config.server_counts,
            "device_counts": config.device_counts,
            "durations": config.durations,
            "load_pattern": config.load_pattern.value,
            "total_experiments": config.get_total_experiments(),
            "created_at": config.created_at,
        }
    )


@router.get("/{test_id}/progress", response_model=StressTestResponse)
async def get_stress_test_progress(test_id: str):
    """Get progress information for a stress test."""
    progress = stress_test_manager.get_progress(test_id)
    if "error" in progress:
        raise HTTPException(404, progress["error"])

    return StressTestResponse(
        status="success",
        data=progress
    )


@router.get("/{test_id}/results", response_model=StressTestResponse)
async def get_stress_test_results(test_id: str):
    """Get aggregated results and analysis for a stress test."""
    results = stress_test_manager.get_results(test_id)
    if "error" in results:
        raise HTTPException(404, results["error"])

    return StressTestResponse(
        status="success",
        data=results
    )


@router.post("/{test_id}/update-status")
async def update_experiment_status(test_id: str, exp_id: str, status: str):
    """Update the status of an experiment in a stress test."""
    stress_test_manager.update_experiment_status(test_id, exp_id, status)
    return {"status": "success"}


@router.get("/load-patterns/list")
async def list_load_patterns():
    """List available load patterns with descriptions."""
    patterns = []
    for pattern in LoadPattern:
        config = get_load_pattern_config(pattern, 60)
        patterns.append({
            "id": pattern.value,
            "name": pattern.name.replace("_", " ").title(),
            "description": config["description"],
            "preview": {
                "multipliers": config["task_rate_multiplier"],
                "intervals": config["intervals"],
            }
        })

    return {
        "status": "success",
        "data": {"patterns": patterns}
    }
