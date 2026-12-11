"""Resolve CES API requests and saved JSON configurations for the Java runtime."""

from __future__ import annotations

import json
import hashlib
import math
import re
from copy import deepcopy
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Dict, List, Optional, Any, Tuple
from pathlib import Path

from services.pricing_model import (
    DDPG,
    STACKELBERG,
    LOAD_PROPORTIONAL,
    LYAPUNOV,
    FIXED,
    canonicalize_pricing_model,
    java_pricing_model_token,
)


@dataclass
class TopologyNode:
    """A node in the network topology."""

    id: str
    x: float
    y: float
    type: str = "AP"  # AP or SERVER
    serverClass: Optional[str] = None
    level: int = 0  # For hierarchical clustering (legacy)
    cluster: int = 0  # Cluster ID
    isHead: bool = False  # Whether this node is a cluster head
    isOrchestrator: bool = False  # Whether this node is the central orchestrator
    isPeripheral: bool = True  # Whether this node is at the edge (vs cloud)
    tier: Optional[str] = None  # LOCAL_EDGE, REGIONAL_EDGE, or CLOUD
    siteId: Optional[str] = None
    siteName: Optional[str] = None
    regionId: Optional[str] = None
    mips: Optional[float] = None
    cores: Optional[int] = None
    ram: Optional[int] = None
    storage: Optional[int] = None
    idleConsumption: Optional[float] = None
    maxConsumption: Optional[float] = None
    carbonIntensityGco2PerKWh: Optional[float] = None
    priceAction: Optional[float] = None
    providerId: Optional[str] = None


@dataclass
class LinkCalibrationSource:
    """Provenance for a measured or public network dataset."""

    kind: str = "ASSUMPTION"
    label: str = "Uncalibrated constant"
    version: str = "unspecified"
    uri: str = ""
    sha256: str = ""
    observationStart: str = ""
    observationEnd: str = ""
    method: str = ""
    sourceLocation: str = ""
    targetLocation: str = ""
    direction: str = "UNSPECIFIED"


@dataclass
class LinkVariability:
    """Paired latency/throughput observations replayed by simulation time."""

    mode: str = "EMPIRICAL_TRACE"
    updateIntervalSeconds: float = 60.0
    replayMode: str = "HOLD_LAST"
    offsetStrategy: str = "SEEDED"
    fixedOffset: int = 0
    correlationGroup: str = "default"
    latencySamplesSeconds: List[float] = field(default_factory=list)
    bandwidthSamplesMbps: List[float] = field(default_factory=list)
    source: LinkCalibrationSource = field(default_factory=LinkCalibrationSource)
    realizedOffset: Optional[int] = None


@dataclass
class TopologyLink:
    """A link between two nodes in the topology."""

    source: str
    target: str
    bandwidth: float = 100.0
    latency: float = 0.01
    type: str = "MAN"
    variability: Optional[LinkVariability] = None
    reverseVariability: Optional[LinkVariability] = None


@dataclass
class DDPGConfig:
    """DDPG pricing model configuration."""

    randomDecisionSteps: int = 0
    replayBufferSize: int = 2000
    batchSize: int = 128
    discountFactor: float = 0.99
    learningRateActor: float = 0.001
    learningRateCritic: float = 0.001
    tau: float = 0.005
    modelUpdates: int = 1
    noiseSD: float = 0.5
    noiseDecay: float = 1e-6


@dataclass
class LoadProportionalConfig:
    """Load-proportional pricing model configuration."""

    lowThreshold: float = 0.30
    highThreshold: float = 0.70
    minimumPrice: float = 0.30
    maximumPrice: float = 1.00


GreedyConfig = LoadProportionalConfig


@dataclass
class StackelbergConfig:
    """Stackelberg pricing model configuration."""

    gamma: float = 1.0


@dataclass
class LyapunovConfig:
    """Lyapunov pricing model configuration."""

    v: float = 10.0


@dataclass
class FixedPricingConfig:
    """Constant normalized price used for controlled baseline sweeps."""

    price: float = 0.5


@dataclass
class PricingConfig:
    """Pricing model configuration."""

    model: str = DDPG
    ddpg: DDPGConfig = field(default_factory=DDPGConfig)
    stackelberg: StackelbergConfig = field(default_factory=StackelbergConfig)
    greedy: LoadProportionalConfig = field(default_factory=LoadProportionalConfig)
    lyapunov: LyapunovConfig = field(default_factory=LyapunovConfig)
    fixed: FixedPricingConfig = field(default_factory=FixedPricingConfig)


def validate_non_cpu_delay(value: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    fixed = {"workload", "scale", "seconds", "calibrationSha256"}
    empirical = fixed | {"mode", "seed"}
    conditioned = {
        "mode",
        "workload",
        "scale",
        "seed",
        "calibrationSha256",
        "cpuMultipliers",
        "startupSeconds",
        "fallbackRuntimeSeconds",
        "stateBins",
    }
    markov = {
        "mode",
        "workload",
        "scale",
        "seed",
        "calibrationSha256",
        "transitionPersistence",
        "jointSamples",
    }
    if not isinstance(value, dict) or set(value) not in (
        fixed,
        empirical,
        conditioned,
        markov,
    ):
        raise ValueError("invalid nonCpuDelayProfile fields")
    if not isinstance(value["workload"], str) or not value["workload"].strip():
        raise ValueError("delay workload is required")
    if type(value["scale"]) is not int or value["scale"] < 1:
        raise ValueError("delay scale must be a positive integer")
    if set(value) == markov:
        if (
            value["mode"] != "STATE_CONDITIONED_JOINT_MARKOV"
            or type(value["seed"]) is not int
            or not -(2**63) <= value["seed"] < 2**63
        ):
            raise ValueError("invalid joint Markov delay profile")
        persistence = value["transitionPersistence"]
        if (
            type(persistence) not in (int, float)
            or not math.isfinite(persistence)
            or not 0 <= persistence < 1
        ):
            raise ValueError("transitionPersistence must be in [0,1)")
        joint = value["jointSamples"]
        required = {
            "activeWorkers",
            "queued",
            "pressureBand",
            "cpuMultiplier",
            "startupSeconds",
            "runtimeSeconds",
        }
        if not isinstance(joint, list) or not 1 <= len(joint) <= 100_000:
            raise ValueError("jointSamples requires 1..100000 observations")
        for item in joint:
            if not isinstance(item, dict) or set(item) != required:
                raise ValueError("invalid joint execution sample")
            if (
                type(item["activeWorkers"]) is not int
                or item["activeWorkers"] < 0
                or type(item["queued"]) is not bool
                or type(item["pressureBand"]) is not int
                or not 0 <= item["pressureBand"] <= 2
            ):
                raise ValueError("invalid joint execution state")
            for field_name in ("cpuMultiplier", "startupSeconds", "runtimeSeconds"):
                sample = item[field_name]
                if (
                    type(sample) not in (int, float)
                    or not math.isfinite(sample)
                    or sample < 0
                    or (field_name == "cpuMultiplier" and sample == 0)
                ):
                    raise ValueError(f"invalid joint {field_name}")
        samples = []
    elif set(value) == conditioned:
        if (
            value["mode"] != "STATE_CONDITIONED_EMPIRICAL"
            or type(value["seed"]) is not int
        ):
            raise ValueError("invalid state-conditioned delay profile")
        for field_name in (
            "cpuMultipliers",
            "startupSeconds",
            "fallbackRuntimeSeconds",
        ):
            sample_values = value[field_name]
            if (
                not isinstance(sample_values, list)
                or not 1 <= len(sample_values) <= 100_000
                or any(
                    type(item) not in (int, float)
                    or not math.isfinite(item)
                    or item < 0
                    or (field_name == "cpuMultipliers" and item == 0)
                    for item in sample_values
                )
            ):
                raise ValueError(f"invalid {field_name}")
        if not (
            len(value["cpuMultipliers"])
            == len(value["startupSeconds"])
            == len(value["fallbackRuntimeSeconds"])
        ):
            raise ValueError("joint execution samples must have equal lengths")
        bins = value["stateBins"]
        if not isinstance(bins, list) or not 1 <= len(bins) <= 128:
            raise ValueError("state-conditioned delay requires 1..128 bins")
        for item in bins:
            if not isinstance(item, dict) or set(item) != {
                "activeWorkers",
                "queued",
                "pressureBand",
                "runtimeSeconds",
            }:
                raise ValueError("invalid state-conditioned delay bin")
            if (
                type(item["activeWorkers"]) is not int
                or item["activeWorkers"] < 0
                or type(item["queued"]) is not bool
                or type(item["pressureBand"]) is not int
                or not 0 <= item["pressureBand"] <= 2
            ):
                raise ValueError("invalid state-conditioned delay condition")
            samples = item["runtimeSeconds"]
            if (
                not isinstance(samples, list)
                or not 1 <= len(samples) <= 100_000
                or any(
                    type(sample) not in (int, float)
                    or not math.isfinite(sample)
                    or sample < 0
                    for sample in samples
                )
            ):
                raise ValueError("invalid state-conditioned runtime samples")
        samples = []
    else:
        seconds = value["seconds"]
        if set(value) == fixed:
            samples = [seconds]
        else:
            if (
                value["mode"] != "EMPIRICAL"
                or type(value["seed"]) is not int
                or not isinstance(seconds, list)
            ):
                raise ValueError("invalid empirical delay profile")
            samples = seconds
    if samples and (
        not 1 <= len(samples) <= 100_000
        or any(
            type(item) not in (int, float) or not math.isfinite(item) or item < 0
            for item in samples
        )
    ):
        raise ValueError("delay samples must be finite and nonnegative")
    sha = value["calibrationSha256"]
    if (
        not isinstance(sha, str)
        or len(sha) != 64
        or any(c not in "0123456789abcdef" for c in sha)
    ):
        raise ValueError("delay needs calibration SHA-256")
    return deepcopy(value)


def validate_service_time_profiles(
    values: Optional[List[Dict[str, Any]]],
) -> Optional[List[Dict[str, Any]]]:
    if values is None:
        return None
    if not isinstance(values, list) or not values:
        raise ValueError("serviceTimeProfiles requires a nonempty list")
    profiles = [validate_service_time_profile(item) for item in values]
    keys = [(item["workload"], item.get("scale")) for item in profiles]
    if len(keys) != len(set(keys)):
        raise ValueError("serviceTimeProfiles contains a duplicate workload/scale")
    return profiles


def validate_non_cpu_delays(
    values: Optional[List[Dict[str, Any]]],
) -> Optional[List[Dict[str, Any]]]:
    if values is None:
        return None
    if not isinstance(values, list) or not values:
        raise ValueError("nonCpuDelayProfiles requires a nonempty list")
    profiles = [validate_non_cpu_delay(item) for item in values]
    keys = [(item["workload"], item["scale"]) for item in profiles]
    if len(keys) != len(set(keys)):
        raise ValueError("nonCpuDelayProfiles contains a duplicate workload/scale")
    return profiles


def validate_cpu_sharing(
    value: Optional[Dict[str, Any]], cores: int
) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"workers", "cpuCapacity"}:
        raise ValueError("cpuSharing needs workers and cpuCapacity")
    if type(value["workers"]) is not int or not 1 <= value["workers"] <= 4096:
        raise ValueError("invalid worker count")
    capacity = value["cpuCapacity"]
    if (
        type(capacity) not in (int, float)
        or not math.isfinite(capacity)
        or not 0 < capacity <= cores
    ):
        raise ValueError("invalid CPU capacity")
    return deepcopy(value)


