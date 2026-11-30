from typing import Dict, Optional, List, Any
from pydantic import BaseModel, Field, field_validator, model_validator
from enum import Enum

from services.pricing_model import (
    DDPG,
    STACKELBERG,
    LOAD_PROPORTIONAL,
    LYAPUNOV,
    FIXED,
    PUBLIC_PRICING_MODELS,
    canonicalize_pricing_model,
)


class TopologyType(str, Enum):
    """Valid topology types."""

    CENTRALIZED = "C"
    HYBRID = "H"
    DECENTRALIZED = "D"


class PricingModelType(str, Enum):
    """Valid pricing model types."""

    DDPG = DDPG
    STACKELBERG = STACKELBERG
    LOAD_PROPORTIONAL = LOAD_PROPORTIONAL
    LYAPUNOV = LYAPUNOV
    FIXED = FIXED


class ExecutionMode(str, Enum):
    """Valid execution modes."""

    TRAIN = "train"
    EVAL = "eval"
    BOTH = "both"


class LinkStrategy(str, Enum):
    """Valid link strategies."""

    TREE = "tree"
    DEGREE = "degree"


class PlacementStrategy(str, Enum):
    """Valid placement strategies."""

    DEGREE = "degree"
    RANDOM = "random"


class ExecutionTarget(str, Enum):
    """Valid execution targets."""

    LOCAL = "local"
    REMOTE = "remote"


# Server Configuration Models


class HeteroConfigValidated(BaseModel):
    """Heterogeneous server configuration with validation."""

    cores: int = Field(..., ge=1, le=256, description="Number of CPU cores (1-256)")
    mips: float = Field(
        ...,
        ge=100,
        le=1000000,
        description="Processing capacity per core in MIPS (100-1M)",
    )
    ram: int = Field(..., ge=256, le=10000000, description="RAM in MB (256-10M)")
    storage: int = Field(
        ..., ge=1000, le=100000000, description="Storage in MB (1GB-100TB)"
    )
    idleConsumption: int = Field(
        ..., ge=1, le=10000, description="Idle power consumption in watts (1-10000)"
    )
    maxConsumption: int = Field(
        ..., ge=1, le=50000, description="Max power consumption in watts (1-50000)"
    )
    count: int = Field(
        ..., ge=1, le=1000, description="Number of servers in this class (1-1000)"
    )

    @model_validator(mode="after")
    def validate_consumption(self):
        if self.idleConsumption >= self.maxConsumption:
            raise ValueError("Idle consumption must be less than max consumption")
        return self


class HomoConfigValidated(BaseModel):
    """Homogeneous server configuration with validation."""

    cores: int = Field(..., ge=1, le=256, description="Number of CPU cores (1-256)")
    mips: float = Field(
        ...,
        ge=100,
        le=1000000,
        description="Processing capacity per core in MIPS (100-1M)",
    )
    ram: int = Field(..., ge=256, le=10000000, description="RAM in MB (256-10M)")
    storage: int = Field(
        ..., ge=1000, le=100000000, description="Storage in MB (1GB-100TB)"
    )
    idleConsumption: int = Field(
        ..., ge=1, le=10000, description="Idle power consumption in watts (1-10000)"
    )
    maxConsumption: int = Field(
        ..., ge=1, le=50000, description="Max power consumption in watts (1-50000)"
    )

    @model_validator(mode="after")
    def validate_consumption(self):
        if self.idleConsumption >= self.maxConsumption:
            raise ValueError("Idle consumption must be less than max consumption")
        return self


