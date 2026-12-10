from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Request
import asyncio
import posixpath
import re
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
import services.queue_manager as queue_manager

import services.topology_service as topology_service
from services.config_adapter import ConfigAdapter
from services.configuration_resolver import resolve_configuration
from services.load_pattern_registry import get_pattern_presets
from services.database import (
    close_connection,
    get_metrics_timeseries,
    get_queue_summaries,
    get_all_experiments as db_get_all_experiments,
    get_experiment_highlights,
    get_experiments_by_statuses,
)
from services import task_queue
from services import metrics_streamer
from services.runtime_status import (
    get_runtime_status,
    write_backend_instance_file,
)
from services.subprocess_utils import communicate_with_timeout
from services.metrics_manager import metrics_manager
from services.resource_estimator import (
    get_estimator,
    get_preflight_checker,
    ResourceSpec,
    ResourceTier,
    TIER_PRESETS,
)
from services.config_loader import (
    get_default_docker_image,
    get_default_apptainer_sif,
    get_runtime_artifact_defaults,
    get_runtime_paths,
)
from services.pricing_model import (
    STACKELBERG,
    PUBLIC_PRICING_MODELS,
    canonicalize_pricing_model,
)
from services.runtime_artifacts import (
    RuntimeArtifactError,
    digest_from_reference,
    normalize_sha256,
    resolve_apptainer_artifact,
    resolve_docker_reference,
)
from routers.stress_test import router as stress_test_router
from routers.scientific_workflows import router as scientific_workflows_router
import csv
import json
import os
import tempfile
import shutil
import glob
import hashlib
import hmac
import math
import shlex
from contextlib import asynccontextmanager
from collections import deque
from datetime import datetime
import pandas as pd