def validate_service_time_profile(
    value: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Validate and copy an optional empirical service profile before dispatch."""
    if value is None:
        return None
    legacy = {"mode", "workload", "seed", "multipliers"}
    scaled = legacy | {"scale"}
    if not isinstance(value, dict) or set(value) not in (legacy, scaled):
        raise ValueError(
            "serviceTimeProfile requires mode, workload, optional scale, seed and multipliers"
        )
    if (
        value["mode"] != "EMPIRICAL"
        or not isinstance(value["workload"], str)
        or not value["workload"].strip()
    ):
        raise ValueError("serviceTimeProfile requires EMPIRICAL mode and a workload")
    if type(value["seed"]) is not int or not -(2**63) <= value["seed"] < 2**63:
        raise ValueError("serviceTimeProfile seed must be a signed 64-bit integer")
    if "scale" in value and (type(value["scale"]) is not int or value["scale"] < 1):
        raise ValueError("serviceTimeProfile scale must be a positive integer")
    samples = value["multipliers"]
    if not isinstance(samples, list) or not 1 <= len(samples) <= 100_000:
        raise ValueError("serviceTimeProfile requires 1..100000 multipliers")
    if any(
        type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in samples
    ):
        raise ValueError(
            "serviceTimeProfile multipliers must be finite positive numbers"
        )
    return deepcopy(value)


@dataclass
class ServerSpec:
    """Server specification for heterogeneous configurations."""

    cores: int = 20
    mips: float = 23809.0
    ram: int = 115663
    storage: int = 1893492
    idleConsumption: int = 125
    maxConsumption: int = 220
    count: int = 1
    serviceTimeProfile: Optional[Dict[str, Any]] = None
    serviceTimeProfiles: Optional[List[Dict[str, Any]]] = None
    cpuSharing: Optional[Dict[str, Any]] = None
    nonCpuDelayProfile: Optional[Dict[str, Any]] = None
    nonCpuDelayProfiles: Optional[List[Dict[str, Any]]] = None
    swapCapacityMiB: Optional[float] = None

    def __post_init__(self) -> None:
        self.serviceTimeProfile = validate_service_time_profile(self.serviceTimeProfile)
        self.serviceTimeProfiles = validate_service_time_profiles(
            self.serviceTimeProfiles
        )
        if self.serviceTimeProfile is not None and self.serviceTimeProfiles is not None:
            raise ValueError("use either serviceTimeProfile or serviceTimeProfiles")
        self.cpuSharing = validate_cpu_sharing(self.cpuSharing, self.cores)
        self.nonCpuDelayProfile = validate_non_cpu_delay(self.nonCpuDelayProfile)
        self.nonCpuDelayProfiles = validate_non_cpu_delays(self.nonCpuDelayProfiles)
        if self.nonCpuDelayProfile is not None and self.nonCpuDelayProfiles is not None:
            raise ValueError("use either nonCpuDelayProfile or nonCpuDelayProfiles")
        if self.swapCapacityMiB is not None and (
            type(self.swapCapacityMiB) not in (int, float)
            or not math.isfinite(self.swapCapacityMiB)
            or not 0 <= self.swapCapacityMiB <= 1e12
            or (self.nonCpuDelayProfile is None and self.nonCpuDelayProfiles is None)
        ):
            raise ValueError(
                "swapCapacityMiB requires a finite budget and calibrated non-CPU delay"
            )


@dataclass
class CloudSpec:
    """Compute, power, and price configuration for the cloud tier."""

    count: int = 0
    cores: int = 64
    mips: int = 50000
    ram: int = 262144
    storage: int = 10000000
    idleConsumption: float = 400.0
    maxConsumption: float = 900.0
    priceAction: float = 0.5
    serviceTimeProfile: Optional[Dict[str, Any]] = None
    serviceTimeProfiles: Optional[List[Dict[str, Any]]] = None
    cpuSharing: Optional[Dict[str, Any]] = None
    nonCpuDelayProfile: Optional[Dict[str, Any]] = None
    nonCpuDelayProfiles: Optional[List[Dict[str, Any]]] = None
    swapCapacityMiB: Optional[float] = None

    def __post_init__(self) -> None:
        self.serviceTimeProfile = validate_service_time_profile(self.serviceTimeProfile)
        self.serviceTimeProfiles = validate_service_time_profiles(
            self.serviceTimeProfiles
        )
        if self.serviceTimeProfile is not None and self.serviceTimeProfiles is not None:
            raise ValueError("use either serviceTimeProfile or serviceTimeProfiles")
        self.cpuSharing = validate_cpu_sharing(self.cpuSharing, self.cores)
        self.nonCpuDelayProfile = validate_non_cpu_delay(self.nonCpuDelayProfile)
        self.nonCpuDelayProfiles = validate_non_cpu_delays(self.nonCpuDelayProfiles)
        if self.nonCpuDelayProfile is not None and self.nonCpuDelayProfiles is not None:
            raise ValueError("use either nonCpuDelayProfile or nonCpuDelayProfiles")
        if self.swapCapacityMiB is not None and (
            type(self.swapCapacityMiB) not in (int, float)
            or not math.isfinite(self.swapCapacityMiB)
            or not 0 <= self.swapCapacityMiB <= 1e12
            or (self.nonCpuDelayProfile is None and self.nonCpuDelayProfiles is None)
        ):
            raise ValueError(
                "swapCapacityMiB requires a finite budget and calibrated non-CPU delay"
            )


@dataclass
class DeviceSpec:
    """Device specification for edge devices."""

    connectivity: str = "wifi"
    mobility: bool = True
    speed: float = 1.1
    minPauseDuration: int = 60
    maxPauseDuration: int = 300
    minMobilityDuration: int = 60
    maxMobilityDuration: int = 300
    battery: bool = True
    batteryCapacity: float = 19.25
    initialBatteryLevel: float = 100.0
    idleConsumption: float = 0.9
    maxConsumption: float = 6.2
    isOrchestrator: bool = False
    generateTasks: bool = True
    cores: int = 6
    mips: int = 6000
    ram: int = 6000
    storage: int = 128000
    percentage: int = 100


@dataclass
class NetworkConfig:
    """Network configuration."""

    bandwidth: float = 100.0  # Mbps
    latency: float = 0.03  # seconds
    variability: Optional[LinkVariability] = None
    upVariability: Optional[LinkVariability] = None
    downVariability: Optional[LinkVariability] = None


@dataclass
class NetworkEnergyConfig:
    """Network energy coefficients in Wh per bit; 0 leaves that energy uncounted."""

    wanWhPerBit: float = 0.0
    manWhPerBit: float = 0.0
    ethernetWhPerBit: float = 0.0
    wifiDeviceTransmissionWhPerBit: float = 0.0
    wifiDeviceReceptionWhPerBit: float = 0.0
    wifiAccessPointTransmissionWhPerBit: float = 0.0
    wifiAccessPointReceptionWhPerBit: float = 0.0
    cellularDeviceTransmissionWhPerBit: float = 0.0
    cellularDeviceReceptionWhPerBit: float = 0.0
    cellularBaseStationUplinkWhPerBit: float = 0.0
    cellularBaseStationDownlinkWhPerBit: float = 0.0

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
            ):
                raise ValueError(
                    f"network.energy.{name} must be a finite, non-negative number of Wh per bit"
                )
            setattr(self, name, float(value))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NetworkEnergyConfig":
        unknown = sorted(set(data) - set(cls.__dataclass_fields__))
        if unknown:
            raise ValueError(f"network.energy has unknown coefficients: {', '.join(unknown)}")
        return cls(**data)


def _link_variability_error(variability: Optional[LinkVariability]) -> Optional[str]:
    """Return a fail-fast validation message for a link trace, if any."""
    if variability is None:
        return None
    if variability.mode != "EMPIRICAL_TRACE":
        return "link variability mode must be EMPIRICAL_TRACE"
    if (
        not math.isfinite(variability.updateIntervalSeconds)
        or not 0 < variability.updateIntervalSeconds <= 86_400
    ):
        return "link variability update interval must be finite and in (0, 86400]"
    if variability.replayMode not in {"HOLD_LAST", "LOOP"}:
        return "link variability replay mode must be HOLD_LAST or LOOP"
    if variability.offsetStrategy not in {"FIXED", "SEEDED"}:
        return "link variability offset strategy must be FIXED or SEEDED"
    latencies = variability.latencySamplesSeconds
    bandwidths = variability.bandwidthSamplesMbps
    if (
        len(latencies) < 2
        or len(latencies) > 100_000
        or len(latencies) != len(bandwidths)
    ):
        return "link variability requires at least two paired latency/bandwidth samples"
    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", variability.correlationGroup
    ):
        return "link variability correlationGroup is invalid"
    if any(not math.isfinite(value) or value < 0 for value in latencies):
        return "link variability latency samples must be finite and non-negative"
    if any(not math.isfinite(value) or value <= 0 for value in bandwidths):
        return "link variability bandwidth samples must be finite and positive"
    if not 0 <= variability.fixedOffset < len(latencies):
        return "link variability fixedOffset must index an available sample"
    if (
        variability.realizedOffset is not None
        and not 0 <= variability.realizedOffset < len(latencies)
    ):
        return "link variability realizedOffset must index an available sample"
    source = variability.source
    if source.kind not in {"MEASURED", "PUBLIC_DATASET", "ASSUMPTION"}:
        return "link variability source kind is invalid"
    if not source.label.strip() or not source.version.strip():
        return "link variability source label and version are required"
    if source.kind == "ASSUMPTION":
        return None
    if source.direction not in {"FORWARD", "REVERSE", "UNSPECIFIED"}:
        return "link variability source direction is invalid"
    if len(source.sha256) != 64 or any(
        character not in "0123456789abcdef" for character in source.sha256
    ):
        return (
            "link variability source sha256 must be 64 lowercase hexadecimal characters"
        )
    required = (
        source.uri,
        source.observationStart,
        source.observationEnd,
        source.method,
        source.sourceLocation,
        source.targetLocation,
    )
    if any(not value.strip() for value in required):
        return "link variability source metadata is incomplete"
    try:
        start = datetime.fromisoformat(source.observationStart.replace("Z", "+00:00"))
        end = datetime.fromisoformat(source.observationEnd.replace("Z", "+00:00"))
    except ValueError:
        return "link variability observation times must be ISO-8601"
    if start.tzinfo is None or end.tzinfo is None:
        return "link variability observation times must include a UTC offset"
    if end <= start:
        return "link variability observationEnd must be after observationStart"
    return None


_TASK_TRACE_KEYS = {
    "taskId",
    "applicationId",
    "application",
    "workload",
    "scale",
    "originDeviceIndex",
    "arrivalSeconds",
    "workUnits",
    "requestBytes",
    "resultBytes",
    "containerBytes",
    "deadlineSeconds",
    "expectedChecksum",
}


def _task_trace_error(
    trace: Optional[TaskTraceConfig], config: SimConfig
) -> Optional[str]:
    """Return a strict semantic validation error for immutable task replay."""
    if trace is None:
        return None
    if (
        trace.schema
        not in {"ces-task-trace/v1", "ces-task-trace/v2", "ces-task-trace/v3"}
        or not trace.traceId
    ):
        return "task trace schema or traceId is invalid"
    if trace.split not in {
        "analytical",
        "pilot",
        "calibration",
        "holdout",
        "evaluation",
    }:
        return "task trace split is invalid"
    try:
        generated = datetime.fromisoformat(trace.generatedAt.replace("Z", "+00:00"))
    except ValueError:
        return "task trace generatedAt must be ISO-8601"
    if generated.tzinfo is None:
        return "task trace generatedAt must include a UTC offset"
    if (
        not math.isfinite(trace.durationSeconds)
        or trace.durationSeconds <= 0
        or abs(trace.durationSeconds - config.simulation.duration * 60.0) > 1e-9
    ):
        return "task trace duration must equal simulation.duration in seconds"
    if trace.deviceCount != config.infrastructure.deviceCount or trace.deviceCount < 1:
        return "task trace deviceCount must equal infrastructure.deviceCount"
    if trace.taskCount != len(trace.tasks) or not trace.tasks:
        return "task trace taskCount must match a non-empty task list"
    if len(trace.tasksSha256) != 64 or any(
        char not in "0123456789abcdef" for char in trace.tasksSha256
    ):
        return "task trace tasksSha256 must be lowercase SHA-256"
    seen: set[int] = set()
    previous = -1.0
    for index, task in enumerate(trace.tasks):
        if set(task) != _TASK_TRACE_KEYS | (
            {"workingRamMiB"} if trace.schema == "ces-task-trace/v3" else set()
        ):
            return f"task trace task {index} does not match the v1 contract"
        if trace.schema == "ces-task-trace/v3":
            ram = task["workingRamMiB"]
            if type(ram) not in (float, int) or not math.isfinite(ram) or ram < 0:
                return "workingRamMiB must be finite and nonnegative"
        try:
            task_id = int(task["taskId"])
            app_id = int(task["applicationId"])
            arrival = float(task["arrivalSeconds"])
            origin = int(task["originDeviceIndex"])
            numeric_valid = (
                int(task["scale"]) >= 1
                and float(task["workUnits"]) > 0
                and int(task["requestBytes"]) >= 1
                and int(task["resultBytes"]) >= 0
                and int(task["containerBytes"]) >= 0
                and float(task["deadlineSeconds"]) > 0
            )
        except (TypeError, ValueError):
            return f"task trace task {index} contains an invalid numeric field"
        if (
            task_id < 1
            or task_id in seen
            or not numeric_valid
            or arrival < previous
            or arrival < 0
            or arrival >= trace.durationSeconds
            or not 0 <= origin < trace.deviceCount
        ):
            return f"task trace task {index} violates ID, ordering, range, or device constraints"
        if not 0 <= app_id < len(config.applications):
            return f"task trace task {index} references an unavailable application"
        if task["application"] != config.applications[app_id].type:
            return f"task trace task {index} application does not match applicationId"
        checksum = str(task["expectedChecksum"])
        if len(checksum) != 64 or any(
            char not in "0123456789abcdef" for char in checksum
        ):
            return f"task trace task {index} expectedChecksum is invalid"
        seen.add(task_id)
        previous = arrival
    try:
        canonical = json.dumps(
            trace.tasks,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError):
        return "task trace tasks cannot be canonically serialized"
    if hashlib.sha256(canonical).hexdigest() != trace.tasksSha256:
        return "task trace tasksSha256 does not match its tasks"
    if trace.schema == "ces-task-trace/v2":
        source = trace.source
        derivation = trace.derivation
        if not isinstance(source, dict) or not isinstance(derivation, dict):
            return "external task trace needs source and derivation provenance"
        required_source = {
            "datasetId",
            "version",
            "uri",
            "license",
            "rawSha256",
            "observationStartSeconds",
            "observationEndSeconds",
        }
        if set(source) != required_source:
            return "external task trace source does not match the v2 contract"
        if any(
            not isinstance(source.get(key), str) or not source[key].strip()
            for key in ("datasetId", "version", "uri", "license")
        ):
            return "external task trace source identity is incomplete"
        raw_digest = str(source.get("rawSha256", ""))
        if len(raw_digest) != 64 or any(
            char not in "0123456789abcdef" for char in raw_digest
        ):
            return "external task trace rawSha256 must be lowercase SHA-256"
        try:
            observation_start = float(source["observationStartSeconds"])
            observation_end = float(source["observationEndSeconds"])
        except (TypeError, ValueError):
            return "external task trace observation bounds must be numeric"
        if (
            not math.isfinite(observation_start)
            or not math.isfinite(observation_end)
            or observation_start < 0
            or observation_end <= observation_start
        ):
            return "external task trace observation bounds are invalid"
        required_derivation = {
            "adapter",
            "adapterVersion",
            "physicalReplayCompatible",
            "sourceRowsRead",
            "selectedRows",
            "selectedRecordsSha256",
            "selection",
            "fieldMapping",
            "assumptions",
        }
        if set(derivation) != required_derivation:
            return "external task trace derivation does not match the v2 contract"
        selected_digest = str(derivation.get("selectedRecordsSha256", ""))
        try:
            source_rows = int(derivation["sourceRowsRead"])
            selected_rows = int(derivation["selectedRows"])
        except (TypeError, ValueError):
            return "external task trace row counts must be integers"
        if (
            not isinstance(derivation.get("physicalReplayCompatible"), bool)
            or isinstance(derivation["sourceRowsRead"], bool)
            or isinstance(derivation["selectedRows"], bool)
            or source_rows < 1
            or selected_rows < 1
            or source_rows < selected_rows
            or selected_rows != trace.taskCount
            or len(selected_digest) != 64
            or any(char not in "0123456789abcdef" for char in selected_digest)
        ):
            return "external task trace derivation or replay boundary is invalid"
        selection = derivation["selection"]
        required_selection = {
            "app",
            "function",
            "windowStartSeconds",
            "windowEndSeconds",
            "timestampBasis",
            "mappingMode",
        }
        if (
            not isinstance(selection, dict)
            or set(selection) != required_selection
            or any(
                not isinstance(selection.get(key), str) or not selection[key].strip()
                for key in ("app", "function", "timestampBasis")
            )
            or selection.get("mappingMode")
            not in {"ARRIVAL_ONLY", "ARRIVAL_AND_DURATION"}
            or not isinstance(derivation["fieldMapping"], dict)
            or not isinstance(derivation["assumptions"], list)
            or not derivation["assumptions"]
            or any(
                not isinstance(value, str) or not value.strip()
                for value in derivation["assumptions"]
            )
        ):
            return "external task trace derivation metadata is incomplete"
        try:
            window_start = float(selection["windowStartSeconds"])
            window_end = float(selection["windowEndSeconds"])
        except (TypeError, ValueError):
            return "external task trace selection window must be numeric"
        expected_physical = selection["mappingMode"] == "ARRIVAL_ONLY"
        if (
            not math.isfinite(window_start)
            or not math.isfinite(window_end)
            or window_start != observation_start
            or window_end != observation_end
            or derivation["physicalReplayCompatible"] is not expected_physical
        ):
            return "external task trace mapping conflicts with its source or replay boundary"
        if (
            not isinstance(trace.generation, dict)
            or set(trace.generation) != {"mode", "adapter"}
            or trace.generation.get("mode") != "EXTERNAL_REPLAY"
            or not isinstance(trace.generation.get("adapter"), str)
            or not trace.generation["adapter"].strip()
            or trace.generation["adapter"] != derivation["adapter"]
        ):
            return "external task trace generation metadata is invalid"
    return None


@dataclass
class SimulationConfig:
    """Simulation timing configuration."""

    duration: int = 60  # minutes
    seed: int = 42
    evaluationSeed: Optional[int] = None
    parallelSimulation: bool = False
    updateInterval: float = 1.0
    batchSize: int = 100
    waitForAllTasks: bool = True
    maxTaskDrainSeconds: float = 5.0
    networkUpdateIntervalSeconds: float = 1.0
    realisticNetworkModel: bool = True

    def __post_init__(self) -> None:
        if type(self.realisticNetworkModel) is not bool:
            raise ValueError("realisticNetworkModel must be a boolean")
        if not math.isfinite(self.maxTaskDrainSeconds) or self.maxTaskDrainSeconds < 0:
            raise ValueError("maxTaskDrainSeconds must be finite and non-negative")
        if (
            not math.isfinite(self.networkUpdateIntervalSeconds)
            or self.networkUpdateIntervalSeconds <= 0
        ):
            raise ValueError("networkUpdateIntervalSeconds must be finite and positive")


@dataclass
class EconomicsConfig:
    """Currency, facility-energy, traffic, infrastructure, and SLA assumptions."""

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


@dataclass
class DecisionConfig:
    """Deterministic task-placement objective applied after SLO feasibility."""

    policy: str = "WEIGHTED"


@dataclass
class SloConfig:
    """Per-task admission constraints and experiment-level reporting targets."""

    enforceDeadline: bool = True
    completionSafetyMargin: float = 1.0
    maxPaymentPerTask: Optional[float] = None
    maxCarbonPerTaskGco2: Optional[float] = None
    minSuccessRate: float = 0.95
    maxOperationalCarbonRateGco2PerHour: Optional[float] = None


@dataclass
class CarbonConfig:
    """Location-based operational-carbon assumptions for a reproducible run."""

    enabled: bool = True
    deviceIntensityGco2PerKWh: float = 250.0
    edgeIntensityGco2PerKWh: float = 200.0
    defaultCloudIntensityGco2PerKWh: float = 300.0
    sourceLabel: str = "User-specified fixed location-based intensity"


@dataclass
class MapConfig:
    """Map/environment configuration."""

    length: int = 1100
    width: int = 1100
    edgeDevicesRange: int = 48
    edgeDatacentersCoverage: int = 48


@dataclass
class DeviceZone:
    """Weighted circular spawn zone in the local Cartesian map."""

    id: str = "zone-1"
    name: str = "Primary device zone"
    x: float = 550.0
    y: float = 550.0
    radius: float = 250.0
    weight: float = 1.0


@dataclass
class DevicePlacement:
    """Initial edge-device placement consumed directly by the Java engine."""

    mode: str = "uniform"
    zones: List[DeviceZone] = field(default_factory=list)


@dataclass
class EdgeSite:
    """A named local or regional Edge site resolved into concrete server nodes."""

    id: str = "local-edge-1"
    name: str = "Local Edge 1"
    tier: str = "LOCAL_EDGE"
    x: float = 550.0
    y: float = 550.0
    serverCount: int = 1
    accessLatency: float = 0.005
    accessBandwidth: float = 1000.0
    accessVariability: Optional[LinkVariability] = None


@dataclass
class CloudRegion:
    """Remote Cloud region represented by a measured WAN access path."""

    id: str = "cloud-region-1"
    name: str = "Cloud region 1"
    serverCount: int = 1
    accessLatency: float = 0.06
    accessBandwidth: float = 20.0
    gatewaySiteId: Optional[str] = None
    carbonIntensityGco2PerKWh: Optional[float] = None
    priceAction: Optional[float] = None
    providerId: Optional[str] = None
    accessVariability: Optional[LinkVariability] = None


@dataclass
class ProviderPricingConfig:
    """Transparent posted-price rule owned by one administrative provider."""

    model: str = "FIXED"
    fixed: FixedPricingConfig = field(default_factory=FixedPricingConfig)
    greedy: "ProviderLoadPricingConfig" = field(
        default_factory=lambda: ProviderLoadPricingConfig()
    )


@dataclass
class ProviderLoadPricingConfig:
    """Capacity-normalized load thresholds and explicit posted-price range."""

    lowThreshold: float = 0.30
    highThreshold: float = 0.70
    minimumPrice: float = 0.30
    maximumPrice: float = 1.00


@dataclass
class ProviderConfig:
    """Administrative provider with isolated control and pricing semantics."""

    id: str = "provider-a"
    name: str = "Provider A"
    serverCount: int = 10
    controlTopology: str = "CENTRALIZED"
    pricing: ProviderPricingConfig = field(default_factory=ProviderPricingConfig)


@dataclass
class BrokerConfig:
    """Global constraint-first market selection contract."""

    enabled: bool = True
    tieBreaking: str = "SEEDED_UNIFORM"
    requireSymmetricInfrastructure: bool = True
    allowLocalExecution: bool = True


@dataclass
class WorkloadCalibrationConfig:
    """Capacity-normalized offered-load contract and its resolved evidence."""

    mode: str = "TARGET_EDGE_UTILIZATION"
    targetEdgeUtilization: float = 0.65
    edgeCapacityMiPerSecond: float = 0.0
    baseOfferedMiPerSecond: float = 0.0
    baseOfferedUtilization: float = 0.0
    peakMultiplier: float = 1.0
    peakOfferedUtilization: float = 0.0
    rateScaleApplied: float = 1.0
    applicationDeviceCounts: Dict[str, int] = field(default_factory=dict)


@dataclass
class PlacementConfig:
    """Versioned placement contract shared by GUI, API, CLI, and Java."""

    coordinateSystem: str = "cartesian_meters"
    devices: DevicePlacement = field(default_factory=DevicePlacement)
    edgeSites: List[EdgeSite] = field(default_factory=list)
    cloudRegions: List[CloudRegion] = field(default_factory=list)


@dataclass
class InfrastructureConfig:
    """Infrastructure configuration."""

    topology: str = "C"
    serverCount: int = 20
    heterogeneous: bool = False
    deviceCount: int = 1000
    serverClasses: Dict[str, ServerSpec] = field(default_factory=dict)
    deviceClasses: Dict[str, DeviceSpec] = field(
        default_factory=lambda: {
            "smartphone_high": DeviceSpec(
                percentage=30,
                batteryCapacity=19.25,
                idleConsumption=0.9,
                maxConsumption=6.2,
                cores=6,
                mips=6000,
                ram=6000,
                storage=128000,
                speed=1.1,
            ),
            "smartphone_low": DeviceSpec(
                percentage=40,
                batteryCapacity=15.4,
                idleConsumption=0.6,
                maxConsumption=5.5,
                cores=4,
                mips=4000,
                ram=4000,
                storage=64000,
                speed=1.1,
            ),
            "tablet": DeviceSpec(
                percentage=20,
                batteryCapacity=25.9,
                idleConsumption=1.1,
                maxConsumption=6.5,
                cores=4,
                mips=3000,
                ram=2000,
                storage=32000,
                speed=0.6,
            ),
            "laptop": DeviceSpec(
                percentage=10,
                batteryCapacity=56.5,
                idleConsumption=1.7,
                maxConsumption=23.6,
                cores=6,
                mips=7000,
                ram=8000,
                storage=256000,
                speed=0.0,
                mobility=False,
            ),
        }
    )
    nodes: List[TopologyNode] = field(default_factory=list)
    links: List[TopologyLink] = field(default_factory=list)
    cloud: CloudSpec = field(default_factory=CloudSpec)


@dataclass
class ExecutionConfig:
    """Execution mode configuration."""

    mode: str = "both"  # train, eval, both
    train: bool = False
    iterations: int = 10
    forcedDestinationTier: str = "AUTO"


@dataclass
class PathsConfig:
    """File paths configuration."""

    outputFolder: str = "ces_output/"
    modelFolder: str = "ces_models/"


@dataclass
class LoadPatternConfig:
    """Load pattern configuration."""

    pattern: str = "steady"
    intervals: List[float] = field(default_factory=list)
    multipliers: List[float] = field(default_factory=list)


@dataclass
class ApplicationConfig:
    """Application configuration."""

    name: str = "App1"
    type: str = "App1"
    rate: float = 1.0  # tasks per second
    usagePercentage: float = 100.0
    latency: float = 0.5
    containerSizeMin: float = 0.0  # in kB
    containerSizeMax: float = 0.0  # in kB
    requestSizeMin: float = 100.0  # in kB
    requestSizeMax: float = 1000.0  # in kB
    resultRatioMin: float = 0.2
    resultRatioMax: float = 0.8
    taskLength: int = 2000


@dataclass
class TaskTraceConfig:
    """Immutable tasks replayed without stochastic resampling."""

    schema: str = "ces-task-trace/v1"
    traceId: str = ""
    split: str = "pilot"
    generatedAt: str = ""
    seed: int = 0
    durationSeconds: float = 0.0
    deviceCount: int = 0
    tasksSha256: str = ""
    taskCount: int = 0
    generation: Dict[str, Any] = field(default_factory=dict)
    source: Optional[Dict[str, Any]] = None
    derivation: Optional[Dict[str, Any]] = None
    tasks: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class SimConfig:
    """Complete JSON configuration for CES."""

    version: str = "1.0"
    simulation: SimulationConfig = field(default_factory=SimulationConfig)
    economics: EconomicsConfig = field(default_factory=EconomicsConfig)
    decision: DecisionConfig = field(default_factory=DecisionConfig)
    slo: SloConfig = field(default_factory=SloConfig)
    carbon: CarbonConfig = field(default_factory=CarbonConfig)
    map: MapConfig = field(default_factory=MapConfig)
    placement: PlacementConfig = field(default_factory=PlacementConfig)
    network: Dict[str, NetworkConfig] = field(
        default_factory=lambda: {
            "wan": NetworkConfig(bandwidth=20, latency=0.06),
            "man": NetworkConfig(bandwidth=1000, latency=0.005),
            "wifi": NetworkConfig(bandwidth=1300, latency=0.0025),
            "cellular": NetworkConfig(bandwidth=100, latency=0.03),
            "ethernet": NetworkConfig(bandwidth=1000, latency=0.005),
        }
    )
    networkEnergy: NetworkEnergyConfig = field(default_factory=NetworkEnergyConfig)
    infrastructure: InfrastructureConfig = field(default_factory=InfrastructureConfig)
    pricing: PricingConfig = field(default_factory=PricingConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    paths: PathsConfig = field(default_factory=PathsConfig)
    loadPattern: LoadPatternConfig = field(default_factory=LoadPatternConfig)
    applications: List[ApplicationConfig] = field(default_factory=list)
    taskTrace: Optional[TaskTraceConfig] = None
    orchestration: Dict[str, Any] = field(
        default_factory=lambda: {
            "architectures": ["EDGE_ONLY"],
            "algorithms": ["CENTRALIZED"],
            "enabled": True,
            "deployment": "EDGE",
        }
    )
    providers: List[ProviderConfig] = field(default_factory=list)
    broker: BrokerConfig = field(default_factory=BrokerConfig)
    workloadCalibration: WorkloadCalibrationConfig = field(
        default_factory=WorkloadCalibrationConfig
    )


_HETER_SERVER_CONFIG_PATH = (
    Path(__file__).resolve().parents[1] / "config" / "heter_server_configs.json"
)
_heter_server_configs_cache: Optional[dict] = None


def _server_spec(
    *,
    cores: int = 20,
    mips: float = 23809.0,
    ram: int = 115663,
    storage: int = 1893492,
    idle_consumption: int = 125,
    max_consumption: int = 220,
    count: int = 1,
) -> dict:
    return {
        "cores": cores,
        "mips": mips,
        "ram": ram,
        "storage": storage,
        "idleConsumption": idle_consumption,
        "maxConsumption": max_consumption,
        "count": count,
    }


def _fallback_homogeneous_spec() -> dict:
    return _server_spec()


def _fallback_heterogeneous_specs(n_servers: int) -> dict:
    high_count = max(1, round(n_servers * 0.2))
    medium_count = max(1, round(n_servers * 0.3))
    low_count = max(1, n_servers - high_count - medium_count)
    assigned = high_count + medium_count + low_count
    if assigned != n_servers:
        low_count = max(1, low_count + (n_servers - assigned))

    return {
        "high": _server_spec(
            mips=23809,
            ram=115663,
            storage=1893492,
            idle_consumption=125,
            max_consumption=220,
            count=high_count,
        ),
        "medium": _server_spec(
            mips=14286,
            ram=69398,
            storage=1136095,
            idle_consumption=95,
            max_consumption=170,
            count=medium_count,
        ),
        "low": _server_spec(
            mips=7143,
            ram=34699,
            storage=568047,
            idle_consumption=65,
            max_consumption=120,
            count=low_count,
        ),
    }


def _fallback_server_configs() -> dict:
    server_counts = (20, 50, 100, 200)
    cfg = {
        "homogeneous_specs": {
            str(n): _fallback_homogeneous_spec() for n in server_counts
        },
    }
    for n in server_counts:
        cfg[f"server_specs_{n}"] = _fallback_heterogeneous_specs(n)
    return cfg


def _load_heter_server_configs() -> dict:
    """Load and cache CES server specs, with a deterministic fallback for clean checkouts."""
    global _heter_server_configs_cache
    if _heter_server_configs_cache is None:
        if _HETER_SERVER_CONFIG_PATH.is_file():
            with _HETER_SERVER_CONFIG_PATH.open(encoding="utf-8") as source:
                _heter_server_configs_cache = json.load(source)
        else:
            _heter_server_configs_cache = _fallback_server_configs()
    return _heter_server_configs_cache


def _load_hetero_server_specs(n_servers: int) -> dict:
    """Load heterogeneous server specs for a given server count.

    Looks up ``server_specs_<n>`` in the reference config. A count without a
    reference spec is rejected: the class counts of another size would not
    sum to ``n_servers`` and its per-server capacity would break the
    constant-aggregate-capacity design.
    """
    cfg = _load_heter_server_configs()
    key = f"server_specs_{n_servers}"
    if key in cfg:
        return cfg[key]
    if not any(k.startswith("server_specs_") for k in cfg):
        return _fallback_heterogeneous_specs(n_servers)
    available = sorted(
        int(k.split("_")[-1]) for k in cfg if k.startswith("server_specs_")
    )
    raise ValueError(
        f"No reference heterogeneous server specs for {n_servers} servers "
        f"(available: {', '.join(map(str, available))}); pass hetero_configs "
        "with class counts that sum to server_count"
    )


def _load_homo_server_spec(n_servers: int) -> dict:
    """Load homogeneous server spec for a given server count.

    Looks up ``homogeneous_specs.<n>`` in the reference config. Falls back to
    the nearest available count.
    """
    cfg = _load_heter_server_configs()
    homo = cfg.get("homogeneous_specs", {})
    key = str(n_servers)
    if key in homo:
        return homo[key]
    if not homo:
        return _fallback_homogeneous_spec()
    available = sorted(int(k) for k in homo)
    nearest = min(available, key=lambda x: abs(x - n_servers))
    return homo[str(nearest)]


class ConfigAdapter:
    """Convert between the API request shape and resolved CES JSON."""

    @staticmethod
    def from_dict(data: dict) -> SimConfig:
        """
        Parse configuration from a dictionary.
        Supports both legacy snake_case and new camelCase formats.

        Args:
            data: Configuration dictionary (legacy or JSON format)

        Returns:
            SimConfig instance
        """
        config = SimConfig()

        # Detect format and parse accordingly
        if "version" in data and "simulation" in data:
            # New JSON format
            config = ConfigAdapter._parse_json_format(data)
        else:
            # Legacy format
            config = ConfigAdapter._parse_legacy_format(data)

        return config

    @staticmethod
    def _parse_placement(data: dict) -> PlacementConfig:
        """Parse the canonical placement section without losing nested types."""
        devices_data = data.get("devices", {})
        devices = DevicePlacement(
            mode=devices_data.get("mode", "uniform"),
            zones=[DeviceZone(**zone) for zone in devices_data.get("zones", [])],
        )
        return PlacementConfig(
            coordinateSystem=data.get("coordinateSystem", "cartesian_meters"),
            devices=devices,
            edgeSites=[
                ConfigAdapter._parse_edge_site(site)
                for site in data.get("edgeSites", [])
            ],
            cloudRegions=[
                ConfigAdapter._parse_cloud_region(region)
                for region in data.get("cloudRegions", [])
            ],
        )

    @staticmethod
    def _parse_variability(data: Any) -> Optional[LinkVariability]:
        if not data:
            return None
        value = dict(data)
        source = LinkCalibrationSource(**value.pop("source", {}))
        return LinkVariability(source=source, **value)

    @staticmethod
    def _parse_network_config(data: dict[str, Any]) -> NetworkConfig:
        value = dict(data)
        variability = ConfigAdapter._parse_variability(value.pop("variability", None))
        up_variability = ConfigAdapter._parse_variability(
            value.pop("upVariability", None)
        )
        down_variability = ConfigAdapter._parse_variability(
            value.pop("downVariability", None)
        )
        return NetworkConfig(
            variability=variability,
            upVariability=up_variability,
            downVariability=down_variability,
            **value,
        )

    @staticmethod
    def _parse_edge_site(data: dict[str, Any]) -> EdgeSite:
        value = dict(data)
        variability = ConfigAdapter._parse_variability(
            value.pop("accessVariability", None)
        )
        return EdgeSite(accessVariability=variability, **value)

    @staticmethod
    def _parse_cloud_region(data: dict[str, Any]) -> CloudRegion:
        value = dict(data)
        variability = ConfigAdapter._parse_variability(
            value.pop("accessVariability", None)
        )
        return CloudRegion(accessVariability=variability, **value)

    @staticmethod
    def _parse_device_classes(data: dict[str, Any]) -> dict[str, DeviceSpec]:
        """Parse a device mix that replaces the default device classes.

        The Java generator creates ``deviceCount * percentage / 100`` devices
        per class with integer arithmetic, so percentages must be integers
        that sum to 100.
        """
        classes: dict[str, DeviceSpec] = {}
        for cls_name, cls_data in data.items():
            spec = DeviceSpec(**cls_data)
            percentage = spec.percentage
            if (
                isinstance(percentage, bool)
                or not isinstance(percentage, (int, float))
                or not 0 <= percentage <= 100
                or percentage != int(percentage)
            ):
                raise ValueError(
                    f"device class percentage for {cls_name!r} must be an "
                    f"integer in [0, 100]; received {percentage!r}"
                )
            spec.percentage = int(percentage)
            classes[cls_name] = spec
        total = sum(spec.percentage for spec in classes.values())
        if total != 100:
            raise ValueError(
                f"device class percentages must sum to 100; received {total}"
            )
        return classes

    @staticmethod
    def _parse_topology_link(data: dict[str, Any]) -> TopologyLink:
        value = dict(data)
        variability = ConfigAdapter._parse_variability(value.pop("variability", None))
        reverse_variability = ConfigAdapter._parse_variability(
            value.pop("reverseVariability", None)
        )
        return TopologyLink(
            variability=variability, reverseVariability=reverse_variability, **value
        )

    @staticmethod
    def _placement_dict(placement: PlacementConfig) -> dict[str, Any]:
        """Serialize placement without adding absent v2 ownership to legacy v1 documents."""
        value = asdict(placement)
        for site in value.get("edgeSites", []):
            if site.get("accessVariability") is None:
                site.pop("accessVariability", None)
        for region in value.get("cloudRegions", []):
            if region.get("providerId") is None:
                region.pop("providerId", None)
            if region.get("accessVariability") is None:
                region.pop("accessVariability", None)
        return value

    @staticmethod
    def _parse_provider(data: dict) -> ProviderConfig:
        pricing_data = data.get("pricing", {})
        return ProviderConfig(
            id=str(data["id"]),
            name=str(data.get("name", data["id"])),
            serverCount=int(data.get("serverCount", 0)),
            controlTopology=str(data.get("controlTopology", "CENTRALIZED")).upper(),
            pricing=ProviderPricingConfig(
                model=str(pricing_data.get("model", "FIXED")).upper(),
                fixed=FixedPricingConfig(**pricing_data.get("fixed", {})),
                greedy=ProviderLoadPricingConfig(**pricing_data.get("greedy", {})),
            ),
        )

    @staticmethod
    def _reject_worker_lifecycle(value: Any) -> None:
        """Do not silently discard an unsupported execution contract."""
        if isinstance(value, dict):
            if "workerLifecycle" in value:
                raise ValueError(
                    "workerLifecycle is an experimental analytical direct-JSON engine mode; "
                    "the GUI adapter does not support it"
                )
            for child in value.values():
                ConfigAdapter._reject_worker_lifecycle(child)
        elif isinstance(value, list):
            for child in value:
                ConfigAdapter._reject_worker_lifecycle(child)

    @staticmethod
    def _parse_json_format(data: dict) -> SimConfig:
        """Parse JSON format."""
        ConfigAdapter._reject_worker_lifecycle(data)
        config = SimConfig()
        config.version = data.get("version", "1.0")
        if data.get("taskTrace"):
            config.taskTrace = TaskTraceConfig(**data["taskTrace"])

        # Simulation config
        if "simulation" in data:
            sim = data["simulation"]
            config.simulation = SimulationConfig(
                duration=sim.get("duration", 60),
                seed=sim.get("seed", 42),
                evaluationSeed=sim.get("evaluationSeed"),
                parallelSimulation=sim.get("parallelSimulation", False),
                updateInterval=sim.get("updateInterval", 1.0),
                batchSize=sim.get("batchSize", 100),
                waitForAllTasks=sim.get("waitForAllTasks", True),
                maxTaskDrainSeconds=sim.get("maxTaskDrainSeconds", 5.0),
                networkUpdateIntervalSeconds=sim.get(
                    "networkUpdateIntervalSeconds", 1.0
                ),
                realisticNetworkModel=sim.get("realisticNetworkModel", True),
            )

        # Map config
        if "map" in data:
            m = data["map"]
            config.map = MapConfig(
                length=m.get("length", 1100),
                width=m.get("width", 1100),
                edgeDevicesRange=m.get("edgeDevicesRange", 48),
                edgeDatacentersCoverage=m.get("edgeDatacentersCoverage", 48),
            )

        if "placement" in data:
            config.placement = ConfigAdapter._parse_placement(data["placement"])

        # Network config
        if "network" in data:
            net = data["network"]
            for key in ["wan", "wifi", "cellular", "man", "ethernet"]:
                if key in net:
                    config.network[key] = ConfigAdapter._parse_network_config(net[key])
            if "energy" in net:
                config.networkEnergy = NetworkEnergyConfig.from_dict(net["energy"])

        if "economics" in data:
            config.economics = EconomicsConfig(**data["economics"])

        if "decision" in data:
            config.decision = DecisionConfig(**data["decision"])
        if "slo" in data:
            config.slo = SloConfig(**data["slo"])
        if "carbon" in data:
            config.carbon = CarbonConfig(**data["carbon"])
        if "providers" in data:
            config.providers = [
                ConfigAdapter._parse_provider(value) for value in data["providers"]
            ]
            config.broker = BrokerConfig(**data.get("broker", {}))
        if "workloadCalibration" in data:
            config.workloadCalibration = WorkloadCalibrationConfig(
                **data["workloadCalibration"]
            )

        # Infrastructure config
        if "infrastructure" in data:
            infra = data["infrastructure"]
            config.infrastructure = InfrastructureConfig(
                topology=infra.get("topology", "C"),
                serverCount=infra.get("serverCount", 20),
                heterogeneous=infra.get("heterogeneous", False),
                deviceCount=infra.get("deviceCount", 1000),
                cloud=CloudSpec(**infra.get("cloud", {})),
            )
            if "serverClasses" in infra:
                for cls_name, cls_data in infra["serverClasses"].items():
                    config.infrastructure.serverClasses[cls_name] = ServerSpec(
                        **cls_data
                    )

            if infra.get("deviceClasses") is not None:
                config.infrastructure.deviceClasses = (
                    ConfigAdapter._parse_device_classes(infra["deviceClasses"])
                )

            if "nodes" in infra:
                for node_data in infra["nodes"]:
                    config.infrastructure.nodes.append(TopologyNode(**node_data))

            if "links" in infra:
                for link_data in infra["links"]:
                    config.infrastructure.links.append(
                        ConfigAdapter._parse_topology_link(link_data)
                    )

        # Pricing config
        if "pricing" in data:
            p = data["pricing"]
            pricing = PricingConfig(
                model=canonicalize_pricing_model(p.get("model", DDPG), default=DDPG)
                or DDPG
            )

            if "ddpg" in p:
                d = p["ddpg"]
                pricing.ddpg = DDPGConfig(
                    randomDecisionSteps=d.get("randomDecisionSteps", 0),
                    replayBufferSize=d.get("replayBufferSize", 2000),
                    batchSize=d.get("batchSize", 128),
                    discountFactor=d.get("discountFactor", 0.99),
                    learningRateActor=d.get("learningRateActor", 0.001),
                    learningRateCritic=d.get("learningRateCritic", 0.001),
                    tau=d.get("tau", 0.005),
                    modelUpdates=d.get("modelUpdates", 1),
                    noiseSD=d.get("noiseSD", 0.5),
                    noiseDecay=d.get("noiseDecay", 1e-6),
                )

            if "greedy" in p:
                g = p["greedy"]
                pricing.greedy = LoadProportionalConfig(
                    lowThreshold=g.get("lowThreshold", 0.30),
                    highThreshold=g.get("highThreshold", 0.70),
                    minimumPrice=g.get("minimumPrice", 0.30),
                    maximumPrice=g.get("maximumPrice", 1.00),
                )

            if "stackelberg" in p:
                s = p["stackelberg"]
                pricing.stackelberg = StackelbergConfig(
                    gamma=max(0.0, s.get("gamma", 1.0))
                )

            if "lyapunov" in p:
                lp = p["lyapunov"]
                pricing.lyapunov = LyapunovConfig(v=lp.get("v", 10.0))

            if "fixed" in p:
                fp = p["fixed"]
                pricing.fixed = FixedPricingConfig(price=float(fp.get("price", 0.5)))

            config.pricing = pricing

        # Execution config
        if "execution" in data:
            e = data["execution"]
            config.execution = ExecutionConfig(
                mode=e.get("mode", "both"),
                train=e.get("train", False),
                iterations=e.get("iterations", 10),
                forcedDestinationTier=e.get("forcedDestinationTier", "AUTO"),
            )

        # Paths config
        if "paths" in data:
            pt = data["paths"]
            config.paths = PathsConfig(
                outputFolder=pt.get("outputFolder", "ces_output/"),
                modelFolder=pt.get("modelFolder", "ces_models/"),
            )

        # Load pattern config
        if "loadPattern" in data:
            lp = data["loadPattern"]
            config.loadPattern = LoadPatternConfig(
                pattern=lp.get("pattern", "steady"),
                intervals=lp.get("intervals", []),
                multipliers=lp.get("multipliers", []),
            )

        # Applications
        if "applications" in data:
            for app in data["applications"]:
                config.applications.append(
                    ApplicationConfig(
                        name=app.get("name", "App1"),
                        type=app.get("type", "App1"),
                        rate=app.get("rate", app.get("poissonRate", 1.0)),
                        usagePercentage=app.get("usagePercentage", 100.0),
                        latency=app.get("latency", 0.5),
                        containerSizeMin=app.get("containerSizeMin", 0.0),
                        containerSizeMax=app.get("containerSizeMax", 0.0),
                        requestSizeMin=app.get("requestSizeMin", 100.0),
                        requestSizeMax=app.get("requestSizeMax", 1000.0),
                        resultRatioMin=app.get("resultRatioMin", 0.2),
                        resultRatioMax=app.get("resultRatioMax", 0.8),
                        taskLength=app.get("taskLength", 2000),
                    )
                )

        # Orchestration
        if "orchestration" in data:
            config.orchestration = dict(data["orchestration"])
            config.orchestration.setdefault("enabled", True)
            config.orchestration.setdefault("deployment", "EDGE")
        # The simulator requires infrastructure.topology to name the single
        # orchestration algorithm, so derive it when the input leaves it out.
        algorithms = config.orchestration.get("algorithms") or []
        if not (data.get("infrastructure") or {}).get("topology") and len(algorithms) == 1:
            code = {"CENTRALIZED": "C", "HYBRID": "H", "DECENTRALIZED": "D"}.get(
                str(algorithms[0]).upper()
            )
            if code:
                config.infrastructure.topology = code

        # Ensure at least one application so Java's applicationList is never empty
        if not config.applications:
            config.applications.append(
                ApplicationConfig(
                    name="App1",
                    type="App1",
                    rate=1.0,
                    taskLength=2000,
                )
            )

        return config

    @staticmethod
    def _parse_legacy_format(data: dict) -> SimConfig:
        """Parse legacy snake_case format from API."""
        ConfigAdapter._reject_worker_lifecycle(data)
        config = SimConfig()
        task_trace = data.get("task_trace", data.get("taskTrace"))
        if task_trace:
            config.taskTrace = TaskTraceConfig(**task_trace)

        # Simulation
        config.simulation = SimulationConfig(
            duration=data.get("duration", 60),
            seed=data.get("seed", 42),
            evaluationSeed=data.get("evaluation_seed", data.get("evaluationSeed")),
            parallelSimulation=data.get(
                "parallel_simulation", data.get("parallelSimulation", False)
            ),
            updateInterval=data.get("update_interval", data.get("updateInterval", 1.0)),
            batchSize=data.get(
                "sim_batch_size",
                data.get("simulation_batch_size", data.get("batchSize", 100)),
            ),
            waitForAllTasks=data.get(
                "wait_for_all_tasks", data.get("waitForAllTasks", True)
            ),
            maxTaskDrainSeconds=data.get(
                "max_task_drain_seconds", data.get("maxTaskDrainSeconds", 5.0)
            ),
            networkUpdateIntervalSeconds=data.get(
                "network_update_interval", data.get("networkUpdateIntervalSeconds", 1.0)
            ),
            realisticNetworkModel=data.get(
                "realistic_network_model", data.get("realisticNetworkModel", True)
            ),
        )
        config.economics = EconomicsConfig(**data.get("economics_config", {}))
        config.decision = DecisionConfig(**data.get("decision_config", {}))
        config.slo = SloConfig(**data.get("slo_config", {}))
        config.carbon = CarbonConfig(**data.get("carbon_config", {}))
        if data.get("providers"):
            config.providers = [
                ConfigAdapter._parse_provider(value) for value in data["providers"]
            ]
            config.broker = BrokerConfig(
                **data.get("broker_config", data.get("broker", {}))
            )
        if data.get("workload_calibration"):
            config.workloadCalibration = WorkloadCalibrationConfig(
                **data["workload_calibration"]
            )

        # Map
        config.map = MapConfig(
            length=data.get("map_length", 1100),
            width=data.get("map_width", 1100),
            edgeDevicesRange=data.get("edge_devices_range", 48),
            edgeDatacentersCoverage=data.get("coverage_radius", 48),
        )
        if "placement" in data:
            config.placement = ConfigAdapter._parse_placement(data["placement"])

        # Network (from frontend network_config or defaults)
        if "network_config" in data:
            nc = data["network_config"]
            for key in ["wan", "wifi", "cellular", "man", "ethernet"]:
                if key in nc:
                    config.network[key] = ConfigAdapter._parse_network_config(nc[key])

        # Infrastructure
        config.infrastructure = InfrastructureConfig(
            topology=data.get("topology", "C"),
            serverCount=data.get("server_count", 20),
            heterogeneous=data.get("heterogeneous", False),
            deviceCount=data.get("device_count", 1000),
            cloud=CloudSpec(**data.get("cloud_config", {})),
        )

        topology_code = str(data.get("topology", "C")).upper()
        algorithm = {"C": "CENTRALIZED", "H": "HYBRID", "D": "DECENTRALIZED"}.get(
            topology_code, topology_code
        )
        architecture = str(
            data.get("orchestration", data.get("architecture", "EDGE_ONLY"))
        ).upper()
        if architecture == "CLOUD_EDGE":
            architecture = "EDGE_AND_CLOUD"
        config.orchestration = {
            "architectures": [architecture],
            "algorithms": [algorithm],
            "enabled": True,
            "deployment": "EDGE",
        }
        if architecture in {"CLOUD_ONLY", "EDGE_AND_CLOUD", "MIST_AND_CLOUD", "ALL"}:
            if config.infrastructure.cloud.count == 0:
                config.infrastructure.cloud.count = 1

        if "nodes" in data:
            for node_data in data["nodes"]:
                config.infrastructure.nodes.append(TopologyNode(**node_data))

        if "links" in data:
            for link_data in data["links"]:
                config.infrastructure.links.append(
                    ConfigAdapter._parse_topology_link(link_data)
                )

        device_classes = data.get("device_classes", data.get("deviceClasses"))
        if device_classes is not None:
            config.infrastructure.deviceClasses = ConfigAdapter._parse_device_classes(
                device_classes
            )

        # Server classes from hetero_configs or homo_config
        if data.get("heterogeneous") and data.get("hetero_configs"):
            for cls_name, cls_data in data["hetero_configs"].items():
                config.infrastructure.serverClasses[cls_name] = ServerSpec(
                    cores=cls_data.get("cores", 20),
                    mips=cls_data.get("mips", 23809),
                    ram=cls_data.get("ram", 115663),
                    storage=cls_data.get("storage", 1893492),
                    idleConsumption=cls_data.get("idleConsumption", 125),
                    maxConsumption=cls_data.get("maxConsumption", 220),
                    count=cls_data.get("count", 1),
                    serviceTimeProfile=cls_data.get("serviceTimeProfile"),
                    serviceTimeProfiles=cls_data.get("serviceTimeProfiles"),
                    cpuSharing=cls_data.get("cpuSharing"),
                    nonCpuDelayProfile=cls_data.get("nonCpuDelayProfile"),
                    nonCpuDelayProfiles=cls_data.get("nonCpuDelayProfiles"),
                    swapCapacityMiB=cls_data.get("swapCapacityMiB"),
                )
        elif data.get("heterogeneous") and not data.get("hetero_configs"):
            # Load heterogeneous server specs from the reference config file.
            # Specs follow the constant-aggregate-capacity principle: total RAM and
            # Storage are invariant across server counts (20/50/100/200).
            n_servers = data.get("server_count", 20)
            specs = _load_hetero_server_specs(n_servers)
            for cls_name, cls_data in specs.items():
                config.infrastructure.serverClasses[cls_name] = ServerSpec(
                    cores=cls_data["cores"],
                    mips=cls_data["mips"],
                    ram=cls_data["ram"],
                    storage=cls_data["storage"],
                    idleConsumption=cls_data["idleConsumption"],
                    maxConsumption=cls_data["maxConsumption"],
                    count=cls_data["count"],
                )
        elif not data.get("heterogeneous") and not data.get("homo_config"):
            # Load homogeneous server spec from the reference config file.
            n_servers = data.get("server_count", 20)
            homo_spec = _load_homo_server_spec(n_servers)
            config.infrastructure.serverClasses["baseline"] = ServerSpec(
                cores=homo_spec["cores"],
                mips=homo_spec["mips"],
                ram=homo_spec["ram"],
                storage=homo_spec["storage"],
                idleConsumption=homo_spec["idleConsumption"],
                maxConsumption=homo_spec["maxConsumption"],
                count=n_servers,
            )
        elif not data.get("heterogeneous") and data.get("homo_config"):
            # For homogeneous, we create a single 'baseline' server class
            hc = data["homo_config"]
            config.infrastructure.serverClasses["baseline"] = ServerSpec(
                cores=hc.get("cores", 20),
                mips=hc.get("mips", 23809),
                ram=hc.get("ram", 115663),
                storage=hc.get("storage", 1893492),
                idleConsumption=hc.get("idleConsumption", 125),
                maxConsumption=hc.get("maxConsumption", 220),
                count=data.get("server_count", 20),
            )

        # Pricing
        pricing_model = (
            canonicalize_pricing_model(
                data.get("pricing_model", data.get("pricingModel", DDPG)),
                default=DDPG,
            )
            or DDPG
        )
        config.pricing = PricingConfig(model=pricing_model)

        # DDPG config from ddpg_config
        if data.get("ddpg_config"):
            dc = data["ddpg_config"]
            config.pricing.ddpg = DDPGConfig(
                randomDecisionSteps=dc.get(
                    "randomDecisionSteps", dc.get("random_decision_steps", 0)
                ),
                replayBufferSize=dc.get(
                    "replayBufferSize", dc.get("replay_buffer_size", 2000)
                ),
                batchSize=dc.get("batchSize", dc.get("batch_size", 128)),
                discountFactor=dc.get(
                    "discountFactor", dc.get("discount_factor", 0.99)
                ),
                learningRateActor=dc.get(
                    "learningRateActor", dc.get("learning_rate_actor", 0.001)
                ),
                learningRateCritic=dc.get(
                    "learningRateCritic", dc.get("learning_rate_critic", 0.001)
                ),
                tau=dc.get("tau", 0.005),
                modelUpdates=dc.get("modelUpdates", dc.get("model_updates", 1)),
                noiseSD=dc.get("noiseSD", dc.get("noise_sd", 0.5)),
                noiseDecay=dc.get("noiseDecay", dc.get("noise_decay", 1e-6)),
            )

        # Greedy config
        if data.get("greedy_config"):
            gc = data["greedy_config"]
            config.pricing.greedy = LoadProportionalConfig(
                lowThreshold=gc.get("lowThreshold", gc.get("low_threshold", 0.30)),
                highThreshold=gc.get("highThreshold", gc.get("high_threshold", 0.70)),
                minimumPrice=gc.get("minimumPrice", gc.get("minimum_price", 0.30)),
                maximumPrice=gc.get("maximumPrice", gc.get("maximum_price", 1.00)),
            )

        # Stackelberg config
        if data.get("stackelberg_config"):
            sc = data["stackelberg_config"]
            config.pricing.stackelberg = StackelbergConfig(
                gamma=max(0.0, sc.get("gamma", 1.0)),
            )

        # Lyapunov config
        if data.get("lyapunov_config"):
            lc = data["lyapunov_config"]
            config.pricing.lyapunov = LyapunovConfig(v=lc.get("v", 10.0))

        if data.get("fixed_config"):
            fc = data["fixed_config"]
            config.pricing.fixed = FixedPricingConfig(price=float(fc.get("price", 0.5)))
        elif "fixed_price" in data:
            config.pricing.fixed = FixedPricingConfig(price=float(data["fixed_price"]))

        # Execution
        config.execution = ExecutionConfig(
            mode=data.get("execution_mode", data.get("action", "both")),
            train=data.get("train", False),
            iterations=data.get("iterations", 1),
            forcedDestinationTier=data.get("forced_destination_tier", "AUTO"),
        )

        # Load pattern
        load_pattern = (
            str(data.get("load_pattern", "steady") or "steady").strip().lower()
        )
        lp = LoadPatternConfig(pattern=load_pattern)

        # Prefer explicit Java-style pattern string if present.
        java_lp = data.get("_java_load_pattern")
        if java_lp:
            ConfigAdapter._parse_load_pattern_string(lp, str(java_lp))
        else:
            # Materialize named load patterns into concrete intervals/multipliers so
            # Java always receives an actionable configuration. An unknown name
            # raises instead of running steady load under the requested label.
            from services.stress_test_manager import get_load_pattern_config

            duration_minutes = max(1, int(config.simulation.duration))
            pattern_cfg = get_load_pattern_config(load_pattern, duration_minutes)
            lp.multipliers = [float(m) for m in pattern_cfg["task_rate_multiplier"]]
            lp.intervals = [float(i) for i in pattern_cfg["intervals"]]

        config.loadPattern = lp

        # Applications from frontend payload
        if "applications" in data and data["applications"]:
            for app in data["applications"]:
                config.applications.append(
                    ApplicationConfig(
                        name=app.get("name", "App1"),
                        type=app.get("type", app.get("name", "App1")),
                        rate=app.get("rate", 1.0),
                        usagePercentage=app.get("usagePercentage", 100.0),
                        latency=app.get("latency", 0.5),
                        containerSizeMin=app.get("containerSizeMin", 0.0),
                        containerSizeMax=app.get("containerSizeMax", 0.0),
                        requestSizeMin=app.get("requestSizeMin", 100.0),
                        requestSizeMax=app.get("requestSizeMax", 1000.0),
                        resultRatioMin=app.get("resultRatioMin", 0.2),
                        resultRatioMax=app.get("resultRatioMax", 0.8),
                        taskLength=app.get("taskLength", 2000),
                    )
                )

        # Ensure at least one default app if none provided
        if not config.applications:
            config.applications.append(
                ApplicationConfig(name="App1", type="App1", rate=1.0, taskLength=2000)
            )

        return config

    @staticmethod
    def _parse_load_pattern_string(lp: LoadPatternConfig, pattern_str: str):
        """Parse load pattern from string format like '1.0:60,2.0:30'."""
        if not pattern_str:
            return
        pairs = pattern_str.split(",")
        lp.multipliers = []
        lp.intervals = []
        for pair in pairs:
            parts = pair.strip().split(":")
            if len(parts) == 2:
                lp.multipliers.append(float(parts[0]))
                lp.intervals.append(float(parts[1]))

    @staticmethod
    def to_json_for_java(config: SimConfig) -> str:
        """
        Generate JSON string for Java JsonConfigLoader.

        Args:
            config: SimConfig instance

        Returns:
            JSON string for --config flag
        """
        result = {
            "version": config.version,
            "pricing_model": config.pricing.model,
            "execution_mode": config.execution.mode,
            "simulation": {
                "duration": config.simulation.duration,
                "seed": config.simulation.seed,
                "evaluationSeed": (
                    config.simulation.evaluationSeed
                    if config.simulation.evaluationSeed is not None
                    else config.simulation.seed + 100
                ),
                "parallelSimulation": config.simulation.parallelSimulation,
                "updateInterval": config.simulation.updateInterval,
                "batchSize": config.simulation.batchSize,
                "waitForAllTasks": config.simulation.waitForAllTasks,
                "maxTaskDrainSeconds": config.simulation.maxTaskDrainSeconds,
                "networkUpdateIntervalSeconds": config.simulation.networkUpdateIntervalSeconds,
                "realisticNetworkModel": config.simulation.realisticNetworkModel,
            },
            "map": {
                "length": config.map.length,
                "width": config.map.width,
                "edgeDevicesRange": config.map.edgeDevicesRange,
                "edgeDatacentersCoverage": config.map.edgeDatacentersCoverage,
            },
            "placement": ConfigAdapter._placement_dict(config.placement),
            "network": {
                **{
                    name: {
                        key: value for key, value in asdict(nc).items() if value is not None
                    }
                    for name, nc in config.network.items()
                },
                "energy": asdict(config.networkEnergy),
            },
            "economics": asdict(config.economics),
            "decision": asdict(config.decision),
            "slo": asdict(config.slo),
            "carbon": asdict(config.carbon),
            "workloadCalibration": asdict(config.workloadCalibration),
            "infrastructure": {
                "topology": config.infrastructure.topology,
                "serverCount": config.infrastructure.serverCount,
                "heterogeneous": config.infrastructure.heterogeneous,
                "deviceCount": config.infrastructure.deviceCount,
                "serverClasses": {
                    name: {
                        key: value
                        for key, value in asdict(spec).items()
                        if value is not None
                    }
                    for name, spec in config.infrastructure.serverClasses.items()
                },
                "deviceClasses": {
                    name: asdict(spec)
                    for name, spec in config.infrastructure.deviceClasses.items()
                },
                "nodes": [
                    {k: v for k, v in asdict(n).items() if v is not None}
                    for n in config.infrastructure.nodes
                ],
                "links": [
                    {
                        key: value
                        for key, value in asdict(link).items()
                        if value is not None
                    }
                    for link in config.infrastructure.links
                ],
                "cloud": {
                    key: value
                    for key, value in asdict(config.infrastructure.cloud).items()
                    if value is not None
                },
            },
            "pricing": {
                "model": java_pricing_model_token(config.pricing.model, default=DDPG)
                or DDPG,
                "ddpg": asdict(config.pricing.ddpg),
                "stackelberg": asdict(config.pricing.stackelberg),
                "greedy": asdict(config.pricing.greedy),
                "lyapunov": asdict(config.pricing.lyapunov),
                "fixed": asdict(config.pricing.fixed),
            },
            "execution": {
                "mode": config.execution.mode,
                "train": config.execution.train,
                "iterations": config.execution.iterations,
                "forcedDestinationTier": config.execution.forcedDestinationTier,
            },
            "paths": {
                "outputFolder": config.paths.outputFolder,
                "modelFolder": config.paths.modelFolder,
            },
            "orchestration": config.orchestration,
        }

        if config.providers:
            result["version"] = "2.0"
            result["providers"] = [asdict(provider) for provider in config.providers]
            result["broker"] = asdict(config.broker)

        # Add load pattern if configured
        if config.loadPattern.multipliers and config.loadPattern.intervals:
            result["loadPattern"] = {
                "pattern": config.loadPattern.pattern,
                "multipliers": config.loadPattern.multipliers,
                "intervals": config.loadPattern.intervals,
            }

        # Applications — always emit at least one default so Java's applicationList is never empty.
        # An empty list causes CesTaskGenerator to crash with IndexOutOfBoundsException
        # when it calls applicationList.get(applicationList.size() - 1).
        if config.applications:
            result["applications"] = [asdict(app) for app in config.applications]
        else:
            result["applications"] = [
                asdict(
                    ApplicationConfig(
                        name="App1",
                        type="App1",
                        rate=1.0,
                        usagePercentage=100.0,
                        latency=0.5,
                        containerSizeMin=0.0,
                        containerSizeMax=0.0,
                        requestSizeMin=100.0,
                        requestSizeMax=1000.0,
                        resultRatioMin=0.2,
                        resultRatioMax=0.8,
                        taskLength=2000,
                    )
                )
            ]

        if config.taskTrace is not None:
            task_trace = asdict(config.taskTrace)
            if config.taskTrace.schema != "ces-task-trace/v2":
                task_trace.pop("source", None)
                task_trace.pop("derivation", None)
            result["taskTrace"] = task_trace

        return json.dumps(result, indent=2)

    @staticmethod
    def to_legacy_dict(config: SimConfig) -> Dict[str, Any]:
        """
        Convert SimConfig back to legacy snake_case format.
        Used for compatibility with existing worker code.

        Args:
            config: SimConfig instance

        Returns:
            Dictionary in legacy API format
        """
        result = {
            "topology": config.infrastructure.topology,
            "server_count": config.infrastructure.serverCount,
            "heterogeneous": config.infrastructure.heterogeneous,
            "device_count": config.infrastructure.deviceCount,
            "duration": config.simulation.duration,
            "seed": config.simulation.seed,
            "evaluation_seed": (
                config.simulation.evaluationSeed
                if config.simulation.evaluationSeed is not None
                else config.simulation.seed + 100
            ),
            "parallel_simulation": config.simulation.parallelSimulation,
            "update_interval": config.simulation.updateInterval,
            "sim_batch_size": config.simulation.batchSize,
            "wait_for_all_tasks": config.simulation.waitForAllTasks,
            "max_task_drain_seconds": config.simulation.maxTaskDrainSeconds,
            "network_update_interval": config.simulation.networkUpdateIntervalSeconds,
            "realistic_network_model": config.simulation.realisticNetworkModel,
            "pricing_model": canonicalize_pricing_model(
                config.pricing.model, default=DDPG
            )
            or DDPG,
            "execution_mode": config.execution.mode,
            "action": config.execution.mode,
            "train": config.execution.train,
            "iterations": config.execution.iterations,
            "map_length": config.map.length,
            "map_width": config.map.width,
            "coverage_radius": config.map.edgeDatacentersCoverage,
            "load_pattern": config.loadPattern.pattern,
            "orchestration": config.orchestration["architectures"][0],
            "cloud_config": asdict(config.infrastructure.cloud),
            "economics_config": asdict(config.economics),
            "decision_config": asdict(config.decision),
            "slo_config": asdict(config.slo),
            "carbon_config": asdict(config.carbon),
            "workload_calibration": asdict(config.workloadCalibration),
            "network_config": {
                name: asdict(link) for name, link in config.network.items()
            },
            "device_classes": {
                name: asdict(spec)
                for name, spec in config.infrastructure.deviceClasses.items()
            },
            "applications": [asdict(app) for app in config.applications],
            "placement": ConfigAdapter._placement_dict(config.placement),
            "nodes": [
                {key: value for key, value in asdict(node).items() if value is not None}
                for node in config.infrastructure.nodes
            ],
            "links": [asdict(link) for link in config.infrastructure.links],
        }

        # DDPG config
        result["ddpg_config"] = {
            "randomDecisionSteps": config.pricing.ddpg.randomDecisionSteps,
            "replayBufferSize": config.pricing.ddpg.replayBufferSize,
            "batchSize": config.pricing.ddpg.batchSize,
            "discountFactor": config.pricing.ddpg.discountFactor,
            "learningRateActor": config.pricing.ddpg.learningRateActor,
            "learningRateCritic": config.pricing.ddpg.learningRateCritic,
            "tau": config.pricing.ddpg.tau,
            "modelUpdates": config.pricing.ddpg.modelUpdates,
            "noiseSD": config.pricing.ddpg.noiseSD,
            "noiseDecay": config.pricing.ddpg.noiseDecay,
        }

        # Greedy config
        result["greedy_config"] = {
            "lowThreshold": config.pricing.greedy.lowThreshold,
            "highThreshold": config.pricing.greedy.highThreshold,
            "minimumPrice": config.pricing.greedy.minimumPrice,
            "maximumPrice": config.pricing.greedy.maximumPrice,
        }

        # Stackelberg config
        result["stackelberg_config"] = {
            "gamma": config.pricing.stackelberg.gamma,
        }

        # Lyapunov config
        result["lyapunov_config"] = {
            "v": config.pricing.lyapunov.v,
        }

        result["fixed_config"] = {"price": config.pricing.fixed.price}
        result["fixed_price"] = config.pricing.fixed.price

        # Server classes
        if config.infrastructure.serverClasses:
            result["hetero_configs"] = {
                name: asdict(spec)
                for name, spec in config.infrastructure.serverClasses.items()
            }

        # Load pattern for Java
        if config.loadPattern.multipliers and config.loadPattern.intervals:
            result["_java_load_pattern"] = ",".join(
                [
                    f"{m}:{i}"
                    for m, i in zip(
                        config.loadPattern.multipliers, config.loadPattern.intervals
                    )
                ]
            )

        return result

    @staticmethod
    def validate(config: dict) -> Tuple[bool, str]:
        """
        Validate configuration against schema rules.

        Args:
            config: Configuration dictionary to validate

        Returns:
            Tuple of (is_valid, error_message)
        """
        try:
            # Try to parse it
            parsed = ConfigAdapter.from_dict(config)

            # Basic validation rules
            duration = config.get(
                "duration", config.get("simulation", {}).get("duration", 60)
            )
            if duration <= 0:
                return False, "Duration must be positive"

            server_count = config.get(
                "server_count", config.get("infrastructure", {}).get("serverCount", 20)
            )
            if server_count <= 0:
                return False, "Server count must be positive"

            device_count = config.get(
                "device_count",
                config.get("infrastructure", {}).get("deviceCount", 1000),
            )
            if device_count <= 0:
                return False, "Device count must be positive"

            # Validate pricing model
            pricing_model = canonicalize_pricing_model(
                config.get(
                    "pricing_model", config.get("pricing", {}).get("model", DDPG)
                ),
                default=DDPG,
            )
            valid_models = [
                DDPG,
                STACKELBERG,
                LOAD_PROPORTIONAL,
                LYAPUNOV,
                FIXED,
            ]
            if pricing_model not in valid_models:
                return (
                    False,
                    f"Invalid pricing model: {pricing_model}. Must be one of: {valid_models}",
                )

            fixed_section = config.get(
                "fixed_config", config.get("pricing", {}).get("fixed", {})
            )
            fixed_price = config.get("fixed_price", fixed_section.get("price", 0.5))
            if pricing_model == FIXED and not 0.0 <= float(fixed_price) <= 1.0:
                return False, "Fixed price must be in [0, 1]"

            # Validate topology
            topology = config.get(
                "topology", config.get("infrastructure", {}).get("topology", "C")
            )
            valid_topologies = ["C", "H", "D", "CENTRALIZED", "HYBRID", "DECENTRALIZED"]
            if topology.upper() not in valid_topologies:
                return (
                    False,
                    f"Invalid topology: {topology}. Must be one of: {valid_topologies}",
                )

            cloud = parsed.infrastructure.cloud

            if parsed.simulation.seed < 0:
                return False, "Training seed must be non-negative"
            if (
                parsed.simulation.evaluationSeed is not None
                and parsed.simulation.evaluationSeed < 0
            ):
                return False, "Evaluation seed must be non-negative"
            if pricing_model == DDPG and str(parsed.execution.mode).strip().lower() == "both":
                # The container trains round r with seed + r - 1.
                first_seed = parsed.simulation.seed
                last_seed = first_seed + max(1, int(parsed.execution.iterations)) - 1
                eval_seed = (
                    parsed.simulation.evaluationSeed
                    if parsed.simulation.evaluationSeed is not None
                    else first_seed + 100
                )
                if first_seed <= eval_seed <= last_seed:
                    return (
                        False,
                        f"Evaluation seed {eval_seed} is one of the DDPG training seeds "
                        f"{first_seed}..{last_seed}; set evaluation_seed outside this range",
                    )
            if parsed.pricing.greedy is not None:
                greedy = parsed.pricing.greedy
                if (
                    not math.isfinite(greedy.lowThreshold)
                    or not math.isfinite(greedy.highThreshold)
                    or not (0.0 <= greedy.lowThreshold <= greedy.highThreshold <= 1.0)
                ):
                    return (
                        False,
                        "Load-Proportional thresholds must be finite with 0 <= lowThreshold <= highThreshold <= 1",
                    )
                if (
                    not math.isfinite(greedy.minimumPrice)
                    or not math.isfinite(greedy.maximumPrice)
                    or not (0.0 <= greedy.minimumPrice <= greedy.maximumPrice <= 1.0)
                ):
                    return (
                        False,
                        "Load-Proportional prices must be finite with 0 <= minimumPrice <= maximumPrice <= 1",
                    )
            if cloud.count < 0:
                return False, "Cloud count must be non-negative"
            if min(cloud.cores, cloud.mips, cloud.ram, cloud.storage) <= 0:
                return False, "Cloud capacity fields must be positive"
            if cloud.idleConsumption < 0 or cloud.maxConsumption < 0:
                return False, "Cloud power fields must be non-negative"
            if cloud.maxConsumption < cloud.idleConsumption:
                return (
                    False,
                    "Cloud maxConsumption must be greater than or equal to idleConsumption",
                )
            if (
                not math.isfinite(cloud.priceAction)
                or not 0.0 <= cloud.priceAction <= 1.0
            ):
                return False, "Cloud priceAction must be finite and in [0, 1]"

            economics = parsed.economics
            if len(economics.currencyCode) != 3 or not economics.currencyCode.isupper():
                return False, "currencyCode must be a three-letter uppercase code"
            cost_parameters = (
                economics.electricityPricePerKWh,
                economics.ingressCostPerGb,
                economics.egressCostPerGb,
                economics.edgeInfrastructureCostPerServerHour,
                economics.cloudInfrastructureCostPerServerHour,
            )
            if any(not math.isfinite(value) or value < 0 for value in cost_parameters):
                return False, "economic cost parameters must be finite and non-negative"
            if (
                not math.isfinite(economics.powerUsageEffectiveness)
                or economics.powerUsageEffectiveness < 1
            ):
                return False, "powerUsageEffectiveness must be finite and at least 1"
            if (
                not math.isfinite(economics.maxTariffPerGi)
                or economics.maxTariffPerGi <= 0
            ):
                return False, "maxTariffPerGi must be finite and positive"
            if (
                not math.isfinite(economics.referencePriceAction)
                or not 0 <= economics.referencePriceAction <= 1
            ):
                return False, "referencePriceAction must be finite and in [0, 1]"
            if (
                not math.isfinite(economics.slaPenaltyFraction)
                or not 0 <= economics.slaPenaltyFraction <= 1
            ):
                return False, "slaPenaltyFraction must be finite and in [0, 1]"
            if (
                not math.isfinite(economics.pricingIntervalSeconds)
                or not 0 < economics.pricingIntervalSeconds <= 3600
            ):
                return False, "pricingIntervalSeconds must be finite and in (0, 3600]"

            valid_policies = {
                "WEIGHTED",
                "LATENCY_FIRST",
                "CARBON_FIRST",
                "ENERGY_FIRST",
                "PAYMENT_FIRST",
            }
            if parsed.decision.policy not in valid_policies:
                return (
                    False,
                    f"decision.policy must be one of: {sorted(valid_policies)}",
                )
            if parsed.decision.policy == "CARBON_FIRST" and not parsed.carbon.enabled:
                return False, "CARBON_FIRST requires carbon accounting to be enabled"
            if not parsed.carbon.enabled and (
                parsed.slo.maxCarbonPerTaskGco2 is not None
                or parsed.slo.maxOperationalCarbonRateGco2PerHour is not None
            ):
                return False, "carbon SLOs require carbon accounting to be enabled"
            if (
                not math.isfinite(parsed.slo.completionSafetyMargin)
                or not 1 <= parsed.slo.completionSafetyMargin <= 10
            ):
                return False, "slo.completionSafetyMargin must be finite and in [1, 10]"
            if (
                not math.isfinite(parsed.slo.minSuccessRate)
                or not 0 <= parsed.slo.minSuccessRate <= 1
            ):
                return False, "slo.minSuccessRate must be finite and in [0, 1]"
            optional_slo_limits = (
                parsed.slo.maxPaymentPerTask,
                parsed.slo.maxCarbonPerTaskGco2,
                parsed.slo.maxOperationalCarbonRateGco2PerHour,
            )
            if any(
                value is not None and (not math.isfinite(value) or value < 0)
                for value in optional_slo_limits
            ):
                return False, "optional SLO limits must be finite and non-negative"
            carbon_intensities = (
                parsed.carbon.deviceIntensityGco2PerKWh,
                parsed.carbon.edgeIntensityGco2PerKWh,
                parsed.carbon.defaultCloudIntensityGco2PerKWh,
            )
            if any(
                not math.isfinite(value) or value < 0 for value in carbon_intensities
            ):
                return False, "carbon intensities must be finite and non-negative"
            if not parsed.carbon.sourceLabel.strip():
                return False, "carbon.sourceLabel must not be blank"

            task_trace_error = _task_trace_error(parsed.taskTrace, parsed)
            if task_trace_error:
                return False, task_trace_error
            if parsed.execution.forcedDestinationTier not in {
                "AUTO",
                "DEVICE",
                "EDGE",
                "CLOUD",
            }:
                return False, "execution.forcedDestinationTier is invalid"
            if (
                parsed.execution.forcedDestinationTier != "AUTO"
                and parsed.taskTrace is None
            ):
                return False, "forcedDestinationTier requires an immutable task trace"

            for link_name, link in parsed.network.items():
                if (
                    not math.isfinite(link.latency)
                    or link.latency < 0
                    or not math.isfinite(link.bandwidth)
                    or link.bandwidth <= 0
                ):
                    return (
                        False,
                        f"Network link {link_name!r} has invalid latency or bandwidth",
                    )
                variability_error = _link_variability_error(link.variability)
                if variability_error:
                    return False, f"Network link {link_name!r}: {variability_error}"
                up_error = _link_variability_error(link.upVariability)
                if up_error:
                    return False, f"Network link {link_name!r} up direction: {up_error}"
                down_error = _link_variability_error(link.downVariability)
                if down_error:
                    return (
                        False,
                        f"Network link {link_name!r} down direction: {down_error}",
                    )

            placement = parsed.placement
            if placement.coordinateSystem != "cartesian_meters":
                return False, "placement.coordinateSystem must be cartesian_meters"
            if placement.devices.mode not in {"uniform", "weighted_zones"}:
                return False, "placement.devices.mode must be uniform or weighted_zones"
            if (
                placement.devices.mode == "weighted_zones"
                and not placement.devices.zones
            ):
                return (
                    False,
                    "weighted_zones device placement requires at least one zone",
                )
            zone_ids: set[str] = set()
            for zone in placement.devices.zones:
                if not zone.id or zone.id in zone_ids:
                    return False, "Device zone ids must be non-empty and unique"
                zone_ids.add(zone.id)
                values = (zone.x, zone.y, zone.radius, zone.weight)
                if any(not math.isfinite(value) for value in values):
                    return False, "Device zone values must be finite"
                if zone.radius <= 0 or zone.weight <= 0:
                    return False, "Device zone radius and weight must be positive"
                if (
                    zone.x - zone.radius < 0
                    or zone.x + zone.radius > parsed.map.width
                    or zone.y - zone.radius < 0
                    or zone.y + zone.radius > parsed.map.length
                ):
                    return False, f"Device zone {zone.id!r} must fit inside the map"

            site_ids: set[str] = set()
            for site in placement.edgeSites:
                if not site.id or site.id in site_ids:
                    return False, "Edge site ids must be non-empty and unique"
                site_ids.add(site.id)
                if site.tier not in {"LOCAL_EDGE", "REGIONAL_EDGE"}:
                    return False, f"Invalid Edge site tier: {site.tier}"
                if not (
                    0 <= site.x <= parsed.map.width and 0 <= site.y <= parsed.map.length
                ):
                    return False, f"Edge site {site.id!r} lies outside the map"
                if (
                    site.serverCount <= 0
                    or not math.isfinite(site.accessLatency)
                    or site.accessLatency <= 0
                    or not math.isfinite(site.accessBandwidth)
                    or site.accessBandwidth <= 0
                ):
                    return (
                        False,
                        f"Edge site {site.id!r} has invalid count or access link",
                    )
                variability_error = _link_variability_error(site.accessVariability)
                if variability_error:
                    return False, f"Edge site {site.id!r}: {variability_error}"
            if (
                placement.edgeSites
                and sum(site.serverCount for site in placement.edgeSites)
                != parsed.infrastructure.serverCount
            ):
                return (
                    False,
                    "Edge site server counts must match infrastructure.serverCount",
                )

            region_ids: set[str] = set()
            for region in placement.cloudRegions:
                if not region.id or region.id in region_ids or region.id in site_ids:
                    return False, "Placement ids must be globally unique"
                region_ids.add(region.id)
                if (
                    region.serverCount <= 0
                    or not math.isfinite(region.accessLatency)
                    or region.accessLatency <= 0
                    or not math.isfinite(region.accessBandwidth)
                    or region.accessBandwidth <= 0
                ):
                    return (
                        False,
                        f"Cloud region {region.id!r} has invalid count or access link",
                    )
                variability_error = _link_variability_error(region.accessVariability)
                if variability_error:
                    return False, f"Cloud region {region.id!r}: {variability_error}"
                if region.gatewaySiteId and region.gatewaySiteId not in site_ids:
                    return (
                        False,
                        f"Cloud region {region.id!r} references an unknown gateway site",
                    )
                if region.carbonIntensityGco2PerKWh is not None and (
                    not math.isfinite(region.carbonIntensityGco2PerKWh)
                    or region.carbonIntensityGco2PerKWh < 0
                ):
                    return (
                        False,
                        f"Cloud region {region.id!r} has invalid carbon intensity",
                    )
                if region.priceAction is not None and (
                    not math.isfinite(region.priceAction)
                    or not 0 <= region.priceAction <= 1
                ):
                    return False, f"Cloud region {region.id!r} has invalid priceAction"
            if (
                placement.cloudRegions
                and sum(region.serverCount for region in placement.cloudRegions)
                != cloud.count
            ):
                return (
                    False,
                    "Cloud region server counts must match infrastructure.cloud.count",
                )

            for index, link in enumerate(parsed.infrastructure.links):
                variability_error = _link_variability_error(link.variability)
                if variability_error:
                    return False, f"Infrastructure link {index}: {variability_error}"
                reverse_variability_error = _link_variability_error(
                    link.reverseVariability
                )
                if reverse_variability_error:
                    return (
                        False,
                        f"Infrastructure reverse link {index}: {reverse_variability_error}",
                    )

            return True, ""

        except Exception as e:
            return False, f"Configuration parsing failed: {str(e)}"

    @staticmethod
    def load_from_file(path: str) -> SimConfig:
        """
        Load configuration from a JSON file.

        Args:
            path: Path to the JSON configuration file

        Returns:
            SimConfig instance
        """
        with open(path, "r") as f:
            data = json.load(f)
        return ConfigAdapter.from_dict(data)

    @staticmethod
    def save_to_file(config: SimConfig, path: str):
        """
        Save configuration to a JSON file.

        Args:
            config: SimConfig instance
            path: Path to save the JSON configuration file
        """
        json_str = ConfigAdapter.to_json_for_java(config)
        with open(path, "w") as f:
            f.write(json_str)

    @staticmethod
    def from_topology_data(
        config: SimConfig,
        coords: List[Tuple[float, float]],
        servers: List[Tuple[float, float]],
        connections: List[Tuple[Tuple[float, float], Tuple[float, float]]],
        server_classes: Optional[List[str]] = None,
        cluster_count: Optional[int] = None,
    ):
        """
        Populate infrastructure nodes and links from topology generator output.

        Topology-aware cluster head assignment:
          - C / CENTRALIZED : all servers share cluster 0; only the FIRST server is
                              a cluster head and orchestrator (1 pricing agent total).
          - D / DECENTRALIZED: every server is its own cluster head; clusters are
                              numbered sequentially 0, 1, 2, …
          - H / HYBRID       : servers are divided into ``cluster_count`` groups
                              (default: max(1, server_count // 5)); the first server
                              in each group is the head.
        """
        config.infrastructure.nodes = []
        config.infrastructure.links = []

        topology = config.infrastructure.topology.upper()
        n_servers = len(servers)

        # Determine number of clusters for Hybrid
        if topology in ("H", "HYBRID"):
            if cluster_count is None:
                cluster_count = max(1, n_servers // 5)
        else:
            cluster_count = None  # not used for C/D

        # Build ordered list of server coords in iteration order so that we can
        # assign sequential server indices reliably.
        if server_classes is not None and len(server_classes) != n_servers:
            raise ValueError(
                f"Server class sequence has {len(server_classes)} entries for "
                f"{n_servers} servers"
            )

        server_set = set(servers)
        server_order: List[Tuple[float, float]] = [c for c in coords if c in server_set]
        server_rank: Dict[Tuple[float, float], int] = {
            c: idx for idx, c in enumerate(server_order)
        }

        coord_to_id: Dict[Tuple[float, float], str] = {}
        for i, coord in enumerate(coords):
            is_server = coord in server_set
            node_type = "SERVER" if is_server else "AP"

            if is_server:
                s_idx = server_rank[coord]
                node_id = f"server-{s_idx}"

                # Assign server class
                server_class = server_classes[s_idx] if server_classes else None

                # --- topology-aware cluster / head logic ---
                if topology in ("C", "CENTRALIZED"):
                    cluster_id = 0
                    is_head = s_idx == 0  # only the very first server
                    is_orchestrator = is_head  # first server also orchestrates
                elif topology in ("D", "DECENTRALIZED"):
                    cluster_id = s_idx
                    is_head = True  # every server is its own head
                    is_orchestrator = False
                else:  # H / HYBRID
                    servers_per_cluster = max(1, math.ceil(n_servers / cluster_count))
                    cluster_id = min(s_idx // servers_per_cluster, cluster_count - 1)
                    is_head = s_idx == cluster_id * servers_per_cluster
                    is_orchestrator = False

                coord_to_id[coord] = node_id
                config.infrastructure.nodes.append(
                    TopologyNode(
                        id=node_id,
                        x=coord[0],
                        y=coord[1],
                        type=node_type,
                        serverClass=server_class,
                        cluster=cluster_id,
                        isHead=is_head,
                        isOrchestrator=is_orchestrator,
                        isPeripheral=True,
                    )
                )
            else:
                node_id = f"ap-{i}"
                coord_to_id[coord] = node_id
                config.infrastructure.nodes.append(
                    TopologyNode(
                        id=node_id,
                        x=coord[0],
                        y=coord[1],
                        type="AP",
                        cluster=-1,
                        isHead=False,
                        isOrchestrator=False,
                        isPeripheral=True,
                    )
                )

        # Create links
        man = config.network.get("man", NetworkConfig(bandwidth=1000, latency=0.005))
        for node0, node1 in connections:
            if node0 in coord_to_id and node1 in coord_to_id:
                config.infrastructure.links.append(
                    TopologyLink(
                        source=coord_to_id[node0],
                        target=coord_to_id[node1],
                        bandwidth=man.bandwidth,
                        latency=man.latency,
                        type="MAN",
                        variability=deepcopy(man.variability),
                    )
                )

        return config