# Pricing Algorithm Configuration Models
class DdpgConfigValidated(BaseModel):
    """DDPG hyperparameters with validation."""

    randomDecisionSteps: int = Field(
        default=0,
        ge=0,
        le=100000,
        description="Number of random exploration steps (0-100000)",
    )
    replayBufferSize: int = Field(
        default=2000,
        ge=1000,
        le=10000000,
        description="Experience replay buffer size (1000-10M)",
    )
    batchSize: int = Field(
        default=128, ge=1, le=4096, description="Training batch size (1-4096)"
    )
    discountFactor: float = Field(
        default=0.99, ge=0.0, le=1.0, description="Discount factor gamma (0-1)"
    )
    learningRateActor: float = Field(
        default=0.001, ge=0.0, le=1.0, description="Actor network learning rate (0-1)"
    )
    learningRateCritic: float = Field(
        default=0.001, ge=0.0, le=1.0, description="Critic network learning rate (0-1)"
    )
    tau: float = Field(
        default=0.005, ge=0.0, le=1.0, description="Soft target update rate (0-1)"
    )
    modelUpdates: int = Field(
        default=1, ge=1, le=100, description="Number of model updates per step (1-100)"
    )
    noiseSD: float = Field(
        default=0.5,
        ge=0.0,
        le=10.0,
        description="Exploration noise standard deviation (0-10)",
    )
    noiseDecay: float = Field(
        default=0.000001, ge=0.0, le=1.0, description="Noise decay rate (0-1)"
    )

    @model_validator(mode="after")
    def validate_learning_rates(self):
        # Actor LR is typically smaller than critic LR
        if self.learningRateActor > 0.1:
            raise ValueError(
                "Actor learning rate is unusually high (> 0.1), this may cause instability"
            )
        if self.learningRateCritic > 0.1:
            raise ValueError(
                "Critic learning rate is unusually high (> 0.1), this may cause instability"
            )
        return self


class LoadProportionalConfigValidated(BaseModel):
    """Load-proportional pricing parameters with validation."""

    lowThreshold: float = Field(
        default=0.30, ge=0.0, le=1.0, description="Low load threshold (0-1)"
    )
    highThreshold: float = Field(
        default=0.70, ge=0.0, le=1.0, description="High load threshold (0-1)"
    )

    @model_validator(mode="after")
    def validate_thresholds(self):
        if self.lowThreshold >= self.highThreshold:
            raise ValueError("Low threshold must be less than high threshold")
        return self


GreedyConfigValidated = LoadProportionalConfigValidated


class StackelbergConfigValidated(BaseModel):
    """Stackelberg pricing parameters with validation."""

    gamma: float = Field(
        default=1.0,
        ge=0.0,
        le=1000.0,
        description="Congestion penalty coefficient gamma",
    )


class LyapunovConfigValidated(BaseModel):
    """Lyapunov optimization parameters with validation."""

    v: float = Field(
        default=10.0,
        ge=0.1,
        le=1000.0,
        description="V parameter for stability-optimality tradeoff (0.1-1000)",
    )


class FixedPricingConfigValidated(BaseModel):
    """Constant normalized price used by the controlled baseline."""

    price: float = Field(default=0.5, ge=0.0, le=1.0)


# Main Configuration Request Model