SYNC_STOP_EVENT = asyncio.Event()


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Own all backend background resources within the ASGI lifespan."""
    write_backend_instance_file()
    await metrics_manager.start()
    await queue_manager.start_queue_worker()
    SYNC_STOP_EVENT.clear()
    sync_task = asyncio.create_task(_sync_redis_to_metrics())
    try:
        yield
    finally:
        SYNC_STOP_EVENT.set()
        sync_task.cancel()
        await asyncio.gather(sync_task, return_exceptions=True)
        cancelled = await queue_manager.cleanup_all_running_experiments(
            reason="shutdown"
        )
        print(f"Cleaned up {cancelled} running experiment(s)", flush=True)
        await metrics_manager.stop()
        await metrics_streamer.close_redis()
        await close_connection()


app = FastAPI(title="CES Backend", version="1.0.0", lifespan=lifespan)

# Define allowed origins for CORS.
# allow_origins=["*"] cannot be used with allow_credentials=True.
origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]
# Allow overriding/adding origins via env (comma-separated)
extra_origins = os.getenv("EISIM_ALLOWED_ORIGINS", "")
if extra_origins:
    origins.extend([o.strip() for o in extra_origins.split(",") if o.strip()])

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Checksum-SHA256"],
)

# Register routers
app.include_router(stress_test_router)
app.include_router(scientific_workflows_router)

from typing import Dict, Optional, List, Any, Literal


class HeteroConfig(BaseModel):
    cores: int = Field(gt=0)
    mips: float = Field(gt=0)
    ram: int = Field(gt=0)
    storage: int = Field(gt=0)
    idleConsumption: float = Field(ge=0)
    maxConsumption: float = Field(ge=0)
    count: int = Field(gt=0)

    @model_validator(mode="after")
    def valid_power_range(self) -> "HeteroConfig":
        if self.maxConsumption < self.idleConsumption:
            raise ValueError(
                "maxConsumption must be greater than or equal to idleConsumption"
            )
        return self


class HomoConfig(BaseModel):
    cores: int = Field(gt=0)
    mips: float = Field(gt=0)
    ram: int = Field(gt=0)
    storage: int = Field(gt=0)
    idleConsumption: float = Field(ge=0)
    maxConsumption: float = Field(ge=0)

    @model_validator(mode="after")
    def valid_power_range(self) -> "HomoConfig":
        if self.maxConsumption < self.idleConsumption:
            raise ValueError(
                "maxConsumption must be greater than or equal to idleConsumption"
            )
        return self


class DdpgConfig(BaseModel):
    randomDecisionSteps: int
    replayBufferSize: int
    batchSize: int
    discountFactor: float
    learningRateActor: float
    learningRateCritic: float
    tau: float
    modelUpdates: int
    noiseSD: float
    noiseDecay: float


class LyapunovConfig(BaseModel):
    v: float = 10.0


class StackelbergConfig(BaseModel):
    gamma: float = 1.0


class LoadProportionalConfig(BaseModel):
    lowThreshold: float = 0.30
    highThreshold: float = 0.70
    # Single-provider posted-price range; 0.30 keeps the former built-in floor.
    minimumPrice: float = Field(default=0.30, ge=0, le=1)
    maximumPrice: float = Field(default=1.00, ge=0, le=1)


class FixedPricingConfig(BaseModel):
    price: float = 0.5

    @field_validator("price")
    @classmethod
    def normalized_price(cls, value: float) -> float:
        if not 0.0 <= value <= 1.0:
            raise ValueError("fixed price must be in [0, 1]")
        return value


class CloudConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int = 1
    cores: int = 64
    mips: int = 50000
    ram: int = 262144
    storage: int = 10000000
    idleConsumption: float = 400.0
    maxConsumption: float = 900.0
    priceAction: float = 0.5

    @field_validator("count")
    @classmethod
    def non_negative_count(cls, value: int) -> int:
        if value < 0:
            raise ValueError("cloud count must be non-negative")
        return value

    @field_validator("cores", "mips", "ram", "storage")
    @classmethod
    def positive_capacity(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("cloud capacity fields must be positive")
        return value

    @field_validator("idleConsumption", "maxConsumption")
    @classmethod
    def non_negative_power(cls, value: float) -> float:
        if value < 0:
            raise ValueError("cloud power fields must be non-negative")
        return value

    @field_validator("priceAction")
    @classmethod
    def normalized_cloud_price(cls, value: float) -> float:
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError("cloud priceAction must be finite and in [0, 1]")
        return value

    @model_validator(mode="after")
    def valid_power_range(self) -> "CloudConfig":
        if self.maxConsumption < self.idleConsumption:
            raise ValueError(
                "cloud maxConsumption must be greater than or equal to idleConsumption"
            )
        return self


class EconomicsConfig(BaseModel):
    """Auditable monetary assumptions shared by every provider ledger."""

    model_config = ConfigDict(extra="forbid")

    currencyCode: str = "USD"
    electricityPricePerKWh: float = 0.1341
    powerUsageEffectiveness: float = 1.56
    maxTariffPerGi: float = 5.555555555555556e-6
    referencePriceAction: float = 0.50
    ingressCostPerGb: float = 0.0
    egressCostPerGb: float = 0.09
    slaPenaltyFraction: float = 0.10
    edgeInfrastructureCostPerServerHour: float = 0.16
    cloudInfrastructureCostPerServerHour: float = 0.50
    pricingIntervalSeconds: float = 5.0

    @field_validator("currencyCode")
    @classmethod
    def iso_like_currency_code(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", normalized):
            raise ValueError("currencyCode must be a three-letter uppercase code")
        return normalized

    @field_validator(
        "electricityPricePerKWh",
        "ingressCostPerGb",
        "egressCostPerGb",
        "edgeInfrastructureCostPerServerHour",
        "cloudInfrastructureCostPerServerHour",
    )
    @classmethod
    def non_negative_finite_cost(cls, value: float) -> float:
        if not math.isfinite(value) or value < 0:
            raise ValueError("economic cost parameters must be finite and non-negative")
        return value

    @field_validator("powerUsageEffectiveness")
    @classmethod
    def valid_pue(cls, value: float) -> float:
        if not math.isfinite(value) or value < 1:
            raise ValueError("powerUsageEffectiveness must be finite and at least 1")
        return value

    @field_validator("maxTariffPerGi")
    @classmethod
    def positive_tariff(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0:
            raise ValueError("maxTariffPerGi must be finite and positive")
        return value

    @field_validator("referencePriceAction", "slaPenaltyFraction")
    @classmethod
    def unit_interval(cls, value: float) -> float:
        if not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError(
                "normalized economic parameters must be finite and in [0, 1]"
            )
        return value

    @field_validator("pricingIntervalSeconds")
    @classmethod
    def valid_pricing_interval(cls, value: float) -> float:
        if not math.isfinite(value) or not 0 < value <= 3600:
            raise ValueError("pricingIntervalSeconds must be finite and in (0, 3600]")
        return value


class LinkCalibrationSourceRequest(BaseModel):
    """Auditable provenance for a link measurement series."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["MEASURED", "PUBLIC_DATASET", "ASSUMPTION"] = "ASSUMPTION"
    label: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=100)
    uri: str = Field(default="", max_length=1000)
    sha256: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")
    observationStart: str = ""
    observationEnd: str = ""
    method: str = Field(default="", max_length=500)
    sourceLocation: str = Field(default="", max_length=200)
    targetLocation: str = Field(default="", max_length=200)
    direction: Literal["FORWARD", "REVERSE", "UNSPECIFIED"] = "UNSPECIFIED"

    @model_validator(mode="after")
    def calibrated_source_is_complete(self) -> "LinkCalibrationSourceRequest":
        if self.kind in {"MEASURED", "PUBLIC_DATASET"}:
            missing = [
                name
                for name, value in (
                    ("uri", self.uri),
                    ("sha256", self.sha256),
                    ("observationStart", self.observationStart),
                    ("observationEnd", self.observationEnd),
                    ("method", self.method),
                    ("sourceLocation", self.sourceLocation),
                    ("targetLocation", self.targetLocation),
                )
                if not value.strip()
            ]
            if missing:
                raise ValueError(
                    "measured/public link sources require " + ", ".join(missing)
                )
            try:
                start = datetime.fromisoformat(
                    self.observationStart.replace("Z", "+00:00")
                )
                end = datetime.fromisoformat(self.observationEnd.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("link observation times must be ISO-8601") from exc
            if start.tzinfo is None or end.tzinfo is None:
                raise ValueError("link observation times must include a UTC offset")
            if end <= start:
                raise ValueError("link observationEnd must be after observationStart")
        return self


class LinkVariabilityRequest(BaseModel):
    """Paired empirical latency and throughput samples."""

    model_config = ConfigDict(extra="forbid")
    mode: Literal["EMPIRICAL_TRACE"] = "EMPIRICAL_TRACE"
    updateIntervalSeconds: float = Field(gt=0, le=86_400)
    replayMode: Literal["HOLD_LAST", "LOOP"] = "HOLD_LAST"
    offsetStrategy: Literal["FIXED", "SEEDED"] = "SEEDED"
    fixedOffset: int = Field(default=0, ge=0)
    correlationGroup: str = Field(
        default="default", pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"
    )
    latencySamplesSeconds: List[float] = Field(min_length=2, max_length=100_000)
    bandwidthSamplesMbps: List[float] = Field(min_length=2, max_length=100_000)
    source: LinkCalibrationSourceRequest
    realizedOffset: Optional[int] = Field(default=None, ge=0)

    @model_validator(mode="after")
    def paired_finite_samples(self) -> "LinkVariabilityRequest":
        if len(self.latencySamplesSeconds) != len(self.bandwidthSamplesMbps):
            raise ValueError("latency and bandwidth samples must have equal length")
        if any(
            not math.isfinite(value) or value < 0
            for value in self.latencySamplesSeconds
        ):
            raise ValueError("link latency samples must be finite and non-negative")
        if any(
            not math.isfinite(value) or value <= 0
            for value in self.bandwidthSamplesMbps
        ):
            raise ValueError("link bandwidth samples must be finite and positive")
        if self.fixedOffset >= len(self.latencySamplesSeconds):
            raise ValueError("fixedOffset must index an available trace sample")
        if self.realizedOffset is not None and self.realizedOffset >= len(
            self.latencySamplesSeconds
        ):
            raise ValueError("realizedOffset must index an available trace sample")
        return self


class NetworkLinkConfig(BaseModel):
    """Bandwidth and propagation delay for one logical link class."""

    bandwidth: float
    latency: float
    variability: Optional[LinkVariabilityRequest] = None
    upVariability: Optional[LinkVariabilityRequest] = None
    downVariability: Optional[LinkVariabilityRequest] = None

    @field_validator("bandwidth")
    @classmethod
    def positive_bandwidth(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("network bandwidth must be positive")
        return value

    @field_validator("latency")
    @classmethod
    def non_negative_latency(cls, value: float) -> float:
        if value < 0:
            raise ValueError("network latency must be non-negative")
        return value


class DeviceClassConfig(BaseModel):
    percentage: int
    cores: int
    mips: int
    ram: int
    storage: int
    battery: bool
    batteryCapacity: float
    idleConsumption: float
    maxConsumption: float
    mobility: bool
    speed: float

    @field_validator("percentage")
    @classmethod
    def normalized_percentage(cls, value: int) -> int:
        if not 0 <= value <= 100:
            raise ValueError("device class percentage must be in [0, 100]")
        return value

    @field_validator("cores", "mips", "ram", "storage")
    @classmethod
    def positive_capacity(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("device capacity fields must be positive")
        return value

    @field_validator("batteryCapacity", "idleConsumption", "maxConsumption", "speed")
    @classmethod
    def non_negative_physical_value(cls, value: float) -> float:
        if value < 0:
            raise ValueError("device physical values must be non-negative")
        return value

    @model_validator(mode="after")
    def valid_power_range(self) -> "DeviceClassConfig":
        if self.maxConsumption < self.idleConsumption:
            raise ValueError(
                "device maxConsumption must be greater than or equal to idleConsumption"
            )
        return self


class ApplicationConfigRequest(BaseModel):
    name: str
    rate: float
    usagePercentage: float
    latency: float
    requestSizeMin: float
    requestSizeMax: float
    resultRatioMin: float
    resultRatioMax: float
    taskLength: int

    @field_validator("name")
    @classmethod
    def non_empty_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("application name must not be empty")
        return normalized

    @field_validator("rate", "latency", "requestSizeMin", "requestSizeMax")
    @classmethod
    def positive_workload_value(cls, value: float) -> float:
        if value <= 0:
            raise ValueError(
                "application rate, latency, and request sizes must be positive"
            )
        return value

    @field_validator("taskLength")
    @classmethod
    def positive_task_length(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("application taskLength must be positive")
        return value

    @field_validator("usagePercentage")
    @classmethod
    def normalized_usage(cls, value: float) -> float:
        if not 0 <= value <= 100:
            raise ValueError("application usagePercentage must be in [0, 100]")
        return value

    @field_validator("resultRatioMin", "resultRatioMax")
    @classmethod
    def normalized_result_ratio(cls, value: float) -> float:
        if not 0 <= value <= 1:
            raise ValueError("application result ratios must be in [0, 1]")
        return value

    @model_validator(mode="after")
    def valid_ranges(self) -> "ApplicationConfigRequest":
        if self.requestSizeMax < self.requestSizeMin:
            raise ValueError(
                "requestSizeMax must be greater than or equal to requestSizeMin"
            )
        if self.resultRatioMax < self.resultRatioMin:
            raise ValueError(
                "resultRatioMax must be greater than or equal to resultRatioMin"
            )
        return self


GreedyConfig = LoadProportionalConfig


class DeviceZoneConfig(BaseModel):
    """Circular device spawn zone in Cartesian map coordinates (metres)."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=80)
    x: float = Field(ge=0)
    y: float = Field(ge=0)
    radius: float = Field(gt=0)
    weight: float = Field(gt=0)


class DevicePlacementConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["uniform", "weighted_zones"] = "uniform"
    zones: List[DeviceZoneConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def zones_match_mode(self) -> "DevicePlacementConfig":
        if self.mode == "weighted_zones" and not self.zones:
            raise ValueError(
                "weighted_zones device placement requires at least one zone"
            )
        ids = [zone.id for zone in self.zones]
        if len(ids) != len(set(ids)):
            raise ValueError("device zone ids must be unique")
        return self


class EdgeSiteConfig(BaseModel):
    """A local-access or upstream regional Edge site."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=80)
    tier: Literal["LOCAL_EDGE", "REGIONAL_EDGE"]
    x: float = Field(ge=0)
    y: float = Field(ge=0)
    serverCount: int = Field(ge=1, le=10_000)
    accessLatency: float = Field(gt=0, le=60)
    accessBandwidth: float = Field(gt=0, le=10_000_000)
    accessVariability: Optional[LinkVariabilityRequest] = None


class CloudRegionConfig(BaseModel):
    """Named Cloud region plus its measured access-path assumptions."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=80)
    serverCount: int = Field(ge=1, le=10_000)
    accessLatency: float = Field(gt=0, le=60)
    accessBandwidth: float = Field(gt=0, le=10_000_000)
    gatewaySiteId: Optional[str] = Field(
        default=None,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$",
    )
    carbonIntensityGco2PerKWh: Optional[float] = Field(default=None, ge=0)
    priceAction: Optional[float] = Field(default=None, ge=0, le=1)
    providerId: Optional[str] = Field(
        default=None,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$",
    )
    accessVariability: Optional[LinkVariabilityRequest] = None


class ProviderFixedPricingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    price: float = Field(default=0.5, ge=0, le=1)


class ProviderLoadPricingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lowThreshold: float = Field(default=0.30, ge=0, le=1)
    highThreshold: float = Field(default=0.70, ge=0, le=1)
    minimumPrice: float = Field(default=0.30, ge=0, le=1)
    maximumPrice: float = Field(default=1.00, ge=0, le=1)

    @model_validator(mode="after")
    def ordered_thresholds(self) -> "ProviderLoadPricingRequest":
        if self.lowThreshold >= self.highThreshold:
            raise ValueError("lowThreshold must be lower than highThreshold")
        if self.minimumPrice > self.maximumPrice:
            raise ValueError("minimumPrice must not exceed maximumPrice")
        return self


class ProviderPricingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Literal["FIXED", "LOAD_PROPORTIONAL"] = "FIXED"
    fixed: ProviderFixedPricingRequest = Field(
        default_factory=ProviderFixedPricingRequest
    )
    greedy: ProviderLoadPricingRequest = Field(
        default_factory=ProviderLoadPricingRequest
    )


class ProviderConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^,]+$")
    serverCount: int = Field(gt=0, le=100_000)
    controlTopology: Literal["CENTRALIZED", "DECENTRALIZED"] = "CENTRALIZED"
    pricing: ProviderPricingRequest = Field(default_factory=ProviderPricingRequest)


class BrokerConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    tieBreaking: Literal["SEEDED_UNIFORM"] = "SEEDED_UNIFORM"
    requireSymmetricInfrastructure: bool = True
    allowLocalExecution: bool = True


class WorkloadCalibrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["EXPLICIT_RATE", "TARGET_EDGE_UTILIZATION"] = (
        "TARGET_EDGE_UTILIZATION"
    )
    targetEdgeUtilization: float = Field(default=0.65, ge=0.01, le=2.0)


class DecisionConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: Literal[
        "WEIGHTED", "LATENCY_FIRST", "CARBON_FIRST", "ENERGY_FIRST", "PAYMENT_FIRST"
    ] = "WEIGHTED"


class SloConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enforceDeadline: bool = True
    completionSafetyMargin: float = Field(default=1.0, ge=1.0, le=10.0)
    maxPaymentPerTask: Optional[float] = Field(default=None, ge=0)
    maxCarbonPerTaskGco2: Optional[float] = Field(default=None, ge=0)
    minSuccessRate: float = Field(default=0.95, ge=0, le=1)
    maxOperationalCarbonRateGco2PerHour: Optional[float] = Field(default=None, ge=0)


class CarbonConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    deviceIntensityGco2PerKWh: float = Field(default=250.0, ge=0)
    edgeIntensityGco2PerKWh: float = Field(default=200.0, ge=0)
    defaultCloudIntensityGco2PerKWh: float = Field(default=300.0, ge=0)
    sourceLabel: str = Field(
        default="User-specified fixed location-based intensity",
        min_length=1,
        max_length=200,
    )


class PlacementConfigRequest(BaseModel):
    """Canonical placement contract used by every CES entry point."""

    model_config = ConfigDict(extra="forbid")
    coordinateSystem: Literal["cartesian_meters"] = "cartesian_meters"
    devices: DevicePlacementConfig = Field(default_factory=DevicePlacementConfig)
    edgeSites: List[EdgeSiteConfig] = Field(default_factory=list)
    cloudRegions: List[CloudRegionConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_location_ids(self) -> "PlacementConfigRequest":
        site_ids = [site.id for site in self.edgeSites]
        region_ids = [region.id for region in self.cloudRegions]
        if len(site_ids) != len(set(site_ids)):
            raise ValueError("Edge site ids must be unique")
        if len(region_ids) != len(set(region_ids)):
            raise ValueError("Cloud region ids must be unique")
        overlap = set(site_ids).intersection(region_ids)
        if overlap:
            raise ValueError(
                f"placement ids must be globally unique: {sorted(overlap)}"
            )
        return self


class ResourceSpecRequest(BaseModel):
    """Request model for custom resource specification."""

    memory_mb: int
    cpu_cores: float
    storage_mb: int

    @field_validator("memory_mb")
    @classmethod
    def clamp_memory_mb(cls, v: int) -> int:
        return max(8192, min(65536, v))

    @field_validator("cpu_cores")
    @classmethod
    def clamp_cpu_cores(cls, v: float) -> float:
        return max(1.0, min(32.0, v))

    @field_validator("storage_mb")
    @classmethod
    def clamp_storage_mb(cls, v: int) -> int:
        return max(256, min(102400, v))


class ResourceEstimateRequest(BaseModel):
    """Request model for resource estimation."""

    pricing_model: str = "Fixed"
    device_count: int = 50
    server_count: int = 20
    topology: str = "C"
    load_pattern: str = "steady"
    duration: int = 5
    iterations: int = 1

    @field_validator("pricing_model")
    @classmethod
    def normalize_pricing_model(cls, v: str) -> str:
        return canonicalize_pricing_model(v, default="Fixed") or "Fixed"


class ResourceValidateRequest(BaseModel):
    """Request model for resource validation."""

    requested: ResourceSpecRequest
    target: str = "local"


class ConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topology: Literal["C", "H", "D", "CENTRALIZED", "HYBRID", "DECENTRALIZED"]
    server_count: int
    heterogeneous: bool = False
    iterations: int = 1
    duration: int = 5
    parallel_simulation: bool = False
    update_interval: float = 1.0
    wait_for_all_tasks: bool = True
    sim_batch_size: int = 100
    execution_mode: Literal["train", "eval", "both"] = "both"
    pricing_model: str = "Fixed"
    forced_destination_tier: Literal["AUTO", "DEVICE", "EDGE", "CLOUD"] = "AUTO"
    task_trace: Optional[Dict[str, Any]] = None

    device_count: int = 50
    ddpg_config: Optional[DdpgConfig] = None
    stackelberg_config: Optional[StackelbergConfig] = None
    greedy_config: Optional[LoadProportionalConfig] = None
    lyapunov_config: Optional[LyapunovConfig] = None
    fixed_config: Optional[FixedPricingConfig] = None
    cloud_config: Optional[CloudConfig] = None
    economics_config: Optional[EconomicsConfig] = None
    decision_config: Optional[DecisionConfigRequest] = None
    slo_config: Optional[SloConfigRequest] = None
    carbon_config: Optional[CarbonConfigRequest] = None
    providers: Optional[List[ProviderConfigRequest]] = None
    broker_config: Optional[BrokerConfigRequest] = None
    workload_calibration: WorkloadCalibrationRequest = Field(
        default_factory=WorkloadCalibrationRequest
    )
    network_config: Optional[Dict[str, NetworkLinkConfig]] = None
    device_classes: Optional[Dict[str, DeviceClassConfig]] = None
    applications: Optional[List[ApplicationConfigRequest]] = None
    orchestration: str = "EDGE_ONLY"
    fixed_price: float = 0.5
    load_pattern: str = "steady"
    seed: int = 42
    evaluation_seed: Optional[int] = None
    map_length: int = 1100
    map_width: int = 1100
    coverage_radius: int = 45
    placement: Optional[PlacementConfigRequest] = None
    target: str = "local"
    bastion_host: str = ""
    bastion_port: int = 22
    bastion_user: str = ""
    target_host: str = ""
    target_user: str = ""
    ssh_key_path: str = "~/.ssh/id_ed25519"
    remote_dir: str = "/tmp/ces_jobs"
    hetero_configs: Optional[Dict[str, HeteroConfig]] = None
    homo_config: Optional[HomoConfig] = None
    link_strategy: Literal["tree", "mesh"] = "tree"
    placement_strategy: Literal["degree", "random"] = "degree"
    target_name: Optional[str] = None
    target_access_method: str = "ssh"
    backend_target: Optional[Dict[str, Any]] = None
    use_ssh_config: bool = False
    docker_image: Optional[str] = None
    use_sudo: bool = (
        True  # Passwordless sudo only. Password-based sudo is intentionally unsupported.
    )
    container_runtime: Optional[str] = None
    container_image: Optional[str] = None
    container_digest: Optional[str] = Field(
        default=None,
        pattern=r"^(?:sha256:)?[0-9a-fA-F]{64}$",
    )
    remote_scheduler: Optional[str] = None
    detach_remote_dispatch: bool = True
    slurm_resource_mode: str = "auto"
    slurm_account: Optional[str] = None
    slurm_partition: Optional[str] = None
    slurm_gres_gpu: Optional[str] = None
    slurm_nvme_gb: Optional[int] = None
    slurm_time: Optional[str] = None
    slurm_cpus: Optional[int] = None
    slurm_mem_mb: Optional[int] = None
    slurm_workdir: Optional[str] = None
    slurm_use_local_scratch: bool = True
    slurm_scratch_environment: str = "auto"
    apptainer_sif_path: Optional[str] = None
    apptainer_sif_sha256: Optional[str] = Field(
        default=None,
        pattern=r"^(?:sha256:)?[0-9a-fA-F]{64}$",
    )
    apptainer_cache_dir: Optional[str] = None
    apptainer_tmp_dir: Optional[str] = None
    apptainer_executable: Optional[str] = None
    apptainer_authfile: Optional[str] = None
    runtime_artifact_cache_dir: Optional[str] = None
    runtime_artifact_allow_mutable: bool = False
    runtime_artifact_mode: Literal["auto", "manual"] = "auto"
    apptainer_registry_username: Optional[str] = None
    apptainer_registry_password: Optional[str] = None
    experiment_name: Optional[str] = Field(default=None, max_length=120)
    campaign_name: Optional[str] = Field(default=None, max_length=120)
    case_id: Optional[str] = None
    # Resource configuration
    resource_spec: Optional[ResourceSpecRequest] = None
    resource_mode: str = "auto"  # auto, manual, or tier name
    pretrained_model_path: Optional[str] = None
    # When enabled, a run cannot finish successfully without validated queue
    # telemetry, overload-window summaries, and checksum provenance artifacts.
    publication_evidence_required: bool = False
    # Optional optimistic-concurrency guard supplied by the pre-run review UI.
    # Older CLI/API callers may omit it; reviewed GUI submissions always send it.
    expected_config_sha256: Optional[str] = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )

    @field_validator("apptainer_registry_username", "apptainer_registry_password")
    @classmethod
    def reject_inline_registry_credentials(cls, value: Optional[str]) -> None:
        # Rejected here so a credential is never persisted with the experiment.
        if value:
            raise ValueError(
                "inline Apptainer registry credentials are not accepted; "
                "configure apptainer_authfile on the target instead"
            )
        return None

    @field_validator("load_pattern")
    @classmethod
    def validate_load_pattern(cls, v: str) -> str:
        normalized = v.strip().lower()
        if normalized not in get_pattern_presets():
            raise ValueError(
                f"Invalid load pattern: {v!r}. Must be one of: "
                f"{', '.join(sorted(get_pattern_presets()))}"
            )
        return normalized

    @field_validator("pricing_model")
    @classmethod
    def normalize_pricing_model(cls, v: str) -> str:
        canonical = canonicalize_pricing_model(v, default=STACKELBERG) or STACKELBERG
        if canonical not in PUBLIC_PRICING_MODELS:
            raise ValueError(f"Invalid pricing model: {v!r}. Must be one of: {PUBLIC_PRICING_MODELS}")
        return canonical

    pretrained_model_remote_path: Optional[str] = None

    @field_validator(
        "container_digest",
        "apptainer_sif_sha256",
        "expected_config_sha256",
        mode="before",
    )
    @classmethod
    def normalize_optional_digest(cls, value: Any) -> Any:
        """Treat blank optional digests as absent and trim entered values."""
        if isinstance(value, str):
            normalized = value.strip()
            return normalized or None
        return value

    @field_validator("experiment_name", "campaign_name", mode="before")
    @classmethod
    def normalize_experiment_identity(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            normalized = " ".join(value.split())
            return normalized or None
        return value

    @field_validator(
        "iterations",
        "duration",
        "server_count",
        "map_length",
        "map_width",
        "coverage_radius",
        "sim_batch_size",
    )
    @classmethod
    def must_be_positive(cls, v):
        if v <= 0:
            raise ValueError("must be positive")

        return v

    @field_validator("update_interval")
    @classmethod
    def update_interval_must_be_positive(cls, v):
        if v <= 0:
            raise ValueError("must be positive")
        return v

    @field_validator("seed", "evaluation_seed")
    @classmethod
    def must_be_non_negative(cls, v):
        if v is None:
            return v
        if v < 0:
            raise ValueError("must be non-negative")
        return v

    @field_validator("fixed_price")
    @classmethod
    def fixed_price_must_be_normalized(cls, v):
        if not 0.0 <= v <= 1.0:
            raise ValueError("must be in [0, 1]")
        return v

    @model_validator(mode="after")
    def validate_frontend_configuration(self) -> "ConfigRequest":
        decision = self.decision_config or DecisionConfigRequest()
        carbon = self.carbon_config or CarbonConfigRequest()
        slo = self.slo_config or SloConfigRequest()
        if decision.policy == "CARBON_FIRST" and not carbon.enabled:
            raise ValueError("CARBON_FIRST requires carbon accounting to be enabled")
        if not carbon.enabled and (
            slo.maxCarbonPerTaskGco2 is not None
            or slo.maxOperationalCarbonRateGco2PerHour is not None
        ):
            raise ValueError("carbon SLOs require carbon accounting to be enabled")
        if self.device_classes:
            total = sum(spec.percentage for spec in self.device_classes.values())
            if total != 100:
                raise ValueError(
                    f"device class percentages must sum to 100; received {total}"
                )
        if self.applications:
            usage_total = sum(
                application.usagePercentage for application in self.applications
            )
            if abs(usage_total - 100.0) > 1e-6:
                raise ValueError(
                    f"application usage percentages must sum to 100; received {usage_total:g}"
                )
        if self.providers:
            if len(self.providers) != 2:
                raise ValueError(
                    "The validated provider experiment currently requires exactly two providers"
                )
            ids = [provider.id for provider in self.providers]
            if len(ids) != len(set(ids)):
                raise ValueError("Provider ids must be unique")
            configured_servers = sum(
                provider.serverCount for provider in self.providers
            )
            if configured_servers != self.server_count:
                raise ValueError(
                    "Provider server counts must sum to server_count; "
                    f"received {configured_servers} and {self.server_count}"
                )
            broker = self.broker_config or BrokerConfigRequest()
            if not broker.enabled:
                raise ValueError(
                    "Explicit providers require the global SLO-aware broker"
                )
            if (
                broker.requireSymmetricInfrastructure
                and len({provider.serverCount for provider in self.providers}) != 1
            ):
                raise ValueError(
                    "Symmetric providers must have equal Edge server counts"
                )
        if self.heterogeneous and self.hetero_configs:
            class_total = sum(spec.count for spec in self.hetero_configs.values())
            if class_total != self.server_count:
                raise ValueError(
                    "Heterogeneous class counts must sum to server_count; "
                    f"received {class_total} and {self.server_count}"
                )
            broker = self.broker_config or BrokerConfigRequest()
            if self.providers and broker.requireSymmetricInfrastructure:
                odd_classes = sorted(
                    name
                    for name, spec in self.hetero_configs.items()
                    if spec.count % 2 != 0
                )
                if odd_classes:
                    raise ValueError(
                        "Symmetric providers require even counts for every server class: "
                        + ", ".join(odd_classes)
                    )
        if self.placement:
            for zone in self.placement.devices.zones:
                if (
                    zone.x - zone.radius < 0
                    or zone.x + zone.radius > self.map_width
                    or zone.y - zone.radius < 0
                    or zone.y + zone.radius > self.map_length
                ):
                    raise ValueError(
                        f"device zone {zone.id!r} must fit inside the configured map"
                    )
            for site in self.placement.edgeSites:
                if site.x > self.map_width or site.y > self.map_length:
                    raise ValueError(
                        f"Edge site {site.id!r} lies outside the configured map"
                    )
            if self.placement.edgeSites:
                placed_servers = sum(
                    site.serverCount for site in self.placement.edgeSites
                )
                if placed_servers != self.server_count:
                    raise ValueError(
                        "Edge site server counts must sum to server_count; "
                        f"received {placed_servers} and {self.server_count}"
                    )
            site_ids = {site.id for site in self.placement.edgeSites}
            provider_ids = {provider.id for provider in self.providers or []}
            for region in self.placement.cloudRegions:
                if region.gatewaySiteId and region.gatewaySiteId not in site_ids:
                    raise ValueError(
                        f"Cloud region {region.id!r} references unknown gateway site "
                        f"{region.gatewaySiteId!r}"
                    )
                if self.providers and region.providerId not in provider_ids:
                    raise ValueError(
                        f"Cloud region {region.id!r} must select a configured provider"
                    )
            if self.placement.cloudRegions:
                expected_clouds = self.cloud_config.count if self.cloud_config else 0
                placed_clouds = sum(
                    region.serverCount for region in self.placement.cloudRegions
                )
                if placed_clouds != expected_clouds:
                    raise ValueError(
                        "Cloud region server counts must match cloud_config.count; "
                        f"received {placed_clouds} and {expected_clouds}"
                    )
        return self


# Legacy store for live metrics - now backed by metrics_manager
# Keeping for backwards compatibility but metrics_manager is the source of truth
LIVE_METRICS: Dict[str, List[dict]] = {}


class LiveMetricsUpdate(BaseModel):
    metrics: List[dict]


from pydantic import Field
from pydantic.alias_generators import to_camel


class TargetCheckRequest(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, from_attributes=True
    )

    name: Optional[str] = None
    mode: Literal["local", "remote"] = "local"
    access_method: Literal["ssh"] = "ssh"
    bastion_host: Optional[str] = None
    bastion_port: int = 22
    bastion_user: Optional[str] = None
    target_host: Optional[str] = None
    target_user: Optional[str] = None
    ssh_key_path: Optional[str] = None
    remote_dir: Optional[str] = ""
    use_ssh_config: bool = (
        False  # When True, target_host is SSH config Host alias (e.g. compute-example)
    )
    docker_image: Optional[str] = None
    container_image: Optional[str] = None
    container_digest: Optional[str] = Field(
        default=None,
        pattern=r"^(?:sha256:)?[0-9a-fA-F]{64}$",
    )
    use_sudo: bool = (
        True  # Default to True for remote targets since Docker typically requires sudo
    )
    container_runtime: Optional[str] = "docker"
    remote_scheduler: Optional[str] = "direct"
    apptainer_sif_path: Optional[str] = None
    apptainer_sif_sha256: Optional[str] = Field(
        default=None,
        pattern=r"^(?:sha256:)?[0-9a-fA-F]{64}$",
    )
    runtime_artifact_cache_dir: Optional[str] = None
    runtime_artifact_allow_mutable: bool = False
    apptainer_authfile: Optional[str] = None
    apptainer_executable: Optional[str] = None

    @field_validator("container_digest", "apptainer_sif_sha256", mode="before")
    @classmethod
    def normalize_optional_digest(cls, value: Any) -> Any:
        """Keep target checks compatible with forms that submit blank fields."""
        if isinstance(value, str):
            normalized = value.strip()
            return normalized or None
        return value


async def _run_subprocess(
    command: List[str], timeout_sec: float = 12.0
) -> Dict[str, Any]:
    """Run subprocess command and return rc/stdout/stderr safely."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await communicate_with_timeout(proc, timeout=timeout_sec)
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": stdout.decode("utf-8", errors="replace"),
            "stderr": stderr.decode("utf-8", errors="replace"),
        }
    except asyncio.TimeoutError:
        return {
            "ok": False,
            "returncode": -1,
            "stdout": "",
            "stderr": "Command timed out",
        }
    except Exception as e:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": str(e)}


def _parse_probe_output(output: str) -> Dict[str, str]:
    """Parse KEY=VALUE lines from probe output."""
    parsed: Dict[str, str] = {}
    for raw in output.splitlines():
        line = raw.strip()
        if "=" not in line:
            continue
        try:
            key, value = line.split("=", 1)
            parsed[key.strip()] = value.strip()
        except ValueError:
            continue
    return parsed


def _get_local_specs_sync() -> tuple:
    """Sync helper to get CPU/memory (may block)."""
    try:
        import psutil  # type: ignore

        mem_bytes = int(psutil.virtual_memory().total)
        cpu_cores = int(psutil.cpu_count(logical=True) or 0)
        return mem_bytes, cpu_cores
    except Exception:
        return 0, os.cpu_count() or 0


async def _probe_local_target() -> Dict[str, Any]:
    """Collect local machine reachability and basic specs."""
    print("DEBUG: _probe_local_target started")
    import platform

    loop = asyncio.get_event_loop()
    mem_bytes, cpu_cores = 0, os.cpu_count() or 0
    try:
        print("DEBUG: fetching local specs sync")
        results = await asyncio.wait_for(
            loop.run_in_executor(None, _get_local_specs_sync),
            timeout=5.0,
        )
        mem_bytes, cpu_cores = results
        print(f"DEBUG: got local specs: {results}")
    except Exception as e:
        print(f"DEBUG: local specs failed: {e}")
        pass

    try:
        print("DEBUG: checking docker version")
        docker_check = await _run_subprocess(["docker", "--version"], timeout_sec=5.0)
        docker_version = (
            docker_check["stdout"].strip() if docker_check["ok"] else "not-available"
        )
        print(f"DEBUG: docker version: {docker_version}")
    except Exception as e:
        print(f"DEBUG: docker check failed: {e}")
        docker_version = "not-available"

    return {
        "reachable": True,
        "status": "online",
        "specs": {
            "hostname": platform.node(),
            "os": f"{platform.system()} {platform.release()}",
            "cpu_cores": cpu_cores,
            "memory_bytes": mem_bytes,
            "docker": docker_version,
        },
        "message": "Local backend is reachable",
    }


async def _probe_remote_target(req: TargetCheckRequest) -> Dict[str, Any]:
    """Probe remote target over SSH and return reachability + specs."""
    if not req.target_host:
        return {
            "reachable": False,
            "status": "offline",
            "specs": {},
            "message": "Missing target_host for remote target",
        }

    sudo_pfx = "sudo -n " if req.use_sudo else ""
    runtime = (req.container_runtime or "docker").strip().lower()
    scheduler = (req.remote_scheduler or "direct").strip().lower()
    image_check = req.container_image or req.docker_image or ""
    docker_image_check = image_check
    if runtime == "docker" and image_check:
        try:
            docker_image_check, _ = resolve_docker_reference(
                image_check, req.container_digest
            )
            image_check = docker_image_check
        except RuntimeArtifactError as exc:
            return {
                "reachable": False,
                "status": "invalid",
                "specs": {},
                "message": str(exc),
            }
    if runtime == "apptainer":
        source = req.container_image or ""
        if source:
            try:
                artifact = resolve_apptainer_artifact(
                    remote_root=req.remote_dir or "/tmp/ces_jobs",
                    source=source,
                    requested_sif_path=req.apptainer_sif_path,
                    expected_sif_sha256=req.apptainer_sif_sha256,
                    artifact_cache_dir=req.runtime_artifact_cache_dir,
                    authfile=req.apptainer_authfile,
                    allow_mutable_source=req.runtime_artifact_allow_mutable,
                )
                image_check = artifact.sif_path
            except RuntimeArtifactError as exc:
                return {
                    "reachable": False,
                    "status": "invalid",
                    "specs": {},
                    "message": str(exc),
                }
        else:
            image_check = req.apptainer_sif_path or ""

    remote_probe = (
        "echo HOSTNAME=$(hostname); "
        "echo OS=$(uname -sr); "
        "echo CPU_CORES=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN || echo 0); "
        "echo MEM_KB=$(awk '/MemTotal/ {print $2}' /proc/meminfo 2>/dev/null || echo 0); "
        "if command -v docker >/dev/null 2>&1; then "
        "echo DOCKER=$(docker --version); "
        "else echo DOCKER=not-installed; fi; "
        "if command -v tmux >/dev/null 2>&1; then "
        "echo TMUX=$(tmux -V); "
        "else echo TMUX=not-installed; fi; "
        'APPTAINER_BIN=""; '
        'if [ -n "$CHECK_APPTAINER_CMD" ] && command -v "$CHECK_APPTAINER_CMD" >/dev/null 2>&1; then APPTAINER_BIN="$CHECK_APPTAINER_CMD"; fi; '
        'if [ -z "$APPTAINER_BIN" ]; then for c in apptainer singularity appcontainer; do command -v "$c" >/dev/null 2>&1 && APPTAINER_BIN="$c" && break; done; fi; '
        'if [ -n "$APPTAINER_BIN" ]; then echo APPTAINER=$($APPTAINER_BIN --version 2>/dev/null | head -n1); else echo APPTAINER=not-installed; fi; '
        "if command -v sbatch >/dev/null 2>&1; then echo SLURM_SBATCH=$(command -v sbatch); else echo SLURM_SBATCH=not-installed; fi; "
        "if command -v squeue >/dev/null 2>&1; then echo SLURM_SQUEUE=$(command -v squeue); else echo SLURM_SQUEUE=not-installed; fi; "
        'if [ "$CHECK_RUNTIME" = "docker" ] && [ -n "$CHECK_IMAGE" ]; then '
        f'if {sudo_pfx}docker image inspect "$CHECK_DOCKER_IMAGE" >/dev/null 2>&1; then '
        "echo IMAGE_FOUND=yes; else echo IMAGE_FOUND=no; fi; "
        'elif [ "$CHECK_RUNTIME" = "apptainer" ] && [ -n "$CHECK_IMAGE" ]; then '
        'if [ -f "$CHECK_IMAGE" ]; then echo IMAGE_FOUND=yes; else echo IMAGE_FOUND=no; fi; '
        "else echo IMAGE_FOUND=n/a; fi"
    )
    env_prefix = (
        f"export CHECK_RUNTIME={shlex.quote(runtime)}; "
        f"export CHECK_SCHEDULER={shlex.quote(scheduler)}; "
        f"export CHECK_IMAGE={shlex.quote(image_check)}; "
        f"export CHECK_DOCKER_IMAGE={shlex.quote(docker_image_check)}; "
        f"export CHECK_APPTAINER_CMD={shlex.quote(req.apptainer_executable or '')};"
    )

    if req.use_ssh_config:
        # Use SSH config Host alias (e.g. compute-example) - config provides ProxyJump, User, IdentityFile
        ssh_cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=15",
            "-o",
            "StrictHostKeyChecking=accept-new",
            req.target_host,
            f"{env_prefix} {remote_probe}",
        ]
    else:
        if not req.target_user:
            return {
                "reachable": False,
                "status": "offline",
                "specs": {},
                "message": "Missing target_user for remote target (or enable 'Use SSH config host')",
            }
        ssh_cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=15",
            "-o",
            "StrictHostKeyChecking=accept-new",
        ]
        if req.ssh_key_path:
            ssh_cmd.extend(["-i", os.path.expanduser(req.ssh_key_path)])
        if req.bastion_host and req.bastion_user:
            jump = f"{req.bastion_user}@{req.bastion_host}:{req.bastion_port}"
            ssh_cmd.extend(["-J", jump])
        target = f"{req.target_user}@{req.target_host}"
        ssh_cmd.extend([target, f"{env_prefix} {remote_probe}"])

    print(f"DEBUG: running SSH probe: {' '.join(ssh_cmd)}")
    result = await _run_subprocess(ssh_cmd, timeout_sec=45.0)
    if not result["ok"]:
        err = result["stderr"].strip() or result["stdout"].strip() or "SSH probe failed"
        # If the error is about port, it often means the port is wrong in manual mode
        if (
            "Connection refused" in err
            and not req.use_ssh_config
            and req.bastion_port == 22
        ):
            err += " (Check if bastion port 222 should be used instead of 22)"

        return {
            "reachable": False,
            "status": "offline",
            "specs": {},
            "message": err,
        }

    parsed = _parse_probe_output(result["stdout"])
    try:
        mem_kb_str = parsed.get("MEM_KB", "0")
        if not mem_kb_str or mem_kb_str == "0":
            mem_kb = 0
        else:
            # Handle cases where output might have units or extra spaces
            mem_kb_match = re.search(r"(\d+)", mem_kb_str)
            mem_kb = int(mem_kb_match.group(1)) if mem_kb_match else 0
    except Exception:
        mem_kb = 0

    try:
        cpu_cores_str = parsed.get("CPU_CORES", "0")
        cpu_cores = (
            int(re.search(r"(\d+)", cpu_cores_str).group(1))
            if re.search(r"(\d+)", cpu_cores_str)
            else 0
        )
    except Exception:
        cpu_cores = 0

    specs = {
        "hostname": parsed.get("HOSTNAME", req.target_host),
        "os": parsed.get("OS", "unknown"),
        "cpu_cores": cpu_cores,
        "memory_bytes": mem_kb * 1024,
        "docker": parsed.get("DOCKER", "unknown"),
        "tmux": parsed.get("TMUX", "unknown"),
        "apptainer": parsed.get("APPTAINER", "unknown"),
        "slurm_sbatch": parsed.get("SLURM_SBATCH", "unknown"),
        "slurm_squeue": parsed.get("SLURM_SQUEUE", "unknown"),
        "container_runtime": runtime,
        "remote_scheduler": scheduler,
        "image_found": parsed.get("IMAGE_FOUND", "n/a"),
        "target_host": req.target_host,
        "target_user": req.target_user or "",
        "bastion_host": req.bastion_host or "",
    }
    readiness_error = ""
    if runtime == "apptainer" and parsed.get("APPTAINER") == "not-installed":
        readiness_error = "Apptainer is not installed on the target"
    elif scheduler == "slurm" and parsed.get("SLURM_SBATCH") == "not-installed":
        readiness_error = "Slurm sbatch is not installed on the target"
    elif (
        runtime == "apptainer"
        and parsed.get("IMAGE_FOUND") == "no"
        and not str(req.container_image or "").strip()
    ):
        readiness_error = (
            "The system-managed SIF is not cached and no registry source is configured; "
            "configure CES_APPTAINER_SOURCE on the backend or stage the centrally named SIF"
        )
    if readiness_error:
        return {
            "reachable": False,
            "status": "not-ready",
            "specs": specs,
            "message": readiness_error,
        }
    return {
        "reachable": True,
        "status": "online",
        "specs": specs,
        "message": "Remote target is reachable over SSH"
        + (
            " (runtime will materialize on first run)"
            if parsed.get("IMAGE_FOUND") == "no"
            else ""
        ),
    }


@app.post("/api/experiments/{exp_id}/metrics")
async def post_live_metrics(exp_id: str, update: LiveMetricsUpdate):
    """Receives real-time metrics from the Java simulation engine."""
    # Store in legacy dict for backwards compatibility
    LIVE_METRICS[exp_id] = update.metrics

    # Also update the metrics manager (primary source)
    metrics_manager.update_metrics(exp_id, update.metrics)

    return {"status": "success"}


@app.get("/api/experiments/{exp_id}/objectives")
async def get_experiment_objective_timeseries(exp_id: str):
    """
    Get objective-function time series (edge profit and average user utility)
    for a single experiment.

    Data is sourced from the persistent `experiment_metrics` table so that
    completed simulations can still be visualised in the UI.
    """
    try:
        points = await get_metrics_timeseries(exp_id)
    except Exception as e:
        return {"status": "error", "message": str(e), "data": []}

    if not points:
        return {"status": "pending", "data": []}

    data = [
        {
            "sim_time": p["sim_time"],
            "edge_profit": p.get("edge_profit"),
            "marginal_profit": p.get("marginal_profit"),
            "cumulative_net_profit": p.get("cumulative_net_profit"),
            "user_utility": p.get("user_utility"),
            "active_ues": p.get("active_ues"),
            # Legacy field support for old frontend if needed
            "time": p["sim_time"],
            "profit": p.get("edge_profit"),
            "avgUserUtility": p.get("user_utility"),
        }
        for p in points
    ]

    return {"status": "success", "data": data}


async def _sync_redis_to_metrics():
    """
    Mirror Redis Streams metrics frames into metrics_manager cache.

    The worker writes metrics via Redis Streams (`XADD` on `metrics:<exp_id>`),
    so this task uses `XREAD` instead of Pub/Sub to keep the in-memory cache
    consistent with the canonical stream transport.
    """
    r = metrics_streamer.get_async_redis()
    # stream key -> last seen stream ID
    last_ids: Dict[str, str] = {}

    while not SYNC_STOP_EVENT.is_set():
        try:
            active = await get_experiments_by_statuses(["running", "queued"], limit=500)
            active_ids = [exp["id"] for exp in active if exp.get("id")]
            desired_streams: Dict[str, str] = {
                f"metrics:{exp_id}": last_ids.get(f"metrics:{exp_id}", "0")
                for exp_id in active_ids
            }

            # Drop stale stream cursors.
            for stream_key in list(last_ids.keys()):
                if stream_key not in desired_streams:
                    last_ids.pop(stream_key, None)

            if not desired_streams:
                await asyncio.sleep(1.0)
                continue

            result = await r.xread(
                streams=desired_streams,
                count=200,
                block=1000,
            )

            if not result:
                continue

            for stream_name, messages in result:
                exp_id = (
                    stream_name.split(":", 1)[1] if ":" in stream_name else stream_name
                )
                for msg_id, fields in messages:
                    last_ids[stream_name] = msg_id
                    try:
                        data = json.loads(fields.get("data", "{}"))
                    except Exception:
                        continue

                    if data.get("type") != "metrics":
                        continue

                    sim_time = data.get("sim_time", data.get("SimTime"))
                    # Skip progress-only frames that don't carry metric samples.
                    if sim_time is None:
                        continue

                    # Pass all fields through — metrics_manager handles both naming conventions
                    point = {
                        "sim_time": sim_time,
                        "tasks_sent": data.get(
                            "tasks_sent", data.get("total_tasks", 0)
                        ),
                        "tasks_failed": data.get(
                            "tasks_failed", data.get("failed_delay_tasks", 0)
                        ),
                        "offloaded_tasks": data.get("offloaded_tasks", 0),
                        "executed_count": data.get("executed_count", 0),
                        "execution_delay": data.get(
                            "execution_delay", data.get("total_execution_delay", 0.0)
                        ),
                        "waiting_time": data.get(
                            "waiting_time", data.get("total_waiting_time", 0.0)
                        ),
                        "energy_wh": data.get(
                            "energy_wh", data.get("energy_consumption", 0.0)
                        ),
                        "energy_cloud_wh": data.get("energy_cloud_wh", 0.0),
                        "energy_edge_wh": data.get("energy_edge_wh", 0.0),
                        "energy_mist_wh": data.get("energy_mist_wh", 0.0),
                        "avg_cpu_usage": data.get(
                            "avg_cpu_usage", data.get("avgCpuUsage", 0.0)
                        ),
                        "avg_cpu_usage_edge": data.get(
                            "avg_cpu_usage_edge", data.get("avgCpuUsageEdge", 0.0)
                        ),
                        "edge_profit": data.get("edge_profit"),
                        "marginal_profit": data.get("marginal_profit"),
                        "cumulative_net_profit": data.get("cumulative_net_profit"),
                        "user_utility": data.get(
                            "user_utility", data.get("avg_user_utility")
                        ),
                        "active_ues": data.get("active_ues"),
                        "tasks_cloud": data.get("tasks_cloud", 0),
                        "tasks_cloud_ok": data.get("tasks_cloud_ok", 0),
                        "tasks_edge": data.get("tasks_edge", 0),
                        "tasks_edge_ok": data.get("tasks_edge_ok", 0),
                        "tasks_mist": data.get("tasks_mist", 0),
                        "tasks_mist_ok": data.get("tasks_mist_ok", 0),
                        "network_usage": data.get("network_usage", 0.0),
                        "total_network_traffic_mb": data.get(
                            "total_network_traffic_mb", 0.0
                        ),
                        "avg_bandwidth_mbps": data.get("avg_bandwidth_mbps", 0.0),
                        "progress": data.get("progress", 0.0),
                    }
                    metrics_manager.add_timeseries_point(exp_id, point)

                    if data.get("edge_profit") is not None:
                        metrics_manager.add_profit_point(
                            exp_id, float(sim_time), float(data["edge_profit"])
                        )

                    utility_value = data.get(
                        "user_utility", data.get("avg_user_utility")
                    )
                    if utility_value is not None:
                        metrics_manager.add_utility_point(
                            exp_id, float(sim_time), float(utility_value)
                        )

        except Exception as e:
            print(f"Error in stream metrics sync loop: {e}", flush=True)
            await asyncio.sleep(1.0)


@app.get("/")
async def read_root():
    return {"status": "CES Backend is running"}


@app.get("/api/runtime/status")
async def runtime_status(request: Request):
    """Return browser-visible backend identity and local runtime health."""
    return await get_runtime_status(request)


def _resolve_or_400(data: dict):
    """Resolve a request, reporting configurations the resolver rejects as 400."""
    try:
        return resolve_configuration(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/config/preview")
async def preview_topology(req: ConfigRequest):
    data = req.model_dump(exclude_none=True)
    _hydrate_runtime_artifact_defaults(data)
    resolved = _resolve_or_400(data)
    data = topology_service.preview_from_java_config(resolved.java_config)
    return {"status": "success", "data": data}


@app.post("/api/config/generate")
async def generate_config(req: ConfigRequest):
    """
    Generate a full JSON topology configuration from a topology request.

    Replaces the legacy XML generation endpoint.  Returns the same JSON
    structure that Java's JsonConfigLoader consumes, plus a convenience
    ``infrastructure`` dict that callers can inspect for node/link counts.
    """
    # Optional request fields are represented as ``None`` by Pydantic. The
    # adapter treats a missing section as "use defaults", so omit unset
    # optionals instead of passing values that cannot be unpacked as mappings.
    data = req.model_dump(exclude_none=True)
    _validate_remote_config(data)
    _hydrate_runtime_artifact_defaults(data)
    _hydrate_slurm_defaults(data)
    _validate_publication_runtime_config(data)
    resolved = _resolve_or_400(data)
    java_json = resolved.java_config
    infra = java_json["infrastructure"]

    return {
        "status": "success",
        "config": java_json,
        "evidence": {
            "schema_version": str(java_json.get("version", "unknown")),
            "config_sha256": resolved.sha256,
            "canonicalization": "json-sort-keys-v1",
            "node_count": len(infra.get("nodes", [])),
            "link_count": len(infra.get("links", [])),
            "server_count": req.server_count,
        },
        # Legacy-friendly aliases so existing callers can introspect
        "infrastructure": {
            "nodes": infra.get("nodes", []),
            "links": infra.get("links", []),
            "serverClasses": infra.get("serverClasses", {}),
            "nodeCount": len(infra.get("nodes", [])),
            "linkCount": len(infra.get("links", [])),
            "serverCount": req.server_count,
        },
    }


class ConfigPayload(BaseModel):
    """Request model for JSON configuration."""

    config: dict


@app.post("/api/config/validate")
async def validate_config(req: ConfigPayload):
    """
    Validate a configuration against the schema.

    Returns validation status and any errors.
    """
    is_valid, error = ConfigAdapter.validate(req.config)
    if is_valid:
        return {"status": "success", "valid": True, "message": "Configuration is valid"}
    else:
        return {"status": "error", "valid": False, "message": error}


@app.post("/api/config/convert")
async def convert_config(req: ConfigPayload):
    """
    Convert configuration between formats.

    Accepts either legacy or new format and returns both formats.
    """
    try:
        config = ConfigAdapter.from_dict(req.config)
        return {
            "status": "success",
            "config": json.loads(ConfigAdapter.to_json_for_java(config)),
            "legacy": ConfigAdapter.to_legacy_dict(config),
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/config/schema")
async def get_config_schema():
    """
    Get the live request schema used by preview, generation, and queued runs.
    """
    return {
        "status": "success",
        "schema": ConfigRequest.model_json_schema(),
        "resolved_config_note": (
            "POST /api/config/generate to resolve this request into the immutable JSON "
            "consumed by the Java --config CLI."
        ),
    }


@app.post("/api/targets/check")
async def check_backend_target(req: TargetCheckRequest):
    """
    Check if a backend target is reachable and return basic machine specs.

    Security note: remote access intentionally supports SSH key-based access only.
    """
    print(f"DEBUG: check_backend_target requested: {req}")
    try:
        if req.mode == "local":
            print("DEBUG: probing local target")
            result = await asyncio.wait_for(_probe_local_target(), timeout=12.0)
        else:
            print(f"DEBUG: probing remote target: {req.target_host}")
            result = await asyncio.wait_for(_probe_remote_target(req), timeout=60.0)
    except asyncio.TimeoutError:
        print("DEBUG: check_backend_target TIMEOUT")
        result = {
            "reachable": False,
            "status": "offline",
            "specs": {},
            "message": "Check timed out (local: 12s, remote: 60s)",
        }
    except Exception as e:
        print(f"DEBUG: check_backend_target ERROR: {e}")
        result = {
            "reachable": False,
            "status": "offline",
            "specs": {},
            "message": f"Check failed: {str(e)}",
        }

    print(f"DEBUG: check_backend_target returning: {result.get('reachable')}")
    return {
        "status": "success" if result.get("reachable") else "error",
        "data": {
            "name": req.name
            or ("Local" if req.mode == "local" else req.target_host or "Remote"),
            "mode": req.mode,
            "access_method": req.access_method,
            "reachable": result.get("reachable", False),
            "status": result.get("status", "offline"),
            "specs": result.get("specs", {}),
            "message": result.get("message", ""),
            "checked_at": pd.Timestamp.now(tz="UTC").isoformat(),
        },
    }


# Resource Estimation Endpoints


@app.post("/api/resources/estimate")
async def estimate_resources(req: ResourceEstimateRequest):
    """
    Estimate Docker container resources for a simulation configuration.

    Returns estimated memory, CPU, and storage requirements based on:
    - Pricing model (DDPG requires more resources)
    - Device count
    - Server count
    - Topology type
    - Load pattern
    - Duration and iterations
    """
    estimator = get_estimator()
    config = req.model_dump()
    spec = estimator.estimate(config)
    slurm_plan = build_slurm_resource_plan(config)

    return {
        "status": "success",
        "data": {
            "estimated": spec.to_dict(),
            "slurm_recommendation": slurm_plan,
            "tier": spec.tier.value,
            "confidence": spec.confidence,
            "warnings": spec.warnings,
        },
    }


@app.post("/api/resources/host")
async def get_host_resources(req: TargetCheckRequest):
    """
    Get available resources on the target host (local or remote).

    Args:
        req: Target configuration (mode, host, user, SSH etc.)

    Returns HostResources including total memory, CPU cores, and storage.
    """
    estimator = get_estimator()

    try:
        if req.mode == "local":
            host = await estimator.get_local_resources()
        else:
            # Probing remote target via SSH
            host = await estimator.get_remote_resources(
                target_host=req.target_host,
                target_user=req.target_user,
                ssh_key_path=req.ssh_key_path,
                bastion_host=req.bastion_host,
                bastion_user=req.bastion_user,
                bastion_port=req.bastion_port,
                use_ssh_config=req.use_ssh_config,
            )

        return {
            "status": "success",
            "data": {
                "available": host.to_dict(),
                "target": req.target_host or "local",
            },
        }
    except Exception as e:
        print(f"DEBUG: get_host_resources failed: {e}")
        return {
            "status": "error",
            "message": str(e),
        }


@app.get("/api/resources/host")
async def get_host_resources_legacy(target: str = "local"):
    """Backward-compatible read-only local resource probe.

    The structured POST form is required for remote SSH settings. The original
    GET contract remains useful for local readiness checks and older clients.
    """
    if target != "local":
        raise HTTPException(
            status_code=400,
            detail="Remote resource probes require POST /api/resources/host with an explicit target contract",
        )
    return await get_host_resources(TargetCheckRequest(mode="local"))


@app.post("/api/resources/validate")
async def validate_resources(req: ResourceValidateRequest):
    """
    Validate that requested resources are available on the target host.

    Checks if the requested memory, CPU, and storage can be allocated
    without exceeding safe thresholds (80% by default).
    """
    estimator = get_estimator()

    try:
        # Create ResourceSpec from request
        spec = ResourceSpec(
            memory_mb=req.requested.memory_mb,
            cpu_cores=req.requested.cpu_cores,
            storage_mb=req.requested.storage_mb,
        )

        # Get host resources
        if req.target == "local":
            host = await estimator.get_local_resources()
        else:
            return {
                "status": "error",
                "message": "Remote validation requires SSH configuration",
            }

        # Validate
        result = estimator.validate(spec, host)

        return {
            "status": "success",
            "data": {
                "valid": result.valid,
                "errors": result.errors,
                "warnings": result.warnings,
            },
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"Validation failed: {e}",
        }


@app.get("/api/resources/tiers")
async def get_resource_tiers():
    """
    Get available resource tier presets.

    Returns predefined resource configurations for common use cases:
    - minimal: For simple simulations (Load-Proportional, <500 devices)
    - standard: For typical workloads (Stackelberg/Lyapunov, <2000 devices)
    - training: For DDPG training (<5000 devices)
    - heavy: For large-scale simulations (10000+ devices)
    """
    tiers = {}
    for tier, spec in TIER_PRESETS.items():
        tiers[tier.value] = spec.to_dict()

    return {
        "status": "success",
        "data": {"tiers": tiers},
    }


@app.get("/api/config/defaults")
async def get_default_config():
    """
    Get the default configuration values (e.g. default docker image name, Apptainer SIF filename)
    shared across backend and frontend.
    """
    return {
        "status": "success",
        "data": {
            "default_docker_image": get_default_docker_image(),
            "default_apptainer_sif": get_default_apptainer_sif(),
            "runtime_artifacts": get_runtime_artifact_defaults(),
            "runtime_paths": get_runtime_paths(),
        },
    }


@app.post("/api/resources/preflight")
async def run_preflight_checks(req: ResourceEstimateRequest, target: str = "local"):
    """
    Run pre-flight checks before starting a simulation.

    Verifies:
    - Docker daemon is running
    - Required Docker image exists
    - Sufficient resources are available
    """
    checker = get_preflight_checker()

    config = req.model_dump()
    image_name = (
        os.getenv("CES_DOCKER_IMAGE")
        or os.getenv("EISIM_DOCKER_IMAGE")
        or get_default_docker_image()
    )

    results = await checker.run_all_checks(config, target, image_name)

    return {
        "status": "success" if results["passed"] else "error",
        "data": results,
    }


def _camel_key(key: str) -> str:
    parts = key.split("_")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


def _remote_submission_value(data: dict, key: str, default: Any = None) -> Any:
    val = data.get(key)
    if val is not None and val != "":
        return val
    bt = data.get("backend_target") or {}
    if not isinstance(bt, dict):
        return default
    for candidate in (key, _camel_key(key)):
        val = bt.get(candidate)
        if val is not None and val != "":
            return val
    return default


def _remote_submission_has_key(data: dict, key: str) -> bool:
    if key in data and data.get(key) is not None:
        return True
    bt = data.get("backend_target") or {}
    if not isinstance(bt, dict):
        return False
    return key in bt or _camel_key(key) in bt


def _set_remote_submission_value(data: dict, key: str, value: Any) -> None:
    data[key] = value
    bt = data.get("backend_target")
    if isinstance(bt, dict):
        bt[key] = value
        bt[_camel_key(key)] = value


def _minutes_to_slurm_time(total_minutes: int) -> str:
    total_minutes = max(15, int(total_minutes))
    days, rem = divmod(total_minutes, 24 * 60)
    hours, minutes = divmod(rem, 60)
    if days > 0:
        return f"{days}-{hours:02d}:{minutes:02d}:00"
    return f"{hours:02d}:{minutes:02d}:00"


def _estimate_slurm_walltime_minutes(config: dict) -> int:
    model = str(config.get("pricing_model") or "").upper()
    topology = str(config.get("topology") or "C").upper()
    servers = int(config.get("server_count") or 20)
    devices = int(config.get("device_count") or 1000)
    duration = int(config.get("duration") or 60)
    iterations = int(config.get("iterations") or 1)
    load_pattern = str(config.get("load_pattern") or "steady")

    if model == "DDPG":
        if topology == "D" and servers >= 100:
            minutes = 36 * 60
        elif servers >= 100:
            minutes = 24 * 60
        elif iterations >= 80:
            minutes = 18 * 60
        elif iterations >= 40:
            minutes = 12 * 60
        else:
            minutes = 8 * 60
    else:
        minutes = 4 * 60
        if servers >= 100 or devices >= 3000:
            minutes = 8 * 60
        if topology == "D":
            minutes = int(minutes * 1.5)

    if load_pattern in {"burst", "peak_hours", "random"}:
        minutes = int(minutes * 1.25)
    if duration > 60:
        minutes = int(minutes * min(2.0, duration / 60.0))

    return min(36 * 60, max(60, minutes))


def build_slurm_resource_plan(config: dict) -> dict:
    """
    Build a scheduler resource plan from the same workload inputs used for
    Docker resource estimation. Users can switch a Slurm target to manual mode
    and override these values.
    """
    resource_spec = config.get("resource_spec") or {}
    if config.get("resource_mode") == "manual" and isinstance(resource_spec, dict):
        cpu_cores = float(resource_spec.get("cpu_cores") or 1.0)
        memory_mb = int(resource_spec.get("memory_mb") or 8192)
        storage_mb = int(resource_spec.get("storage_mb") or 1024)
        tier = resource_spec.get("tier") or "manual"
        warnings = []
    else:
        spec = get_estimator().estimate(config)
        cpu_cores = float(spec.cpu_cores)
        memory_mb = int(spec.memory_mb)
        storage_mb = int(spec.storage_mb)
        tier = spec.tier.value
        warnings = list(spec.warnings)

    model = str(config.get("pricing_model") or "").upper()
    cpus = max(1, int(math.ceil(cpu_cores)))
    if model == "DDPG":
        cpus = max(cpus, 4)
    memory_mb = max(8192, memory_mb)
    target_host = str(_remote_submission_value(config, "target_host", "") or "").lower()
    is_roihu = "roihu" in target_host
    nvme_gb = 0 if is_roihu else max(10, int(math.ceil(storage_mb / 1024.0 * 1.5)))
    if is_roihu:
        warnings.append(
            "Roihu normal nodes use the implicit $TMPDIR allocation; no nvme GRES is requested."
        )

    return {
        "slurm_cpus": cpus,
        "slurm_mem_mb": memory_mb,
        "slurm_nvme_gb": nvme_gb,
        "slurm_time": _minutes_to_slurm_time(_estimate_slurm_walltime_minutes(config)),
        "resource_tier": tier,
        "warnings": warnings,
    }


def _hydrate_runtime_artifact_defaults(data: dict) -> None:
    """Resolve system-managed runtime fields without overriding explicit input."""
    mode = str(
        _remote_submission_value(data, "runtime_artifact_mode", "auto") or "auto"
    ).lower()
    if mode != "auto":
        return
    defaults = get_runtime_artifact_defaults()
    runtime = str(
        _remote_submission_value(data, "container_runtime", "docker") or "docker"
    ).lower()
    if runtime == "docker":
        if not _remote_submission_value(
            data, "container_image"
        ) and not _remote_submission_value(data, "docker_image"):
            image = defaults["remote_docker_image"]
            _set_remote_submission_value(data, "container_image", image)
            _set_remote_submission_value(data, "docker_image", image)
        if (
            not _remote_submission_value(data, "container_digest")
            and defaults["remote_docker_digest"]
        ):
            _set_remote_submission_value(
                data, "container_digest", defaults["remote_docker_digest"]
            )
        return

    if runtime != "apptainer":
        return
    source = _remote_submission_value(data, "container_image")
    sif_path = _remote_submission_value(data, "apptainer_sif_path")
    if not source and not sif_path:
        if defaults["apptainer_source"]:
            _set_remote_submission_value(
                data, "container_image", defaults["apptainer_source"]
            )
        elif defaults["apptainer_sif_path"]:
            _set_remote_submission_value(
                data, "apptainer_sif_path", defaults["apptainer_sif_path"]
            )
        else:
            remote_dir = str(
                _remote_submission_value(data, "remote_dir", "") or ""
            ).rstrip("/")
            if remote_dir:
                derived = posixpath.join(
                    remote_dir,
                    "images",
                    defaults["apptainer_sif_filename"],
                )
                _set_remote_submission_value(data, "apptainer_sif_path", derived)
    if (
        not _remote_submission_value(data, "apptainer_sif_sha256")
        and defaults["apptainer_sif_sha256"]
    ):
        _set_remote_submission_value(
            data, "apptainer_sif_sha256", defaults["apptainer_sif_sha256"]
        )
    if (
        not _remote_submission_value(data, "runtime_artifact_cache_dir")
        and defaults["runtime_artifact_cache_dir"]
    ):
        _set_remote_submission_value(
            data, "runtime_artifact_cache_dir", defaults["runtime_artifact_cache_dir"]
        )


def _hydrate_slurm_defaults(data: dict) -> None:
    if data.get("target") != "remote":
        return
    scheduler = (
        str(_remote_submission_value(data, "remote_scheduler", "direct") or "direct")
        .strip()
        .lower()
    )
    if scheduler != "slurm":
        return

    mode = (
        str(_remote_submission_value(data, "slurm_resource_mode", "auto") or "auto")
        .strip()
        .lower()
    )
    if mode == "manual":
        return

    plan = build_slurm_resource_plan(data)
    for key in ("slurm_cpus", "slurm_mem_mb", "slurm_nvme_gb", "slurm_time"):
        _set_remote_submission_value(data, key, plan[key])
    _set_remote_submission_value(data, "slurm_resource_mode", "auto")
    _set_remote_submission_value(data, "slurm_auto_resource_plan", plan)

    if not _remote_submission_value(data, "container_runtime"):
        _set_remote_submission_value(data, "container_runtime", "apptainer")
    if not _remote_submission_value(data, "slurm_workdir"):
        remote_dir = _remote_submission_value(data, "remote_dir", "")
        if remote_dir:
            _set_remote_submission_value(data, "slurm_workdir", remote_dir)
    if not _remote_submission_has_key(data, "slurm_gres_gpu"):
        model = str(data.get("pricing_model") or "").upper()
        _set_remote_submission_value(
            data, "slurm_gres_gpu", "v100:1" if model == "DDPG" else ""
        )


def _validate_remote_config(data: dict) -> None:
    """Validate required fields when target is remote."""
    target = data.get("target", "local")
    if target != "remote":
        return
    target_host = _remote_submission_value(data, "target_host")
    if not target_host:
        raise HTTPException(
            status_code=400,
            detail="target_host is required for remote execution. Configure it in Compute Target.",
        )
    remote_dir = _remote_submission_value(data, "remote_dir")
    if not remote_dir:
        raise HTTPException(
            status_code=400,
            detail="remote_dir is required for remote execution. Configure it in Compute Target.",
        )


def _validate_publication_runtime_config(data: dict) -> None:
    """Reject mutable or incomplete runtime identities before costly publication runs."""
    if not bool(data.get("publication_evidence_required", False)):
        return
    runtime = str(
        _remote_submission_value(data, "container_runtime", "docker") or "docker"
    ).lower()
    if bool(_remote_submission_value(data, "runtime_artifact_allow_mutable", False)):
        raise HTTPException(
            status_code=400,
            detail="Publication runs cannot enable runtime_artifact_allow_mutable.",
        )
    try:
        if runtime == "apptainer":
            digest = normalize_sha256(
                _remote_submission_value(data, "apptainer_sif_sha256", ""),
                field="apptainer_sif_sha256",
            )
            if not digest:
                raise RuntimeArtifactError(
                    "publication Apptainer runs require apptainer_sif_sha256"
                )
        elif runtime == "docker":
            image = (
                _remote_submission_value(data, "container_image", "")
                or _remote_submission_value(data, "docker_image", "")
                or get_default_docker_image()
            )
            _, digest = resolve_docker_reference(
                str(image), _remote_submission_value(data, "container_digest", "")
            )
            if not digest and not digest_from_reference(str(image)):
                raise RuntimeArtifactError(
                    "publication Docker runs require container_digest or an @sha256 image reference"
                )
        else:
            raise RuntimeArtifactError(
                f"unsupported publication container runtime: {runtime}"
            )
    except RuntimeArtifactError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/queue")
async def enqueue_experiment(req: ConfigRequest):
    # Excluding absent optionals is required because the config adapter treats
    # a missing section as "use defaults"; an explicit None is not a mapping.
    data = req.model_dump(exclude_none=True)
    # Map execution mode to action for the shell script mapping
    data["action"] = req.execution_mode

    _validate_remote_config(data)
    _hydrate_runtime_artifact_defaults(data)
    _hydrate_slurm_defaults(data)
    _validate_publication_runtime_config(data)

    if req.hetero_configs:
        data["hetero_configs"] = {
            k: v.model_dump() for k, v in req.hetero_configs.items()
        }
    if req.homo_config:
        data["homo_config"] = req.homo_config.model_dump()
    if req.ddpg_config:
        data["ddpg_config"] = req.ddpg_config.model_dump()
    if req.greedy_config:
        data["greedy_config"] = req.greedy_config.model_dump()
    if req.lyapunov_config:
        data["lyapunov_config"] = req.lyapunov_config.model_dump()

    # Handle resource configuration explicitly
    if req.resource_spec:
        data["resource_spec"] = req.resource_spec.model_dump()
    data["resource_mode"] = req.resource_mode

    if req.expected_config_sha256:
        reviewed = _resolve_or_400(data)
        if not hmac.compare_digest(req.expected_config_sha256, reviewed.sha256):
            raise HTTPException(
                status_code=409,
                detail=(
                    "The resolved configuration changed after review. "
                    "Review the experiment again before submitting."
                ),
            )
        # Persist the backend-confirmed value separately so the worker can
        # detect any later resolution drift before it starts a simulator.
        data["reviewed_config_sha256"] = reviewed.sha256

    # Enqueue exactly one experiment per request.
    # Iteration semantics are handled by the simulator configuration itself.
    exp_id = await queue_manager.enqueue_experiment(data)
    return {"exp_id": exp_id, "status": "queued"}


class BatchEnqueueRequest(BaseModel):
    """Request model for batch-enqueueing one experiment per pricing model."""

    topology: str = "C"
    server_count: int = 20
    heterogeneous: bool = False
    pricing_models: List[str]
    device_count: int = 1000
    duration: int = 60
    seed: int = 42
    resource_mode: str = "auto"
    resource_spec: Optional[ResourceSpecRequest] = None
    hetero_configs: Optional[Dict[str, HeteroConfig]] = None
    homo_config: Optional[HomoConfig] = None
    link_strategy: str = "tree"
    placement_strategy: str = "degree"
    map_length: int = 1100
    map_width: int = 1100
    coverage_radius: int = 45

    @field_validator("pricing_models")
    @classmethod
    def normalize_pricing_models(cls, values: List[str]) -> List[str]:
        normalized = [canonicalize_pricing_model(v) for v in values]
        invalid = [
            orig
            for orig, norm in zip(values, normalized)
            if norm not in PUBLIC_PRICING_MODELS
        ]
        if invalid:
            raise ValueError(f"Invalid pricing models: {invalid}")
        return [norm for norm in normalized if norm]


@app.post("/api/queue/batch")
async def batch_enqueue_experiments(req: BatchEnqueueRequest):
    """
    Enqueue one experiment for each pricing model in ``pricing_models``.

    Returns a list of experiment IDs (one per model) so the frontend can
    track all runs in a batch comparison.
    """
    base = req.dict(exclude={"pricing_models"})
    base["action"] = "both"

    if req.hetero_configs:
        base["hetero_configs"] = {
            k: v.model_dump() for k, v in req.hetero_configs.items()
        }
    if req.homo_config:
        base["homo_config"] = req.homo_config.model_dump()
    if req.resource_spec:
        base["resource_spec"] = req.resource_spec.model_dump()

    exp_ids = []
    for model in req.pricing_models:
        run_data = base.copy()
        run_data["pricing_model"] = model
        exp_id = await queue_manager.enqueue_experiment(run_data)
        exp_ids.append(exp_id)

    return {"exp_ids": exp_ids, "status": "batched_queued", "count": len(exp_ids)}


@app.get("/api/queue/batch-metrics")
async def get_batch_metrics(ids: str = ""):
    """
    Get status and summary metrics for multiple experiments at once.

    Used by TrainingDashboard to poll all experiments in a batch.
    """
    if not ids:
        return {"status": "success", "data": {}}

    exp_ids = [eid.strip() for eid in ids.split(",") if eid.strip()]
    result = {}

    for eid in exp_ids:
        experiment = await queue_manager.get_experiment_status(eid)
        if not experiment:
            continue

        status = experiment.get("status", "unknown")
        config = experiment.get("config", {})
        backend_target = config.get("backend_target") or {}
        if not isinstance(backend_target, dict):
            backend_target = {}

        entry: dict = {
            "status": status,
            "pricingModel": config.get("pricing_model", "N/A"),
            "duration": config.get("duration", 0),
            "successRate": 0.0,
            "avgExecutionDelay": 0.0,
            "energyConsumption": 0.0,
            # Enriched fields for dashboard filtering / display
            "topology": config.get("topology"),
            "serverCount": config.get("server_count"),
            "deviceCount": config.get("device_count"),
            "targetName": config.get("target_name")
            or backend_target.get("name")
            or backend_target.get("targetName"),
            "containerRuntime": config.get("container_runtime")
            or backend_target.get("containerRuntime"),
            "remoteScheduler": config.get("remote_scheduler")
            or backend_target.get("remoteScheduler"),
            "experimentName": config.get("experiment_name") or config.get("experiment"),
            "campaignName": config.get("campaign_name"),
            "executionMode": config.get("execution_mode") or config.get("mode"),
        }

        # Try to get live metrics from metrics_manager
        if metrics_manager.has_experiment(eid):
            summary = metrics_manager.get_summary(eid)
            if summary:
                entry["successRate"] = summary.get("successRate", 0.0)
                entry["avgExecutionDelay"] = summary.get("avgExecutionDelay", 0.0)
                entry["energyConsumption"] = summary.get("energyConsumption", 0.0)
        else:
            # Stream fallback when in-memory cache has not been populated yet.
            try:
                frames = await metrics_streamer.get_metrics_history(eid, count=2000)
                parsed = _build_live_from_stream_frames(frames)
                if parsed and parsed.get("summary"):
                    s = parsed["summary"]
                    entry["successRate"] = s.get("successRate", 0.0)
                    entry["avgExecutionDelay"] = s.get("avgExecutionDelay", 0.0)
                    entry["energyConsumption"] = s.get("energyConsumption", 0.0)
            except Exception:
                pass

        result[eid] = entry

    return {"status": "success", "data": result}


_SECRET_KEY_MARKERS = ("password", "secret", "token", "credential")


def _redact_secrets(value: Any) -> Any:
    """Return a copy with values under secret-like keys replaced by a marker."""
    if isinstance(value, dict):
        return {
            key: "<redacted>"
            if any(marker in str(key).lower() for marker in _SECRET_KEY_MARKERS)
            else _redact_secrets(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_secrets(item) for item in value]
    return value


@app.get("/api/queue")
async def list_experiments():
    return [
        {**experiment, "config": _redact_secrets(experiment.get("config"))}
        for experiment in await queue_manager.get_all_experiments()
    ]


@app.get("/api/queue/active")
async def get_active_experiments(limit: int = 2000):
    """Get IDs of currently running experiments."""
    try:
        safe_limit = max(1, min(int(limit), 5000))
        experiments = await get_experiments_by_statuses(
            ["running", "queued"], limit=safe_limit
        )
        active_ids = [exp.get("id") for exp in experiments if exp.get("id")]
    except Exception as e:
        print(f"Error fetching active experiments: {e}")
        active_ids = []
    return {"status": "success", "data": active_ids}


@app.get("/api/queue/active-status")
async def get_active_experiments_status(limit: int = 500):
    """Get status details for all running/queued experiments."""
    try:
        safe_limit = max(1, min(int(limit), 5000))
        experiments = await get_experiments_by_statuses(
            ["running", "queued"], limit=safe_limit
        )
    except Exception as e:
        print(f"Error fetching active status: {e}")
        return {"status": "success", "data": []}

    result = []
    for exp in experiments:
        config = exp.get("config", {})
        backend_target = config.get("backend_target") or {}
        if not isinstance(backend_target, dict):
            backend_target = {}
        container_id = exp.get("container_id") or ""
        remote_job_id = (
            container_id.split("slurm:", 1)[1].strip()
            if isinstance(container_id, str) and container_id.startswith("slurm:")
            else ""
        )
        target_name = (
            config.get("target_name")
            or backend_target.get("name")
            or backend_target.get("targetName")
        )
        result.append(
            {
                "id": exp.get("id"),
                "status": exp.get("status"),
                "pricingModel": config.get("pricing_model", "N/A"),
                "duration": config.get("duration", 0),
                "createdAt": exp.get("created_at"),
                "startedAt": exp.get("started_at"),
                "completedAt": exp.get("completed_at"),
                "loadPattern": config.get("load_pattern", "steady"),
                "targetName": target_name,
                "targetHost": config.get("target_host")
                or backend_target.get("targetHost")
                or backend_target.get("host"),
                "containerRuntime": config.get("container_runtime")
                or backend_target.get("containerRuntime"),
                "remoteScheduler": config.get("remote_scheduler")
                or backend_target.get("remoteScheduler"),
                "remoteJobId": remote_job_id,
                # Enriched fields for filtering / display
                "topology": config.get("topology"),
                "serverCount": config.get("server_count"),
                "deviceCount": config.get("device_count"),
                "heterogeneous": config.get("heterogeneous"),
                "executionMode": config.get("execution_mode") or config.get("mode"),
                "seed": config.get("seed"),
                "experimentName": config.get("experiment_name")
                or config.get("experiment"),
                "campaignName": config.get("campaign_name"),
                "batchId": config.get("batch_id") or config.get("batchId"),
            }
        )
    return {"status": "success", "data": result}


@app.get("/api/queue/stats")
@app.get("/api/queue/_stats")
async def get_queue_stats():
    """Get statistics about the current queue state."""
    return await queue_manager.get_queue_stats()


@app.get("/api/queue/{exp_id}")
async def get_experiment(exp_id: str):
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")
    experiment = dict(experiment)
    experiment["config"] = _redact_secrets(experiment.get("config"))
    _attach_queue_runtime_metadata(experiment)
    artifacts_dir = os.path.join(
        os.path.dirname(__file__), "data", "simulations", exp_id
    )
    experiment["container_log_file"] = os.path.join(
        os.path.dirname(__file__), "data", "container_logs", f"{exp_id}.log"
    )
    experiment["artifacts_dir"] = artifacts_dir
    experiment["artifacts_index_file"] = os.path.join(artifacts_dir, "artifacts.json")
    return experiment


def _attach_queue_runtime_metadata(experiment: Dict[str, Any]) -> None:
    """Expose truthful RQ state so queued runs do not look like broken streams."""
    experiment_id = str(experiment.get("id") or "")
    if not experiment_id:
        return
    try:
        experiment["queue_job_status"] = task_queue.get_job_status(experiment_id)
        experiment["queue_position"] = task_queue.get_job_queue_position(experiment_id)
        experiment["active_workers"] = task_queue.count_active_workers()
    except Exception:
        # Experiment metadata must remain available during a transient Redis
        # status failure; the fields are observability hints, not authority.
        experiment["queue_job_status"] = None
        experiment["queue_position"] = None
        experiment["active_workers"] = 0


def _container_log_file_path(exp_id: str) -> str:
    return os.path.join(
        os.path.dirname(__file__), "data", "container_logs", f"{exp_id}.log"
    )


def _read_container_log_tail(exp_id: str, limit: int = 10000) -> List[str]:
    """
    Read the last N lines from the host-side container log file.
    """
    safe_limit = max(1, min(int(limit), 100000))
    log_path = _container_log_file_path(exp_id)
    if not os.path.exists(log_path):
        return []
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            tail = deque((line.rstrip("\n") for line in f), maxlen=safe_limit)
        return list(tail)
    except Exception:
        return []


@app.get("/api/queue/{exp_id}/snapshot")
async def get_experiment_snapshot(exp_id: str):
    """
    Consolidated snapshot of experiment state for initial frontend hydration.
    Returns: meta, summary, logs, timeseries, profit — all in one response.
    The frontend should call this ONCE on mount, then rely on WebSocket for updates.
    """
    try:
        experiment = await queue_manager.get_experiment_status(exp_id)
    except Exception:
        from services.database import get_experiment

        experiment = await get_experiment(exp_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")

    experiment = dict(experiment)
    experiment["config"] = _redact_secrets(experiment.get("config"))
    _attach_queue_runtime_metadata(experiment)
    artifacts_dir = os.path.join(
        os.path.dirname(__file__), "data", "simulations", exp_id
    )
    experiment["container_log_file"] = _container_log_file_path(exp_id)
    experiment["artifacts_dir"] = artifacts_dir

    # Logs from Redis, with host-file fallback for historical runs.
    try:
        logs_list = await metrics_streamer.get_logs_for_experiment(exp_id, limit=10000)
    except Exception:
        logs_list = []
    if not logs_list:
        logs_list = _read_container_log_tail(exp_id, limit=10000)

    # Summary from metrics_manager (in-memory) or REST fallback
    summary = None
    if metrics_manager.has_experiment(exp_id):
        summary = metrics_manager.get_summary(exp_id)

    if not summary or summary.get("totalTasks", 0) == 0:
        # Fallback: try the /metrics endpoint logic
        try:
            resp = await get_experiment_metrics(exp_id)
            if resp.get("status") == "success":
                summary = resp["data"]
        except Exception:
            pass

    # Objectives timeseries from DB
    objectives = []
    try:
        points = await get_metrics_timeseries(exp_id)
        objectives = [
            {
                "sim_time": p["sim_time"],
                "edge_profit": p.get("edge_profit"),
                "marginal_profit": p.get("marginal_profit"),
                "cumulative_net_profit": p.get("cumulative_net_profit"),
                "user_utility": p.get("user_utility"),
                "active_ues": p.get("active_ues"),
            }
            for p in (points or [])
        ]
    except Exception:
        pass

    # Profit from metrics_manager or fallback
    profit = []
    if metrics_manager.has_experiment(exp_id):
        profit = metrics_manager.get_profit(exp_id) or []

    if not profit:
        try:
            resp = await get_experiment_profit(exp_id)
            if resp.get("status") == "success":
                profit = resp.get("data", [])
        except Exception:
            pass

    return {
        "meta": experiment,
        "logs": logs_list,
        "summary": summary,
        "objectives": objectives,
        "profit": profit,
    }


@app.get("/api/queue/{exp_id}/logs")
async def get_experiment_logs(exp_id: str, limit: int = 10000):
    """
    Get logs for an experiment from Redis Streams.

    Logs are now stored in Redis Streams for efficient real-time streaming.
    This endpoint retrieves log history from Redis.
    """
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment:
        return {"status": "not_found", "logs": []}

    # Get logs from Redis Streams, with host-file fallback for older runs.
    logs = await metrics_streamer.get_logs_for_experiment(exp_id, limit=limit)
    if not logs:
        logs = _read_container_log_tail(exp_id, limit=limit)
    return {"status": "success", "logs": logs}


@app.get("/api/queue/{exp_id}/failure-diagnostics")
async def get_experiment_failure_diagnostics(exp_id: str):
    """Return the durable automatic diagnosis without downloading logs."""
    from services import database
    from services.diagnostics import capture_failure_safely

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", exp_id):
        raise HTTPException(status_code=400, detail="Invalid experiment ID")
    experiment = await database.get_experiment(exp_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")
    if str(experiment.get("status", "")).lower() != "failed":
        return {"status": "not_failed", "data": None}
    report = await database.get_failure_diagnostics(exp_id)
    if not report or not report.get("capture", {}).get("live_attempted"):
        # Backfill historical failures and recover a capture interrupted by a restart.
        report = await capture_failure_safely(exp_id, include_live=True)
    if not report:
        return {"status": "pending", "data": None}
    return {
        "status": "ready",
        "data": {
            "failure": report["failure"],
            "collected_at": report["collected_at"],
            "first_captured_at": report.get("first_captured_at"),
            "capture": report["capture"],
        },
    }


@app.get("/api/queue/{exp_id}/diagnostics")
async def download_experiment_diagnostics(exp_id: str, request: Request):
    """Export troubleshooting evidence for any run, including failed admission."""
    from services.diagnostics import build_report
    from services import openshift_runner, database

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", exp_id):
        raise HTTPException(status_code=400, detail="Invalid experiment ID")
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")
    if str(experiment.get("status", "")).lower() == "failed":
        stored = await database.get_failure_diagnostics(exp_id)
        if stored:
            body = json.dumps(stored, indent=2, default=str)
            return Response(
                body,
                media_type="application/json",
                headers={
                    "Content-Disposition": f'attachment; filename="ces-diagnostics-{exp_id}.json"',
                    "Cache-Control": "no-store",
                },
            )
    experiment = dict(experiment)
    experiment["config"] = _redact_secrets(experiment.get("config"))
    _attach_queue_runtime_metadata(experiment)
    try:
        logs = await metrics_streamer.get_logs_for_experiment(exp_id, limit=10000)
    except Exception:
        logs = []
    if not logs:
        logs = _read_container_log_tail(exp_id, limit=10000)
    runtime = await get_runtime_status(request)
    quota = {"status": "not_applicable"}
    if openshift_runner.enabled():
        try:
            statuses = await asyncio.to_thread(
                openshift_runner._quota_statuses, openshift_runner._namespace()
            )
            quota = {
                "status": "success",
                "quotas": [{"name": name, **status} for name, status in statuses],
            }
        except Exception as exc:
            # An unavailable cluster must not prevent export of the original failure.
            quota = {"status": "unavailable", "message": str(exc)}
    body = json.dumps(
        build_report(experiment, logs, runtime, quota), indent=2, default=str
    )
    return Response(
        body,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="ces-diagnostics-{exp_id}.json"',
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/queue/{exp_id}/container-log-file")
async def get_container_log_file_info(exp_id: str):
    """
    Return host-side container log file path and optional tail for debugging.
    """
    log_path = _container_log_file_path(exp_id)
    exists = os.path.exists(log_path)
    tail: List[str] = []
    if exists:
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                tail = f.readlines()[-200:]
            tail = [line.rstrip("\n") for line in tail]
        except Exception:
            tail = []
    return {
        "status": "success",
        "data": {"path": log_path, "exists": exists, "tail": tail},
    }


@app.get("/api/queue/{exp_id}/artifacts")
async def get_experiment_artifacts_info(exp_id: str):
    """
    Return host-side artifact directory and key paths for convenient debugging access.
    """
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")

    artifacts_dir = os.path.join(
        os.path.dirname(__file__), "data", "simulations", exp_id
    )
    output_dirs = (
        experiment.get("output_dirs", []) if isinstance(experiment, dict) else []
    )

    entries: List[str] = []
    if os.path.isdir(artifacts_dir):
        try:
            entries = sorted(os.listdir(artifacts_dir))
        except Exception:
            entries = []

    return {
        "status": "success",
        "data": {
            "path": artifacts_dir,
            "exists": os.path.isdir(artifacts_dir),
            "entries": entries,
            "container_log_file": os.path.join(
                os.path.dirname(__file__), "data", "container_logs", f"{exp_id}.log"
            ),
            "output_dirs": output_dirs,
        },
    }


@app.get("/api/queue/{exp_id}/queue-summary")
async def get_experiment_queue_summary(exp_id: str):
    """Return overload-window queue evidence without loading raw samples."""
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")
    summaries = await get_queue_summaries(exp_id)
    return {
        "status": "success",
        "data": {
            "experiment_id": exp_id,
            "primary_measure": "queued_mi",
            "persistence_window": "configured peak-load interval only",
            "summaries": summaries,
        },
    }


_PORTABLE_RUN_EVIDENCE_FILES = (
    "provenance.json",
    "output_manifest.json",
    "run_metadata.json",
)


def _copy_portable_run_evidence(
    output_dirs: List[str],
    staging_root: str,
    *,
    publication_required: bool,
) -> int:
    """Copy run-root evidence omitted by the historical output-only archive.

    Queue tracking stores ``output/`` and ``models/`` paths, whereas immutable
    provenance lives in their parent run directory.  Publication downloads
    must contain both the scientific files and the records that bind them to
    source, runtime, and resolved configuration.
    """
    run_roots: List[str] = []
    seen: set[str] = set()
    for directory in output_dirs:
        if not directory:
            continue
        absolute = os.path.abspath(directory)
        candidate = (
            os.path.dirname(absolute)
            if os.path.basename(absolute) in {"output", "models"}
            else absolute
        )
        if candidate not in seen and os.path.isdir(candidate):
            seen.add(candidate)
            run_roots.append(candidate)

    copied = 0
    complete_roots = 0
    evidence_root = os.path.join(staging_root, "publication_evidence")
    for index, run_root in enumerate(run_roots, start=1):
        available = {
            name: os.path.join(run_root, name)
            for name in _PORTABLE_RUN_EVIDENCE_FILES
            if os.path.isfile(os.path.join(run_root, name))
        }
        if {"provenance.json", "output_manifest.json"}.issubset(available):
            complete_roots += 1
        if not available:
            continue
        destination = os.path.join(
            evidence_root,
            f"{index:02d}-{os.path.basename(run_root) or 'run'}",
        )
        os.makedirs(destination, exist_ok=False)
        for name, source in available.items():
            shutil.copy2(source, os.path.join(destination, name))
            copied += 1

    if publication_required and complete_roots != 1:
        raise HTTPException(
            status_code=409,
            detail=(
                "Publication archive requires exactly one run root containing "
                "provenance.json and output_manifest.json; "
                f"found {complete_roots}."
            ),
        )
    return copied


@app.get("/api/queue/{exp_id}/download")
async def download_experiment_outputs(exp_id: str):
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")

    if experiment.get("status") != "completed":
        raise HTTPException(
            status_code=400, detail="Experiment must be completed to download outputs"
        )

    output_dirs = experiment.get("output_dirs", [])
    if not output_dirs:
        raise HTTPException(
            status_code=404,
            detail="No output tracking information found for this experiment",
        )

    # Deduplicate output_dirs while preserving order
    seen = set()
    unique_dirs = []
    for d in output_dirs:
        if d and d not in seen:
            seen.add(d)
            unique_dirs.append(d)

    # Create a temporary directory to build the zip contents
    temp_dir = tempfile.mkdtemp(prefix=f"eisim_dl_{exp_id}_")

    try:
        # Copy all contents of output_dirs into the temp_dir
        total_files = 0
        for dir_path in unique_dirs:
            if os.path.exists(dir_path) and os.path.isdir(dir_path):
                # Copy tree into a subdirectory named after the original directory
                dest_path = os.path.join(temp_dir, os.path.basename(dir_path))
                if os.path.exists(dest_path):
                    shutil.rmtree(dest_path)
                shutil.copytree(dir_path, dest_path)
                # Count actual files (not directories) to verify content
                for root, dirs, files in os.walk(dest_path):
                    total_files += len(files)

        # Include experiment config JSON if available in artifacts dir
        artifacts_dir = os.path.join(
            os.path.dirname(__file__), "data", "simulations", exp_id
        )
        config_path = os.path.join(artifacts_dir, "experiment_config.json")
        if os.path.isfile(config_path):
            shutil.copy2(config_path, os.path.join(temp_dir, "experiment_config.json"))
            total_files += 1

        config = experiment.get("config") or {}
        if not isinstance(config, dict):
            config = {}
        total_files += _copy_portable_run_evidence(
            unique_dirs,
            temp_dir,
            publication_required=bool(
                config.get("publication_evidence_required", False)
            ),
        )

        if total_files == 0:
            raise HTTPException(
                status_code=404,
                detail="Output directories exist but contain no files. The simulation may have failed or been stopped early.",
            )

        # Create the ZIP archive at a unique path (concurrent downloads of one
        # experiment must not share a file) and delete it once it is sent.
        fd, zip_path = tempfile.mkstemp(prefix="eisim_simulation_", suffix=".zip")
        os.close(fd)
        try:
            shutil.make_archive(zip_path[: -len(".zip")], "zip", temp_dir)

            # Calculate SHA256 checksum
            sha256_hash = hashlib.sha256()
            with open(zip_path, "rb") as f:
                for chunk in iter(lambda: f.read(8192), b""):
                    sha256_hash.update(chunk)
            checksum = sha256_hash.hexdigest()
        except BaseException:
            os.remove(zip_path)
            raise

        # Return file with checksum header
        return FileResponse(
            path=zip_path,
            filename=f"eisim_simulation_{exp_id}.zip",
            media_type="application/zip",
            headers={"X-Checksum-SHA256": checksum},
            background=BackgroundTask(os.remove, zip_path),
        )

    finally:
        # Cleanup the temp directory used for staging
        if os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)


@app.get("/api/queue/{exp_id}/config")
async def download_experiment_config(exp_id: str):
    """Download the JSON configuration used to run this experiment."""
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")

    # Look for config in artifacts dir
    artifacts_dir = os.path.join(
        os.path.dirname(__file__), "data", "simulations", exp_id
    )
    config_path = os.path.join(artifacts_dir, "experiment_config.json")

    # Fallback: check symlinked config.json
    if not os.path.isfile(config_path):
        config_path = os.path.join(artifacts_dir, "config.json")
        if os.path.islink(config_path):
            config_path = os.path.realpath(config_path)

    if not os.path.isfile(config_path):
        raise HTTPException(
            status_code=404, detail="Configuration file not found for this experiment"
        )

    # Calculate checksum
    sha256_hash = hashlib.sha256()
    with open(config_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256_hash.update(chunk)
    checksum = sha256_hash.hexdigest()

    return FileResponse(
        path=config_path,
        filename=f"eisim_config_{exp_id}.json",
        media_type="application/json",
        headers={"X-Checksum-SHA256": checksum},
    )


@app.get("/api/queue/{exp_id}/summary-metrics")
async def get_experiment_summary_metrics(exp_id: str):
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")

    output_dirs = experiment.get("output_dirs", [])
    out_eval = _resolve_eval_output_dir(output_dirs)
    if not out_eval:
        return {"status": "pending", "data": {}}
    if not os.path.exists(out_eval):
        return {"status": "pending", "data": {}}

    subdirs = [
        os.path.join(out_eval, d)
        for d in os.listdir(out_eval)
        if os.path.isdir(os.path.join(out_eval, d))
    ]
    if not subdirs:
        return {"status": "pending", "data": {}}

    try:
        latest_run = max(subdirs, key=os.path.getmtime)
        csv_files = _get_summary_csv_files(latest_run)
        if not csv_files:
            return {"status": "pending", "data": {}}

        latest_csv = max(csv_files, key=os.path.getmtime)
        df = pd.read_csv(latest_csv)
        if df.empty:
            return {"status": "pending", "data": {}}

        row = df.iloc[0]
        total = _safe_int_num(row.get("Number of generated tasks", 0))
        successful = _safe_int_num(row.get("Tasks successfully executed", 0))

        return {
            "status": "success",
            "data": {
                "successRate": (successful / total * 100) if total > 0 else 0,
                "avgDelay": _safe_num(row.get("Average execution delay (s)", 0)),
                "energyConsumption": _safe_num(
                    row.get("Energy consumption of computing nodes (Wh)", 0)
                ),
                "profit": _safe_num(
                    row.get("Total Profit", row.get("Total profit", 0))
                ),
                "generatedTasks": total,
                "successfulTasks": successful,
            },
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/queue/{exp_id}/comparison")
async def get_experiment_comparison_data(exp_id: str, other_ids: str = ""):
    """Gets aggregate data for this exp_id and others for comparison."""
    all_ids = [exp_id]
    if other_ids:
        all_ids.extend(other_ids.split(","))

    results = {}
    for eid in all_ids:
        experiment = await queue_manager.get_experiment_status(eid)
        if not experiment:
            continue

        metrics = await get_experiment_summary_metrics(eid)
        profit_data = await get_experiment_profit(eid)

        results[eid] = {
            "config": experiment.get("config", {}),
            "metrics": metrics.get("data", {}),
            "profit": profit_data.get("data", []),
            "status": experiment.get("status"),
        }

    return {"status": "success", "data": results}


def is_run_completed(run_dir):
    """Check if a simulation run directory has completed successfully by looking for simulation result CSVs."""
    if not os.path.isdir(run_dir):
        return False
    # Check for Parallel or Sequential simulation CSV markers
    markers = glob.glob(os.path.join(run_dir, "Parallel_simulation_*.csv")) + glob.glob(
        os.path.join(run_dir, "Sequential_simulation.csv")
    )
    return len(markers) > 0


def _get_summary_csv_files(run_dir: str) -> List[str]:
    """Return summary CSV markers for completed runs (parallel or sequential mode)."""
    return glob.glob(os.path.join(run_dir, "Parallel_simulation_*.csv")) + glob.glob(
        os.path.join(run_dir, "Sequential_simulation.csv")
    )


def _run_dir_has_artifacts(run_dir: str) -> bool:
    """Return True when a directory looks like a concrete simulation run leaf."""
    if not os.path.isdir(run_dir):
        return False
    if _get_summary_csv_files(run_dir):
        return True
    if glob.glob(os.path.join(run_dir, "stress_test_metrics_*.csv")):
        return True
    return bool(glob.glob(os.path.join(run_dir, "Pricelogs_*")))


def _iter_immediate_subdirs(root_dir: str) -> List[str]:
    if not root_dir or not os.path.isdir(root_dir):
        return []
    try:
        return [
            os.path.join(root_dir, d)
            for d in os.listdir(root_dir)
            if os.path.isdir(os.path.join(root_dir, d))
        ]
    except Exception:
        return []


def _candidate_eval_run_dirs(eval_root: str) -> List[str]:
    """
    Return concrete run directories under an evaluation root.

    Supported layouts:
    - legacy flat: <eval_root>/run_1/Sequential_simulation.csv
    - staged DDPG: <output>/eval_final/<timestamp>/Sequential_simulation.csv
    - direct leaf:  <eval_root>/Sequential_simulation.csv
    """
    if not eval_root or not os.path.isdir(eval_root):
        return []

    candidates: List[str] = []
    seen = set()

    def _add(path: str) -> None:
        if path and path not in seen and _run_dir_has_artifacts(path):
            seen.add(path)
            candidates.append(path)

    _add(eval_root)
    for child in _iter_immediate_subdirs(eval_root):
        _add(child)
        for grandchild in _iter_immediate_subdirs(child):
            _add(grandchild)

    return candidates


def _resolve_eval_output_dir(output_dirs: List[str]) -> Optional[str]:
    """
    Resolve the most likely evaluation output directory from stored output_dirs.
    Handles legacy two-entry layouts and newer three-entry layouts.
    """
    if not output_dirs:
        return None

    # Prefer the historical eval slot when present.
    candidates: List[str] = []
    if len(output_dirs) > 1:
        candidates.append(output_dirs[1])
    candidates.extend(output_dirs)

    seen = set()
    for candidate in candidates:
        if not candidate or candidate in seen or not os.path.isdir(candidate):
            continue
        seen.add(candidate)
        eval_stage_dir = os.path.join(candidate, "eval_final")
        if os.path.isdir(eval_stage_dir):
            return eval_stage_dir
        if _run_dir_has_artifacts(candidate):
            return candidate
        for sd in _iter_immediate_subdirs(candidate):
            if os.path.basename(sd) == "eval_final":
                return sd
            if _run_dir_has_artifacts(sd):
                return candidate

    # Final fallback to first existing directory.
    for candidate in candidates:
        if candidate and os.path.isdir(candidate):
            return candidate
    return None


def _resolve_latest_eval_run_dir(
    output_dirs: List[str], *, include_incomplete: bool
) -> Optional[str]:
    """Resolve the most recent evaluation run leaf for GUI reads."""
    eval_root = _resolve_eval_output_dir(output_dirs)
    if not eval_root or not os.path.isdir(eval_root):
        return None

    run_dirs = _candidate_eval_run_dirs(eval_root)
    if not run_dirs:
        return None

    run_dirs.sort(key=os.path.getmtime, reverse=True)
    if include_incomplete:
        return run_dirs[0]

    for run_dir in run_dirs:
        if is_run_completed(run_dir):
            return run_dir
    return None


@app.get("/api/queue/{exp_id}/profit")
async def get_experiment_profit(exp_id: str):
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment or not experiment.get("output_dirs"):
        return {"status": "error", "message": "Experiment or output dirs not found"}

    is_active = experiment.get("status") == "running"
    if is_active and metrics_manager.has_experiment(exp_id):
        profit_data = metrics_manager.get_profit(exp_id)
        if profit_data:
            return {"status": "success", "data": profit_data}

    output_dirs = experiment.get("output_dirs", [])
    latest_run = _resolve_latest_eval_run_dir(output_dirs, include_incomplete=is_active)

    if not latest_run or not os.path.exists(latest_run):
        return {"status": "pending", "data": []}

    # Process only the latest valid round for a "self-contained" view
    full_timeseries = []

    try:
        # Look for all Pricelogs subdirectories in this run
        price_log_dirs = [
            os.path.join(latest_run, d)
            for d in os.listdir(latest_run)
            if os.path.isdir(os.path.join(latest_run, d)) and d.startswith("Pricelogs_")
        ]
        if not price_log_dirs:
            return {"status": "success", "data": []}

        round_data = {}  # SimTime -> Profit in this round

        config = experiment.get("config", {})
        duration = config.get("duration", 60)  # duration is in minutes in config

        for pld in price_log_dirs:
            csv_files = glob.glob(os.path.join(pld, "*_log.csv"))
            for f in csv_files:
                try:
                    df = pd.read_csv(f)
                    if "SimTime" in df.columns and "Profit" in df.columns:
                        df["SimTime"] = pd.to_numeric(df["SimTime"], errors="coerce")
                        df["Profit"] = pd.to_numeric(df["Profit"], errors="coerce")
                        df = df.dropna(subset=["SimTime", "Profit"])

                        for _, row in df.iterrows():
                            t = float(row["SimTime"])
                            if duration > 0:
                                t = min(t, duration * 60)
                            p = float(row["Profit"])
                            round_data[t] = round_data.get(t, 0.0) + p
                except Exception as e:
                    print(f"Error parsing {f}: {e}")

        if not round_data:
            return {"status": "success", "data": []}

        # Convert round data to sorted list
        sorted_times = sorted(round_data.keys())

        current_cumulative = 0.0
        for t in sorted_times:
            p = round_data[t]
            current_cumulative += p
            full_timeseries.append({"time": t, "profit": current_cumulative})

        return {"status": "success", "data": full_timeseries}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/queue/{exp_id}/metrics")
async def get_experiment_metrics(exp_id: str):
    """Get complete simulation metrics including success rate, delay, energy, and task statistics."""
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment:
        return {"status": "error", "message": "Experiment not found"}

    is_active = experiment.get("status") == "running"

    # Priority 1: In-memory metrics from metrics_manager (for running experiments)
    if is_active and metrics_manager.has_experiment(exp_id):
        summary = metrics_manager.get_summary(exp_id)
        has_signal = summary and (
            summary.get("totalTasks", 0) > 0
            or summary.get("energyConsumption", 0.0) > 0.0
            or summary.get("totalExecutionDelay", 0.0) > 0.0
            or summary.get("totalWaitingTime", 0.0) > 0.0
            or summary.get("avgCpuUsage", 0.0) > 0.0
        )
        if has_signal:
            metrics = {
                "orchestration": "N/A",
                "algorithm": "N/A",
                "edgeDeviceCount": 0,
                "totalTasks": summary["totalTasks"],
                "tasksSuccessful": summary["tasksSuccessful"],
                "tasksFailed": 0,
                "tasksFailedDelay": summary["tasksFailedDelay"],
                "totalExecutionDelay": summary["totalExecutionDelay"],
                "avgExecutionDelay": summary["avgExecutionDelay"],
                "totalWaitingTime": summary["totalWaitingTime"],
                "avgWaitingTime": summary["avgWaitingTime"],
                "avgCpuUsage": summary.get("avgCpuUsage", 0.0),
                "avgCpuUsageEdge": summary.get("avgCpuUsageEdge", 0.0),
                "energyConsumption": summary["energyConsumption"],
                "edgeEnergyConsumption": 0.0,
                "avgEnergyPerNode": 0.0,
                "networkUsage": 0.0,
                "totalNetworkTraffic": 0.0,
                "avgBandwidth": 0.0,
                "successRate": summary["successRate"],
                "marginalProfit": summary.get("marginalProfit", 0.0),
                "cumulativeNetProfit": summary.get("cumulativeNetProfit", 0.0),
                "userUtility": summary.get("userUtility", 0.0),
                "activeUes": summary.get("activeUes", 0),
            }
            return {"status": "success", "data": metrics}

    # Priority 1b: Redis stream fallback for running experiments
    if is_active:
        try:
            frames = await metrics_streamer.get_metrics_history(exp_id, count=10000)
            parsed = _build_live_from_stream_frames(frames)
            if parsed and parsed.get("summary"):
                live_metrics = parsed["summary"]
                metrics = _build_metrics_from_live(live_metrics)
                metrics["totalExecutionDelay"] = live_metrics.get(
                    "totalExecutionDelay", metrics["totalExecutionDelay"]
                )
                metrics["totalWaitingTime"] = live_metrics.get(
                    "totalWaitingTime", metrics["totalWaitingTime"]
                )
                metrics["avgExecutionDelay"] = live_metrics.get(
                    "avgExecutionDelay", metrics["avgExecutionDelay"]
                )
                metrics["avgWaitingTime"] = live_metrics.get(
                    "avgWaitingTime", metrics["avgWaitingTime"]
                )
                return {"status": "success", "data": metrics}
        except Exception:
            pass

    # Priority 2: Redis-stream summary fallback for both running and completed experiments.
    # This prevents empty KPI cards when disk summary CSVs are not yet visible on first read.
    live_metrics = None
    try:
        frames = await metrics_streamer.get_metrics_history(exp_id, count=20000)
        parsed = _build_live_from_stream_frames(frames)
        if parsed and parsed.get("summary"):
            live_metrics = parsed["summary"]
    except Exception:
        live_metrics = None

    # Priority 3: Legacy LIVE_METRICS fallback (for backwards compatibility)
    if is_active and exp_id in LIVE_METRICS:
        m_list = LIVE_METRICS[exp_id]
        if m_list:
            # Calculate cumulative metrics from the list
            total_acc = 0
            failed_acc = 0
            delay_acc = 0.0
            waiting_acc = 0.0
            energy_latest = 0.0
            offloaded_acc = 0
            cumulative_profit_latest = 0.0
            marginal_profit_latest = 0.0
            user_utility_latest = 0.0
            active_ues_latest = 0
            avg_cpu_usage_latest = 0.0
            avg_cpu_usage_edge_latest = 0.0

            for m in m_list:
                total_acc += int(m.get("TotalTasks", 0))
                failed_acc += int(m.get("FailedDelayTasks", 0))
                delay_acc += float(m.get("TotalExecutionDelay", 0.0))
                waiting_acc += float(m.get("TotalWaitingTime", 0.0))
                offloaded_acc += int(m.get("OffloadedTasks", 0))
                energy_latest = float(m.get("EnergyWh", 0.0))
                cumulative_profit_latest = float(
                    m.get(
                        "cumulative_net_profit",
                        m.get("edge_profit", cumulative_profit_latest),
                    )
                )
                marginal_profit_latest = float(
                    m.get("marginal_profit", marginal_profit_latest)
                )
                user_utility_latest = float(m.get("user_utility", user_utility_latest))
                active_ues_latest = int(m.get("active_ues", active_ues_latest))
                avg_cpu_usage_latest = float(
                    m.get("avg_cpu_usage", m.get("avgCpuUsage", avg_cpu_usage_latest))
                )
                avg_cpu_usage_edge_latest = float(
                    m.get(
                        "avg_cpu_usage_edge",
                        m.get("avgCpuUsageEdge", avg_cpu_usage_edge_latest),
                    )
                )

            live_metrics = {
                "totalTasks": total_acc,
                "tasksFailedDelay": failed_acc,
                "offloadedTasks": offloaded_acc,
                "totalExecutionDelay": delay_acc,
                "totalWaitingTime": waiting_acc,
                "energyConsumption": energy_latest,
                "tasksSuccessful": total_acc - failed_acc,
                "cumulativeNetProfit": cumulative_profit_latest,
                "marginalProfit": marginal_profit_latest,
                "userUtility": user_utility_latest,
                "activeUes": active_ues_latest,
                "avgCpuUsage": avg_cpu_usage_latest,
                "avgCpuUsageEdge": avg_cpu_usage_edge_latest,
            }

    # If running and stream/live metrics already has signal, return immediately.
    if is_active and live_metrics and live_metrics.get("totalTasks", 0) > 0:
        metrics = _build_metrics_from_live(live_metrics)
        return {"status": "success", "data": metrics}

    # Priority 4: Disk CSV fallback (for completed experiments or when memory is empty)
    output_dirs = experiment.get("output_dirs", [])
    latest_run = _resolve_latest_eval_run_dir(output_dirs, include_incomplete=is_active)

    if not latest_run or not os.path.exists(latest_run):
        if live_metrics:
            # Return in-memory data if available
            metrics = _build_metrics_from_live(live_metrics)
            return {"status": "success", "data": metrics}
        if is_active:
            return {"status": "pending", "data": None}
        return {"status": "pending", "data": None}

    # Do not read incomplete metrics from disk while running
    if is_active:
        if live_metrics:
            metrics = _build_metrics_from_live(live_metrics)
            return {"status": "success", "data": metrics}
        return {"status": "pending", "data": None}

    # Look for summary simulation CSV files (parallel or sequential mode).
    csv_files = _get_summary_csv_files(latest_run)

    # For completed experiments, also check for final stress test metrics (NOT tmp_checkpoint files)
    stress_files = [
        f
        for f in glob.glob(os.path.join(latest_run, "stress_test_metrics_*.csv"))
        if not os.path.basename(f).startswith("tmp_checkpoint_")
    ]

    try:
        # Legacy CSV semantics: use one authoritative summary row from the latest file.
        # Summing multiple CSV files can over-count when duplicate snapshots exist.
        base = None
        if csv_files:
            try:
                latest_csv = max(csv_files, key=os.path.getmtime)
                df = pd.read_csv(latest_csv)
                if not df.empty:
                    base = df.iloc[0]
            except Exception as e:
                print(f"Error parsing latest summary CSV: {e}")

        # Fallback to stress test files if no in-memory data available
        if not live_metrics and stress_files:
            try:
                latest_stress = max(stress_files, key=os.path.getmtime)
                if os.path.getsize(latest_stress) > 0:
                    sdf = pd.read_csv(latest_stress)
                    if not sdf.empty:
                        # Sum up all the rows
                        total_tasks = (
                            sdf["TotalTasks"].sum()
                            if "TotalTasks" in sdf.columns
                            else 0
                        )
                        failed_tasks = (
                            sdf["FailedDelayTasks"].sum()
                            if "FailedDelayTasks" in sdf.columns
                            else 0
                        )
                        live_metrics = {
                            "totalTasks": int(total_tasks),
                            "tasksFailedDelay": int(failed_tasks),
                            "offloadedTasks": (
                                int(sdf["OffloadedTasks"].sum())
                                if "OffloadedTasks" in sdf.columns
                                else 0
                            ),
                            "totalExecutionDelay": (
                                float(sdf["TotalExecutionDelay"].sum())
                                if "TotalExecutionDelay" in sdf.columns
                                else 0.0
                            ),
                            "totalWaitingTime": (
                                float(sdf["TotalWaitingTime"].sum())
                                if "TotalWaitingTime" in sdf.columns
                                else 0.0
                            ),
                            "energyConsumption": (
                                float(sdf["EnergyWh"].iloc[-1])
                                if "EnergyWh" in sdf.columns
                                else 0.0
                            ),
                            "tasksSuccessful": int(total_tasks - failed_tasks),
                        }
            except Exception as e:
                print(f"Error parsing stress metrics: {e}")

        if base is None and not live_metrics:
            return {"status": "pending", "data": None}

        # Use legacy summary CSV values directly (no cross-file aggregation).
        if base is not None:
            total_network_traffic = _safe_num(
                base.get("Total network traffic (MBytes)", 0) or 0
            )
            if total_network_traffic == 0:
                total_network_traffic = _safe_num(
                    base.get(" Total network traffic (MBytes)", 0) or 0
                )
            metrics = {
                "orchestration": str(base.get("Orchestration architecture", "N/A")),
                "algorithm": str(base.get("Orchestration algorithm", "N/A")),
                "edgeDeviceCount": _safe_int_num(base.get("Edge devices count", 0)),
                "totalTasks": _safe_int_num(
                    base.get("Number of generated tasks", 0) or 0
                ),
                "tasksSuccessful": _safe_int_num(
                    base.get("Tasks successfully executed", 0) or 0
                ),
                "tasksFailed": _safe_int_num(
                    base.get(
                        "Task not executed (No resources available or long waiting time)",
                        0,
                    )
                    or 0
                ),
                "tasksFailedDelay": _safe_int_num(
                    base.get("Tasks failed (delay)", 0) or 0
                ),
                "totalExecutionDelay": _safe_num(
                    base.get("Total tasks execution delay (s)", 0) or 0
                ),
                "avgExecutionDelay": _safe_num(
                    base.get("Average execution delay (s)", 0) or 0
                ),
                "totalWaitingTime": _safe_num(
                    base.get("Total tasks waiting time (s)", 0) or 0
                ),
                "avgWaitingTime": _safe_num(
                    base.get("Average waiting time (s)", 0) or 0
                ),
                "avgCpuUsage": _safe_num(base.get("Average CPU usage (%)", 0) or 0),
                "avgCpuUsageEdge": _safe_num(
                    base.get("Average CPU usage (Edge) (%)", 0) or 0
                ),
                "energyConsumption": _safe_num(
                    base.get("Energy consumption of computing nodes (Wh)", 0) or 0
                ),
                "edgeEnergyConsumption": _safe_num(
                    base.get("Edge energy consumption (Wh)", 0) or 0
                ),
                "avgEnergyPerNode": _safe_num(
                    base.get("Average energy consumption (Wh/Computing node)", 0) or 0
                ),
                "networkUsage": _safe_num(base.get("Network usage (s)", 0) or 0),
                "totalNetworkTraffic": _safe_num(total_network_traffic),
                "avgBandwidth": _safe_num(
                    base.get("Average bandwidth per task (Mbps)", 0) or 0
                ),
                "userUtility": _safe_num(base.get("Average User Utility", 0) or 0),
                "activeUes": _safe_int_num(base.get("Active UE Population", 0) or 0),
                "marginalProfit": 0.0,
                "cumulativeNetProfit": _safe_num(
                    base.get("Total Profit", base.get("Total profit", 0)) or 0
                ),
            }
        else:
            metrics = _build_metrics_from_live(live_metrics)

        # If running and live_metrics has more up-to-date data, use it
        if is_active and live_metrics:
            if live_metrics["totalTasks"] > metrics["totalTasks"]:
                metrics["totalTasks"] = live_metrics["totalTasks"]
                metrics["tasksSuccessful"] = live_metrics["tasksSuccessful"]
                metrics["tasksFailedDelay"] = live_metrics["tasksFailedDelay"]

        # Calculate success rate
        total_tasks = metrics["totalTasks"]
        successful_tasks = metrics["tasksSuccessful"]
        if total_tasks > 0:
            metrics["successRate"] = (successful_tasks / total_tasks) * 100
        else:
            metrics["successRate"] = 0.0

        return {"status": "success", "data": metrics}

    except Exception as e:
        return {"status": "error", "message": str(e)}


def _build_metrics_from_live(live_metrics: dict) -> dict:
    """Build a full metrics dict from live metrics data."""
    successful = live_metrics.get("tasksSuccessful", 0)
    return {
        "orchestration": "N/A",
        "algorithm": "N/A",
        "edgeDeviceCount": 0,
        "totalTasks": live_metrics.get("totalTasks", 0),
        "tasksSuccessful": successful,
        "tasksFailed": 0,
        "tasksFailedDelay": live_metrics.get("tasksFailedDelay", 0),
        "totalExecutionDelay": live_metrics.get("totalExecutionDelay", 0.0),
        "avgExecutionDelay": live_metrics.get("totalExecutionDelay", 0.0)
        / max(1, successful),
        "totalWaitingTime": live_metrics.get("totalWaitingTime", 0.0),
        "avgWaitingTime": live_metrics.get("totalWaitingTime", 0.0)
        / max(1, successful),
        "avgCpuUsage": live_metrics.get("avgCpuUsage", 0.0),
        "avgCpuUsageEdge": live_metrics.get("avgCpuUsageEdge", 0.0),
        "energyConsumption": live_metrics.get("energyConsumption", 0.0),
        "edgeEnergyConsumption": 0.0,
        "avgEnergyPerNode": 0.0,
        "networkUsage": 0.0,
        "totalNetworkTraffic": 0.0,
        "avgBandwidth": 0.0,
        "userUtility": live_metrics.get("userUtility", 0.0),
        "activeUes": live_metrics.get("activeUes", 0),
        "marginalProfit": live_metrics.get("marginalProfit", 0.0),
        "cumulativeNetProfit": live_metrics.get("cumulativeNetProfit", 0.0),
        "successRate": (
            (successful / live_metrics.get("totalTasks", 1) * 100)
            if live_metrics.get("totalTasks", 0) > 0
            else 0.0
        ),
    }


def _safe_num(value: Any, default: float = 0.0) -> float:
    """Safely coerce values to finite float; treat NaN/inf/invalid as default."""
    if value is None:
        return default
    try:
        if isinstance(value, str):
            txt = value.strip()
            if not txt or "?" in txt:
                return default
        num = float(value)
        if math.isnan(num) or math.isinf(num):
            return default
        return num
    except Exception:
        return default


def _safe_int_num(value: Any, default: int = 0) -> int:
    """Safely coerce values to int."""
    try:
        return int(_safe_num(value, float(default)))
    except Exception:
        return default


def _build_live_from_stream_frames(
    frames: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Build live summary + timeseries from Redis stream metrics frames."""
    if not frames:
        return None

    points: Dict[float, Dict[str, Any]] = {}
    for frame in frames:
        if frame.get("type") != "metrics":
            continue
        sim_time = _safe_num(frame.get("sim_time", frame.get("SimTime")), None)  # type: ignore[arg-type]
        if sim_time is None:
            continue

        total_tasks = _safe_int_num(frame.get("tasks_sent", frame.get("TotalTasks", 0)))
        failed_tasks = _safe_int_num(
            frame.get("tasks_failed", frame.get("FailedDelayTasks", 0))
        )
        offloaded_tasks = _safe_int_num(
            frame.get("offloaded_tasks", frame.get("OffloadedTasks", 0))
        )
        total_execution_delay = _safe_num(
            frame.get("execution_delay", frame.get("TotalExecutionDelay", 0.0))
        )
        total_waiting_time = _safe_num(
            frame.get("waiting_time", frame.get("TotalWaitingTime", 0.0))
        )
        energy_wh = _safe_num(frame.get("energy_wh", frame.get("EnergyWh", 0.0)))
        avg_cpu_usage = _safe_num(
            frame.get("avg_cpu_usage", frame.get("avgCpuUsage", 0.0))
        )
        avg_cpu_usage_edge = _safe_num(
            frame.get("avg_cpu_usage_edge", frame.get("avgCpuUsageEdge", 0.0))
        )
        cumulative_profit = _safe_num(
            frame.get("cumulative_net_profit", frame.get("edge_profit", 0.0))
        )
        marginal_profit = _safe_num(frame.get("marginal_profit", 0.0))
        user_utility = _safe_num(
            frame.get("user_utility", frame.get("avg_user_utility", 0.0))
        )
        active_ues = _safe_int_num(frame.get("active_ues", 0))

        successful = max(0, total_tasks - failed_tasks)
        success_rate = (successful / total_tasks * 100.0) if total_tasks > 0 else 0.0
        avg_delay = total_execution_delay / max(1, successful)

        points[float(sim_time)] = {
            "time": float(sim_time),
            "totalTasks": total_tasks,
            "failedTasks": failed_tasks,
            "successfulTasks": successful,
            "successRate": success_rate,
            "offloadedTasks": offloaded_tasks,
            "avgDelay": avg_delay,
            "energy": energy_wh,
            "avgCpuUsage": avg_cpu_usage,
            "avgCpuUsageEdge": avg_cpu_usage_edge,
            "marginalProfit": marginal_profit,
            "cumulativeNetProfit": cumulative_profit,
            "userUtility": user_utility,
            "activeUes": active_ues,
            "_raw_totalExecutionDelay": total_execution_delay,
            "_raw_totalWaitingTime": total_waiting_time,
        }

    if not points:
        return None

    timeseries = [points[t] for t in sorted(points.keys())]
    latest = timeseries[-1]
    summary = {
        "totalTasks": latest["totalTasks"],
        "tasksSuccessful": latest["successfulTasks"],
        "tasksFailedDelay": latest["failedTasks"],
        "offloadedTasks": latest["offloadedTasks"],
        "totalExecutionDelay": latest["_raw_totalExecutionDelay"],
        "avgExecutionDelay": latest["avgDelay"],
        "totalWaitingTime": latest["_raw_totalWaitingTime"],
        "avgWaitingTime": latest["_raw_totalWaitingTime"]
        / max(1, latest["successfulTasks"]),
        "energyConsumption": latest["energy"],
        "avgCpuUsage": latest["avgCpuUsage"],
        "avgCpuUsageEdge": latest["avgCpuUsageEdge"],
        "successRate": latest["successRate"],
        "marginalProfit": latest["marginalProfit"],
        "cumulativeNetProfit": latest["cumulativeNetProfit"],
        "userUtility": latest["userUtility"],
        "activeUes": latest["activeUes"],
    }
    return {"summary": summary, "timeseries": timeseries}


@app.get("/api/queue/{exp_id}/success-rate")
async def get_experiment_success_rate(exp_id: str):
    """Get task success rate for the experiment."""
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment or not experiment.get("output_dirs"):
        return {"status": "error", "message": "Experiment or output dirs not found"}

    is_active = experiment.get("status") == "running"
    if is_active and metrics_manager.has_experiment(exp_id):
        summary = metrics_manager.get_summary(exp_id)
        if summary and summary.get("totalTasks", 0) > 0:
            return {
                "status": "success",
                "successRate": summary["successRate"],
                "totalTasks": summary["totalTasks"],
                "successfulTasks": summary["tasksSuccessful"],
            }
        return {"status": "pending", "successRate": 0.0}

    output_dirs = experiment.get("output_dirs", [])
    latest_run = _resolve_latest_eval_run_dir(output_dirs, include_incomplete=is_active)

    if not latest_run or not os.path.exists(latest_run):
        return {"status": "pending", "successRate": 0.0}

    # Do not read incomplete metrics from disk while running
    if is_active:
        return {"status": "pending", "successRate": 0.0}

    # Look for summary CSV files generated by either parallel or sequential mode.
    csv_files = _get_summary_csv_files(latest_run)
    if not csv_files:
        return {"status": "pending", "successRate": 0.0}

    try:
        latest_csv = max(csv_files, key=os.path.getmtime)
        df = pd.read_csv(latest_csv)

        if df.empty:
            return {"status": "pending", "successRate": 0.0}

        row = df.iloc[0]
        total_tasks = _safe_int_num(row.get("Number of generated tasks", 0))
        successful_tasks = _safe_int_num(row.get("Tasks successfully executed", 0))

        if total_tasks > 0:
            success_rate = (successful_tasks / total_tasks) * 100
        else:
            success_rate = 0.0

        return {
            "status": "success",
            "successRate": success_rate,
            "totalTasks": total_tasks,
            "successfulTasks": successful_tasks,
        }

    except Exception as e:
        return {"status": "error", "message": str(e), "successRate": 0.0}


@app.get("/api/queue/{exp_id}/timeseries")
async def get_experiment_timeseries(exp_id: str):
    """Get time-series metrics for the experiment (binned by simulation time)."""
    experiment = await queue_manager.get_experiment_status(exp_id)
    if not experiment:
        return {"status": "error", "message": "Experiment not found"}

    is_active = experiment.get("status") == "running"
    config = experiment.get("config", {})
    duration = config.get("duration", 60)

    # Priority 1: In-memory metrics from metrics_manager (for running experiments)
    # This ensures we never read from incomplete CSV files during simulation
    if is_active and metrics_manager.has_experiment(exp_id):
        timeseries_data = metrics_manager.get_timeseries(exp_id)
        if timeseries_data and len(timeseries_data) > 0:
            # Apply duration capping
            for entry in timeseries_data:
                if duration > 0:
                    entry["time"] = min(entry["time"], duration * 60)
            return {"status": "success", "data": timeseries_data}

    # Priority 1b: Redis stream fallback for running experiments
    if is_active:
        try:
            frames = await metrics_streamer.get_metrics_history(exp_id, count=20000)
            parsed = _build_live_from_stream_frames(frames)
            if parsed and parsed.get("timeseries"):
                stream_ts = []
                for entry in parsed["timeseries"]:
                    clean = {
                        "time": (
                            min(entry["time"], duration * 60)
                            if duration > 0
                            else entry["time"]
                        ),
                        "totalTasks": entry["totalTasks"],
                        "failedTasks": entry["failedTasks"],
                        "successfulTasks": entry["successfulTasks"],
                        "successRate": entry["successRate"],
                        "offloadedTasks": entry["offloadedTasks"],
                        "avgDelay": entry["avgDelay"],
                        "energy": entry["energy"],
                        "avgCpuUsage": entry["avgCpuUsage"],
                        "avgCpuUsageEdge": entry["avgCpuUsageEdge"],
                        "marginalProfit": entry["marginalProfit"],
                        "cumulativeNetProfit": entry["cumulativeNetProfit"],
                        "userUtility": entry["userUtility"],
                        "activeUes": entry["activeUes"],
                    }
                    stream_ts.append(clean)
                if stream_ts:
                    return {"status": "success", "data": stream_ts}
        except Exception:
            pass

    # Priority 2: Legacy LIVE_METRICS fallback (for backwards compatibility)
    if is_active and exp_id in LIVE_METRICS:
        m_list = LIVE_METRICS[exp_id]
        if m_list:
            result = []
            total_acc = 0
            failed_acc = 0
            offloaded_acc = 0
            delay_acc = 0.0

            for row in m_list:
                t = float(row.get("SimTime", 0))
                if duration > 0:
                    t = min(t, duration * 60)

                interval_total = int(row.get("TotalTasks", 0))
                interval_failed = int(row.get("FailedDelayTasks", 0))
                interval_offloaded = int(row.get("OffloadedTasks", 0))
                interval_delay = (
                    float(row.get("TotalExecutionDelay", 0.0))
                    if "TotalExecutionDelay" in row
                    else 0.0
                )

                total_acc += interval_total
                failed_acc += interval_failed
                offloaded_acc += interval_offloaded
                delay_acc += interval_delay

                successful_acc = total_acc - failed_acc
                cumulative_success_rate = (
                    (successful_acc / total_acc * 100) if total_acc > 0 else 0
                )

                # Calculate per-interval success rate
                interval_successful = interval_total - interval_failed
                interval_success_rate = (
                    (interval_successful / interval_total * 100)
                    if interval_total > 0
                    else 0
                )

                entry = {
                    "time": t,
                    "totalTasks": total_acc,
                    "failedTasks": failed_acc,
                    "successfulTasks": successful_acc,
                    "successRate": interval_success_rate,  # Per-interval for variation
                    "cumulativeSuccessRate": cumulative_success_rate,
                    "intervalTasks": interval_total,
                    "intervalSuccessful": interval_successful,
                    "intervalFailed": interval_failed,
                    "offloadedTasks": offloaded_acc,
                }
                if "EnergyWh" in row:
                    entry["energy"] = float(row["EnergyWh"])
                entry["avgDelay"] = delay_acc / max(1, successful_acc)
                result.append(entry)

            return {"status": "success", "data": result}

    # Priority 3: Disk CSV fallback (for both running and completed experiments)
    # Reads from stress_test_metrics files written by the simulation
    output_dirs = experiment.get("output_dirs", [])
    latest_run = _resolve_latest_eval_run_dir(output_dirs, include_incomplete=is_active)

    if not latest_run or not os.path.exists(latest_run):
        return {"status": "pending", "data": []}

    # Do not read incomplete metrics from disk while running
    if is_active:
        return {"status": "pending", "data": []}

    # Look for FINAL stress_test_metrics CSV files (NOT tmp_checkpoint files)
    # tmp_checkpoint files are only for recovery and should not be read during normal operation
    csv_files = [
        f
        for f in glob.glob(os.path.join(latest_run, "stress_test_metrics_*.csv"))
        if not os.path.basename(f).startswith("tmp_checkpoint_")
    ]
    if not csv_files:
        return {"status": "pending", "data": []}

    try:
        # Use the latest stress test metrics file
        latest_csv = max(csv_files, key=os.path.getmtime)
        if os.path.getsize(latest_csv) == 0:
            return {"status": "pending", "data": []}

        df = pd.read_csv(latest_csv)

        if df.empty:
            return {"status": "pending", "data": []}

        result = []
        total_acc = 0
        failed_acc = 0
        offloaded_acc = 0
        delay_acc = 0.0
        prev_total = 0
        prev_failed = 0

        for _, row in df.iterrows():
            t = float(row.get("SimTime", 0))
            if duration > 0:
                t = min(t, duration * 60)

            interval_total = int(row.get("TotalTasks", 0))
            interval_failed = int(row.get("FailedDelayTasks", 0))
            interval_offloaded = int(row.get("OffloadedTasks", 0))
            interval_delay = (
                float(row.get("TotalExecutionDelay", 0.0))
                if "TotalExecutionDelay" in row
                else 0.0
            )

            total_acc += interval_total
            failed_acc += interval_failed
            offloaded_acc += interval_offloaded
            delay_acc += interval_delay

            successful_acc = total_acc - failed_acc
            cumulative_success_rate = (
                (successful_acc / total_acc * 100) if total_acc > 0 else 0
            )

            # Calculate per-interval success rate (shows actual variation over time)
            interval_successful = interval_total - interval_failed
            interval_success_rate = (
                (interval_successful / interval_total * 100)
                if interval_total > 0
                else 0
            )

            entry = {
                "time": t,
                "totalTasks": total_acc,
                "failedTasks": failed_acc,
                "successfulTasks": successful_acc,
                "successRate": interval_success_rate,  # Use per-interval rate for charts
                "cumulativeSuccessRate": cumulative_success_rate,  # Keep cumulative for reference
                "intervalTasks": interval_total,
                "intervalSuccessful": interval_successful,
                "intervalFailed": interval_failed,
                "offloadedTasks": offloaded_acc,
            }

            if "EnergyWh" in row:
                entry["energy"] = float(row["EnergyWh"])

            entry["avgDelay"] = delay_acc / max(1, successful_acc)

            prev_total = total_acc
            prev_failed = failed_acc

            result.append(entry)

        return {"status": "success", "data": result}

    except Exception as e:
        return {"status": "error", "message": str(e), "data": []}


@app.get("/api/experiments/completed")
async def get_completed_experiments():
    """Get list of completed experiments (for test compatibility)."""
    experiments = await queue_manager.get_all_experiments()
    completed = [
        {
            "id": exp.get("id"),
            "status": exp.get("status"),
            "created_at": exp.get("created_at"),
        }
        for exp in experiments
        if exp.get("status") == "completed"
    ]
    return {"status": "success", "data": completed}


@app.get("/api/experiments/history")
async def get_experiment_history():
    """Get list of all experiments with their basic metrics and status."""
    try:
        experiments = await db_get_all_experiments(limit=500)
    except Exception as e:
        print(f"Error fetching experiments: {e}")
        return {
            "status": "error",
            "message": "Failed to retrieve experiment history",
            "data": [],
        }

    exp_ids = [exp.get("id") for exp in experiments if exp.get("id")]
    try:
        highlights = await get_experiment_highlights(exp_ids) if exp_ids else {}
    except Exception:
        highlights = {}

    def _get_bt(bt: dict, key: str, default: Any = ""):
        """Get value from backend_target supporting both snake_case and camelCase."""
        if not bt:
            return default
        v = bt.get(key)
        if v is not None:
            return v
        parts = key.split("_")
        camel = parts[0].lower() + "".join(p.capitalize() for p in parts[1:])
        return bt.get(camel, default)

    history = []
    for exp in experiments:
        config = exp.get("config", {})
        eid = exp.get("id")
        hl = highlights.get(eid, {})
        backend_target = (
            config.get("backend_target", {})
            if isinstance(config.get("backend_target", {}), dict)
            else {}
        )
        target_mode = config.get("target", _get_bt(backend_target, "mode", "local"))
        target_name = config.get(
            "target_name", _get_bt(backend_target, "name", "Local")
        )
        access_method = config.get(
            "target_access_method", _get_bt(backend_target, "access_method", "ssh")
        )
        target_host = config.get(
            "target_host", _get_bt(backend_target, "target_host", "")
        )
        target_user = config.get(
            "target_user", _get_bt(backend_target, "target_user", "")
        )
        bastion_host = config.get(
            "bastion_host", _get_bt(backend_target, "bastion_host", "")
        )
        remote_dir = config.get("remote_dir", _get_bt(backend_target, "remote_dir", ""))
        target_id = _get_bt(backend_target, "id", "")
        container_runtime = config.get(
            "container_runtime", _get_bt(backend_target, "container_runtime", "docker")
        )
        remote_scheduler = config.get(
            "remote_scheduler", _get_bt(backend_target, "remote_scheduler", "direct")
        )
        slurm_job_id = ""
        container_id = exp.get("container_id") or ""
        if isinstance(container_id, str) and container_id.startswith("slurm:"):
            slurm_job_id = container_id.split("slurm:", 1)[1].strip()

        exp_data = {
            "id": eid,
            "topology": config.get("topology", "N/A"),
            "serverCount": config.get("server_count", 0),
            "pricingModel": config.get("pricing_model", "N/A"),
            "heterogeneous": config.get("heterogeneous", False),
            "status": exp.get("status", "unknown"),
            "duration": config.get("duration", 0),
            "loadPattern": config.get("load_pattern", "steady"),
            "startTime": exp.get("created_at"),
            "startedAt": exp.get("started_at"),
            "completedAt": exp.get("completed_at"),
            "deviceCount": config.get("device_count", 0),
            "maxProfit": hl.get("maxProfit"),
            "avgUtility": hl.get("avgUtility"),
            "dataPoints": hl.get("dataPoints", 0),
            "finalNetProfit": hl.get("finalNetProfit"),
            "successRate": None,
            "batchId": config.get("batch_id"),
            "seed": config.get("seed"),
            "executionMode": config.get("execution_mode", config.get("action")),
            "experimentName": config.get("experiment_name") or config.get("experiment"),
            "campaignName": config.get("campaign_name"),
            "targetHost": target_host,
            "containerRuntime": container_runtime,
            "remoteScheduler": remote_scheduler,
            "remoteJobId": slurm_job_id,
            "backendTarget": {
                "id": target_id,
                "name": target_name,
                "mode": target_mode,
                "accessMethod": access_method,
                "containerRuntime": container_runtime,
                "remoteScheduler": remote_scheduler,
                "host": target_host,
                "user": target_user,
                "bastionHost": bastion_host,
                "remoteDir": remote_dir,
                "slurmJobId": slurm_job_id,
            },
        }
        # Enrich with success rate from in-memory metrics manager
        if metrics_manager.has_experiment(eid):
            summary = metrics_manager.get_summary(eid)
            if summary:
                exp_data["successRate"] = summary.get("successRate", None)
        history.append(exp_data)

    return {"status": "success", "data": history}


@app.post("/api/queue/{exp_id}/stop")
async def stop_experiment(exp_id: str):
    """Stop a running or queued experiment with cleanup."""
    success = await queue_manager.cancel_experiment(exp_id, reason="user_request")
    if not success:
        try:
            from services.task_queue import cancel_simulation_job

            job_cancelled = cancel_simulation_job(exp_id)
            if job_cancelled:
                from services.database import update_experiment_status, append_log

                await update_experiment_status(exp_id, "cancelled")
                await append_log(exp_id, "Simulation stopped by user.")
                return {"status": "success", "message": "Job cancelled"}
        except Exception as e:
            print(f"Error cancelling Redis job {exp_id}: {e}")

    return {
        "status": "success" if success else "error",
        "message": "Unable to stop simulation" if not success else "Simulation stopped",
    }


@app.get("/api/resources")
async def get_resource_status():
    """Get current resource usage status for monitoring/debugging."""
    return await queue_manager.get_resource_status()


@app.delete("/api/queue/pending")
async def clear_pending_queue():
    """
    Clear all pending (queued) experiments from the queue.

    This cancels all experiments that have status 'queued' and removes them
    from the RQ queue. Running experiments are not affected.

    Returns:
        JSON with counts of cleared and failed experiments
    """
    result = await queue_manager.clear_pending_experiments()
    return {
        "status": "success",
        "message": f"Cleared {result['cleared']} pending experiments",
        **result,
    }


@app.delete("/api/queue/incomplete")
async def clear_incomplete_queue():
    """
    Clear all incomplete experiments (both pending and running).

    This cancels all experiments that are not in a terminal state
    (completed, failed, cancelled). Use with caution as this will
    stop all running simulations.

    Returns:
        JSON with counts of cleared pending and cancelled running experiments
    """
    result = await queue_manager.clear_all_incomplete_experiments()
    return {
        "status": "success",
        "message": f"Cleared {result['total_cleared']} incomplete experiments",
        **result,
    }


@app.websocket("/ws/simulations/{exp_id}")
async def websocket_simulation_stream(websocket: WebSocket, exp_id: str):
    """
    Live stream of logs/metrics/state for a single simulation.
    """
    await websocket.accept()

    # Basic existence check (non-fatal)
    try:
        exp = await queue_manager.get_experiment_status(exp_id)
        if not exp:
            await websocket.send_json({"type": "state", "status": "NOT_FOUND"})
            await websocket.close()
            return
    except Exception:
        # If DB is momentarily unavailable, still attempt streaming; client will see events later.
        pass

    try:
        # SimulationDetail already loads initial snapshots via REST endpoints.
        # Stream only new frames to avoid replaying full history on every refresh.
        async for frame in metrics_streamer.subscribe_experiment(
            exp_id, include_history=False
        ):
            await websocket.send_json(frame)
    except WebSocketDisconnect:
        return


@app.websocket("/ws/logs")
async def websocket_logs_broadcaster(websocket: WebSocket):
    """
    Backward-compatible log broadcaster for TrainingDashboard.
    Expects multiple "watch:<exp_id>" messages and streams prefixed strings.
    """
    await websocket.accept()

    watched_ids: Set[str] = set()
    subscription_tasks: Dict[str, asyncio.Task] = {}

    async def stream_logs(exp_id: str):
        try:
            async for frame in metrics_streamer.subscribe_experiment(exp_id):
                if frame["type"] == "log":
                    await websocket.send_text(f"[{exp_id}] {frame.get('message', '')}")
                elif frame["type"] == "state":
                    status = frame.get("status", "").lower()
                    if status in ["completed", "failed", "cancelled"]:
                        await websocket.send_text(
                            f"[{exp_id}] Simulation completed normally"
                        )
        except Exception:
            pass
        finally:
            pass

    try:
        while True:
            data = await websocket.receive_text()
            if data.startswith("watch:"):
                exp_id = data.split(":")[1].strip()
                if exp_id and exp_id not in watched_ids:
                    watched_ids.add(exp_id)
                    subscription_tasks[exp_id] = asyncio.create_task(
                        stream_logs(exp_id)
                    )
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        for task in subscription_tasks.values():
            task.cancel()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