class ConfigRequestValidated(BaseModel):
    """Complete simulation configuration with comprehensive validation."""

    # Topology configuration
    topology: str = Field(
        ...,
        description="Orchestration topology: C (Centralized), H (Hybrid), D (Decentralized)",
    )
    server_count: int = Field(
        ..., ge=1, le=10000, description="Number of edge servers (1-10000)"
    )
    heterogeneous: bool = Field(
        default=False, description="Whether to use heterogeneous server configuration"
    )

    # Simulation parameters
    iterations: int = Field(
        default=1,
        ge=1,
        le=1000,
        description="Number of training/evaluation iterations (1-1000)",
    )
    duration: int = Field(
        default=5,
        ge=1,
        le=10080,
        description="Simulation duration in minutes (1-10080, max 1 week)",
    )
    execution_mode: str = Field(
        default="both", description="Execution mode: train, eval, or both"
    )
    seed: int = Field(
        default=42,
        ge=0,
        le=2147483647,
        description="Random seed for reproducibility (0-2^31-1)",
    )
    device_count: int = Field(
        default=50,
        ge=1,
        le=100000,
        description="Total number of edge devices (1-100000)",
    )

    # Pricing model
    pricing_model: str = Field(
        default="Fixed",
        description="Pricing model: DDPG, Stackelberg, Load-Proportional, Lyapunov, Fixed",
    )
    pricing_models: Optional[List[str]] = Field(
        default=None, description="List of pricing models for batch experiments"
    )

    # Map configuration
    map_length: int = Field(
        default=1100, ge=100, le=100000, description="Map length in meters (100-100000)"
    )
    map_width: int = Field(
        default=1100, ge=100, le=100000, description="Map width in meters (100-100000)"
    )
    coverage_radius: int = Field(
        default=45,
        ge=1,
        le=10000,
        description="Server coverage radius in meters (1-10000)",
    )

    # Strategy configuration
    link_strategy: str = Field(
        default="tree", description="Network link strategy: tree or degree"
    )
    placement_strategy: str = Field(
        default="degree", description="Server placement strategy: degree or random"
    )

    # Execution target
    target: str = Field(
        default="local", description="Execution target: local or remote"
    )

    # Remote execution configuration
    bastion_host: Optional[str] = None
    bastion_port: int = Field(default=22, ge=1, le=65535)
    bastion_user: Optional[str] = None
    target_host: Optional[str] = None
    target_user: Optional[str] = None
    ssh_key_path: Optional[str] = None
    remote_dir: Optional[str] = None

    # Server configurations
    hetero_configs: Optional[Dict[str, HeteroConfigValidated]] = None
    homo_config: Optional[HomoConfigValidated] = None

    # Pricing model configurations
    ddpg_config: Optional[DdpgConfigValidated] = None
    stackelberg_config: Optional[StackelbergConfigValidated] = None
    greedy_config: Optional[LoadProportionalConfigValidated] = None
    lyapunov_config: Optional[LyapunovConfigValidated] = None
    fixed_config: Optional[FixedPricingConfigValidated] = None

    @field_validator("topology")
    @classmethod
    def validate_topology(cls, v):
        valid = ["C", "H", "D"]
        if v.upper() not in valid:
            raise ValueError(f"Topology must be one of {valid}, got '{v}'")
        return v.upper()

    @field_validator("pricing_model")
    @classmethod
    def validate_pricing_model(cls, v):
        normalized = canonicalize_pricing_model(v)
        valid = PUBLIC_PRICING_MODELS
        if normalized not in valid:
            raise ValueError(f"Pricing model must be one of {valid}, got '{v}'")
        return normalized

    @field_validator("execution_mode")
    @classmethod
    def validate_execution_mode(cls, v):
        valid = ["train", "eval", "both"]
        if v not in valid:
            raise ValueError(f"Execution mode must be one of {valid}, got '{v}'")
        return v

    @field_validator("link_strategy")
    @classmethod
    def validate_link_strategy(cls, v):
        valid = ["tree", "degree"]
        if v not in valid:
            raise ValueError(f"Link strategy must be one of {valid}, got '{v}'")
        return v

    @field_validator("placement_strategy")
    @classmethod
    def validate_placement_strategy(cls, v):
        valid = ["degree", "random"]
        if v not in valid:
            raise ValueError(f"Placement strategy must be one of {valid}, got '{v}'")
        return v

    @field_validator("target")
    @classmethod
    def validate_target(cls, v):
        valid = ["local", "remote"]
        if v not in valid:
            raise ValueError(f"Target must be one of {valid}, got '{v}'")
        return v

    @model_validator(mode="after")
    def validate_configuration_consistency(self):
        # Validate heterogeneous configuration
        if self.heterogeneous:
            if not self.hetero_configs:
                raise ValueError(
                    "Heterogeneous mode requires hetero_configs to be provided"
                )
            # Verify total server count matches
            total_servers = sum(cfg.count for cfg in self.hetero_configs.values())
            if total_servers != self.server_count:
                raise ValueError(
                    f"Total servers in hetero_configs ({total_servers}) must match "
                    f"server_count ({self.server_count})"
                )

        # Validate remote execution configuration
        if self.target == "remote":
            required_fields = [
                ("bastion_host", self.bastion_host),
                ("target_host", self.target_host),
                ("target_user", self.target_user),
            ]
            missing = [name for name, val in required_fields if not val]
            if missing:
                raise ValueError(f"Remote execution requires: {', '.join(missing)}")

        # Validate coverage radius vs map size
        min_dimension = min(self.map_length, self.map_width)
        if self.coverage_radius > min_dimension / 2:
            raise ValueError(
                f"Coverage radius ({self.coverage_radius}) should not exceed "
                f"half the smallest map dimension ({min_dimension / 2})"
            )

        # Warn about very large simulations
        if self.server_count > 500 and self.duration > 60:
            # This would just be a warning, not an error
            pass

        return self


# Validation Utilities


def validate_config_request(
    data: dict,
) -> tuple[bool, str, Optional[ConfigRequestValidated]]:
    """
    Validate a configuration request dictionary.

    Returns:
        tuple: (is_valid, error_message, validated_config)
    """
    try:
        config = ConfigRequestValidated(**data)
        return True, "", config
    except Exception as e:
        return False, str(e), None


def get_validation_errors(data: dict) -> List[str]:
    """
    Get all validation errors for a configuration.

    Returns:
        List of error messages
    """
    errors = []
    try:
        ConfigRequestValidated(**data)
    except Exception as e:
        # Parse pydantic validation errors
        error_str = str(e)
        errors.append(error_str)

    return errors


def validate_server_configs(
    server_count: int,
    heterogeneous: bool,
    hetero_configs: Optional[Dict[str, dict]] = None,
    homo_config: Optional[dict] = None,
) -> tuple[bool, str]:
    """
    Validate server configuration independently.

    Returns:
        tuple: (is_valid, error_message)
    """
    if heterogeneous:
        if not hetero_configs:
            return False, "Heterogeneous mode requires server class configurations"

        try:
            validated_configs = {
                k: HeteroConfigValidated(**v) for k, v in hetero_configs.items()
            }
            total = sum(cfg.count for cfg in validated_configs.values())
            if total != server_count:
                return (
                    False,
                    f"Total servers ({total}) does not match server_count ({server_count})",
                )
        except Exception as e:
            return False, f"Invalid heterogeneous configuration: {e}"
    else:
        if homo_config:
            try:
                HomoConfigValidated(**homo_config)
            except Exception as e:
                return False, f"Invalid homogeneous configuration: {e}"

    return True, ""


def validate_ddpg_config(config: dict) -> tuple[bool, str]:
    """Validate DDPG configuration independently."""
    try:
        DdpgConfigValidated(**config)
        return True, ""
    except Exception as e:
        return False, f"Invalid DDPG configuration: {e}"


def validate_greedy_config(config: dict) -> tuple[bool, str]:
    """Validate Load-Proportional configuration independently."""
    try:
        LoadProportionalConfigValidated(**config)
        return True, ""
    except Exception as e:
        return False, f"Invalid Load-Proportional configuration: {e}"


def validate_stackelberg_config(config: dict) -> tuple[bool, str]:
    """Validate Stackelberg configuration independently."""
    try:
        StackelbergConfigValidated(**config)
        return True, ""
    except Exception as e:
        return False, f"Invalid Stackelberg configuration: {e}"


def validate_lyapunov_config(config: dict) -> tuple[bool, str]:
    """Validate Lyapunov configuration independently."""
    try:
        LyapunovConfigValidated(**config)
        return True, ""
    except Exception as e:
        return False, f"Invalid Lyapunov configuration: {e}"
