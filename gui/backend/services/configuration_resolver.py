"""Canonical, deterministic resolution of a submitted CES experiment.

The preview, pre-run review, queue admission, and worker must resolve the same
request into the same Java JSON document. Keeping that transformation here
prevents a reviewed named-site topology from being replaced by a generated
legacy topology after queueing.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
import hashlib
import json
import random
import statistics
from typing import Any, Mapping

from services.config_adapter import ConfigAdapter, SimConfig, TopologyLink
from services import deployment


@dataclass(frozen=True)
class ResolvedConfiguration:
    """Immutable canonical result and evidence for one submission request."""

    config: SimConfig
    java_config: dict[str, Any]
    canonical_json: str
    sha256: str

    @property
    def node_count(self) -> int:
        return len(self.java_config["infrastructure"].get("nodes", []))

    @property
    def link_count(self) -> int:
        return len(self.java_config["infrastructure"].get("links", []))


def resolve_configuration(request_data: Mapping[str, Any]) -> ResolvedConfiguration:
    """Resolve a request through the one authoritative backend pipeline."""
    data = dict(request_data)
    config = ConfigAdapter.from_dict(data)
    server_count = int(data.get("server_count", config.infrastructure.serverCount))
    seed_value = data.get("seed", 42)
    seed = int(seed_value) if seed_value is not None else 42

    resolved = deployment.resolve_topology(
        width=int(data.get("map_width", config.map.width)),
        length=int(data.get("map_length", config.map.length)),
        coverage=int(data.get("coverage_radius", config.map.edgeDevicesRange)),
        server_count=server_count,
        link_strategy=str(data.get("link_strategy", "tree")),
        placement_strategy=str(data.get("placement_strategy", "degree")),
        seed=seed,
        placement=config.placement,
    )

    config.infrastructure.topology = str(data.get("topology", config.infrastructure.topology))
    config.infrastructure.serverCount = server_count
    ConfigAdapter.from_topology_data(
        config,
        coords=resolved.coordinates,
        servers=resolved.servers,
        connections=resolved.connections,
        server_classes=_server_class_sequence(data, config, server_count, seed),
    )
    deployment.apply_resolved_deployment(config, resolved)
    _apply_provider_design(config)
    _materialize_link_variability(config, seed)
    _apply_workload_calibration(config)

    java_config = json.loads(ConfigAdapter.to_json_for_java(config))
    canonical_json = json.dumps(
        java_config,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return ResolvedConfiguration(
        config=config,
        java_config=java_config,
        canonical_json=canonical_json,
        sha256=hashlib.sha256(canonical_json.encode("utf-8")).hexdigest(),
    )


def _materialize_link_variability(config: SimConfig, seed: int) -> None:
    """Freeze trace baselines and seed offsets into the simulator truth.

    A profile's correlation group deliberately controls phase sharing. Links
    using the same measured path and group receive the same offset, which keeps
    physically symmetric providers exposed to the same network realization.
    """

    def materialize(owner: Any, attribute: str, latency_attribute: str,
                    bandwidth_attribute: str) -> None:
        variability = getattr(owner, attribute, None)
        if variability is None:
            return
        sample_count = len(variability.latencySamplesSeconds)
        if sample_count < 2 or sample_count != len(variability.bandwidthSamplesMbps):
            raise ValueError("Empirical link traces require at least two paired samples")
        setattr(owner, latency_attribute, statistics.median(variability.latencySamplesSeconds))
        setattr(owner, bandwidth_attribute, statistics.median(variability.bandwidthSamplesMbps))
        if variability.offsetStrategy == "FIXED":
            offset = variability.fixedOffset
        else:
            identity = "\0".join((
                str(seed), variability.correlationGroup,
                variability.source.sha256, variability.source.version,
            ))
            offset = int.from_bytes(
                hashlib.sha256(identity.encode("utf-8")).digest()[:8], "big"
            ) % sample_count
        if not 0 <= offset < sample_count:
            raise ValueError("Resolved link-trace offset is outside the sample series")
        variability.realizedOffset = offset

    for network in config.network.values():
        materialize(network, "variability", "latency", "bandwidth")
        materialize(network, "upVariability", "latency", "bandwidth")
        materialize(network, "downVariability", "latency", "bandwidth")
    for site in config.placement.edgeSites:
        materialize(site, "accessVariability", "accessLatency", "accessBandwidth")
    for region in config.placement.cloudRegions:
        materialize(region, "accessVariability", "accessLatency", "accessBandwidth")
    for link in config.infrastructure.links:
        materialize(link, "variability", "latency", "bandwidth")


def _apply_provider_design(config: SimConfig) -> None:
    """Assign, isolate, and validate explicit provider infrastructure.

    In symmetric mode provider A's physical server sequence is the controlled
    baseline. Every other provider receives the same coordinates, server class,
    access-link parameters, and carbon setting. Control topology and pricing are
    intentionally excluded from that physical signature.
    """
    providers = config.providers
    if not providers:
        return
    if len(providers) != 2:
        raise ValueError("The validated CES provider study currently requires exactly two providers")
    provider_ids = [provider.id for provider in providers]
    if len(provider_ids) != len(set(provider_ids)):
        raise ValueError("Provider ids must be unique")
    if any(not provider.id or not provider.name or "," in provider.name for provider in providers):
        raise ValueError("Provider ids/names must be non-empty and names cannot contain commas")
    if any(provider.controlTopology not in {"CENTRALIZED", "DECENTRALIZED"}
           for provider in providers):
        raise ValueError("Provider control topology must be CENTRALIZED or DECENTRALIZED")
    if any(provider.pricing.model not in {"FIXED", "LOAD_PROPORTIONAL"}
           for provider in providers):
        raise ValueError("Provider pricing must be FIXED or LOAD_PROPORTIONAL")
    if any(provider.serverCount <= 0 for provider in providers):
        raise ValueError("Every provider must own at least one Edge server")

    edge_nodes = [node for node in config.infrastructure.nodes if node.type == "SERVER"]
    if sum(provider.serverCount for provider in providers) != len(edge_nodes):
        raise ValueError(
            "Provider server counts must sum to the resolved Edge server count"
        )
    if config.broker.requireSymmetricInfrastructure and len({p.serverCount for p in providers}) != 1:
        raise ValueError("Symmetric provider experiments require equal Edge server counts")

    groups: list[list] = []
    cursor = 0
    for provider_index, provider in enumerate(providers):
        group = edge_nodes[cursor:cursor + provider.serverCount]
        cursor += provider.serverCount
        groups.append(group)
        cluster_base = (provider_index + 1) * 1_000_000
        for local_index, node in enumerate(group):
            node.providerId = provider.id
            if provider.controlTopology == "CENTRALIZED":
                node.cluster = cluster_base
                node.isHead = local_index == 0
                node.isOrchestrator = local_index == 0
            else:
                node.cluster = cluster_base + local_index
                node.isHead = True
                node.isOrchestrator = False

    if config.broker.requireSymmetricInfrastructure:
        baseline = groups[0]
        for group in groups[1:]:
            for source, target in zip(baseline, group, strict=True):
                target.x = source.x
                target.y = source.y
                target.serverClass = source.serverClass
                target.tier = source.tier
                target.siteId = source.siteId
                target.siteName = source.siteName
                target.mips = source.mips
                target.cores = source.cores
                target.ram = source.ram
                target.storage = source.storage
                target.idleConsumption = source.idleConsumption
                target.maxConsumption = source.maxConsumption
                target.carbonIntensityGco2PerKWh = source.carbonIntensityGco2PerKWh

        # Use the same one-hop access attachment for each paired server. This
        # prevents a generated graph's node order from changing path quality.
        edge_ids = {node.id for node in edge_nodes}
        preserved = [
            link for link in config.infrastructure.links
            if link.type == "WAN" or (link.source not in edge_ids and link.target not in edge_ids)
        ]
        access_nodes = [
            node for node in config.infrastructure.nodes
            if node.type == "AP"
        ]
        if not access_nodes:
            raise ValueError("Symmetric provider infrastructure requires at least one access node")
        man = config.network["man"]
        _repair_access_connectivity(preserved, access_nodes, man)
        for local_index, source in enumerate(baseline):
            access = min(
                access_nodes,
                key=lambda node: (node.x - source.x) ** 2 + (node.y - source.y) ** 2,
            )
            for group in groups:
                target = group[local_index]
                preserved.append(TopologyLink(
                    source=target.id,
                    target=access.id,
                    bandwidth=man.bandwidth,
                    latency=man.latency,
                    type="MAN",
                    variability=deepcopy(man.variability),
                ))
        config.infrastructure.links = preserved

    cloud_nodes = [node for node in config.infrastructure.nodes if node.type == "CLOUD"]
    for node in cloud_nodes:
        if node.providerId not in provider_ids:
            raise ValueError(
                f"Cloud node {node.id!r} must reference one of the configured providers"
            )
    if config.broker.requireSymmetricInfrastructure:
        cloud_counts = [sum(node.providerId == provider.id for node in cloud_nodes)
                        for provider in providers]
        if len(set(cloud_counts)) > 1:
            raise ValueError("Symmetric provider experiments require equal Cloud node counts")

        regions_by_provider = {
            provider.id: sorted(
                [region for region in config.placement.cloudRegions
                 if region.providerId == provider.id],
                key=lambda region: region.id,
            )
            for provider in providers
        }
        baseline_regions = regions_by_provider[providers[0].id]
        for provider in providers[1:]:
            compared = regions_by_provider[provider.id]
            if len(compared) != len(baseline_regions):
                raise ValueError("Symmetric provider experiments require paired Cloud regions")
            for baseline_region, region in zip(baseline_regions, compared, strict=True):
                baseline_signature = (
                    baseline_region.serverCount,
                    baseline_region.gatewaySiteId,
                    baseline_region.accessLatency,
                    baseline_region.accessBandwidth,
                    baseline_region.carbonIntensityGco2PerKWh,
                    asdict(baseline_region.accessVariability)
                    if baseline_region.accessVariability else None,
                )
                compared_signature = (
                    region.serverCount,
                    region.gatewaySiteId,
                    region.accessLatency,
                    region.accessBandwidth,
                    region.carbonIntensityGco2PerKWh,
                    asdict(region.accessVariability)
                    if region.accessVariability else None,
                )
                if baseline_signature != compared_signature:
                    raise ValueError(
                        "Paired Cloud regions must have identical capacity, gateway, "
                        "latency, bandwidth, and carbon intensity"
                    )

        # Cloud nodes are appended before provider ownership is assigned to
        # generated Edge servers. Rewire each WAN endpoint after ownership is
        # known so a provider never reaches its Cloud through its competitor.
        regions = {region.id: region for region in config.placement.cloudRegions}
        for cloud_node in cloud_nodes:
            region = regions.get(cloud_node.regionId or "")
            preferred = [
                node for node in edge_nodes
                if node.providerId == cloud_node.providerId
                and region is not None
                and node.siteId == region.gatewaySiteId
            ]
            fallback = [
                node for node in edge_nodes
                if node.providerId == cloud_node.providerId and node.isPeripheral
            ] or [node for node in edge_nodes if node.providerId == cloud_node.providerId]
            gateways = preferred or fallback
            if not gateways:
                raise ValueError(f"No provider-owned WAN gateway for {cloud_node.id!r}")
            wan_links = [
                link for link in config.infrastructure.links
                if link.type == "WAN" and cloud_node.id in {link.source, link.target}
            ]
            if len(wan_links) != 1:
                raise ValueError(
                    f"Cloud node {cloud_node.id!r} must have exactly one configured WAN path"
                )
            link = wan_links[0]
            if link.source == cloud_node.id:
                link.target = gateways[0].id
            else:
                link.source = gateways[0].id

    # A provider-specific scenario never uses the legacy global topology to
    # control pricing, but one valid outer algorithm is retained for the engine.
    config.infrastructure.topology = "C"
    config.orchestration["algorithms"] = ["CENTRALIZED"]


def _repair_access_connectivity(links: list[TopologyLink], access_nodes: list, man: Any) -> None:
    """Reconnect access components after paired servers replace AP articulation nodes."""
    if len(access_nodes) < 2:
        return
    by_id = {node.id: node for node in access_nodes}
    parent = {node.id: node.id for node in access_nodes}

    def find(node_id: str) -> str:
        while parent[node_id] != node_id:
            parent[node_id] = parent[parent[node_id]]
            node_id = parent[node_id]
        return node_id

    def union(left: str, right: str) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[max(left_root, right_root)] = min(left_root, right_root)

    endpoints: set[frozenset[str]] = set()
    for link in links:
        if link.source in by_id and link.target in by_id:
            union(link.source, link.target)
            endpoints.add(frozenset((link.source, link.target)))

    ordered = sorted(access_nodes, key=lambda node: node.id)
    components = len({find(node.id) for node in ordered})
    candidates = sorted(
        (
            (left.x - right.x) ** 2 + (left.y - right.y) ** 2,
            left.id,
            right.id,
        )
        for left_index, left in enumerate(ordered)
        for right in ordered[left_index + 1:]
        if frozenset((left.id, right.id)) not in endpoints
    )
    for _, left_id, right_id in candidates:
        if find(left_id) == find(right_id):
            continue
        links.append(TopologyLink(
            source=left_id,
            target=right_id,
            bandwidth=man.bandwidth,
            latency=man.latency,
            type="MAN",
            variability=deepcopy(man.variability),
        ))
        endpoints.add(frozenset((left_id, right_id)))
        union(left_id, right_id)
        components -= 1
        if components == 1:
            break
    if components != 1:
        raise ValueError("Unable to construct a connected access network")


def _apply_workload_calibration(config: SimConfig) -> None:
    """Resolve application rates against the concrete Edge capacity.

    CES models ``mips`` per CPU core. The offered load therefore uses the sum
    of ``mips * cores`` across the exact resolved Edge nodes. Application
    device counts mirror ``CesTaskGenerator``: all but the final application
    receive the integer-truncated configured share and the final application
    receives the remaining devices.
    """
    calibration = config.workloadCalibration
    calibration.mode = calibration.mode.upper()
    if calibration.mode not in {"EXPLICIT_RATE", "TARGET_EDGE_UTILIZATION"}:
        raise ValueError(
            "workload calibration mode must be EXPLICIT_RATE or TARGET_EDGE_UTILIZATION"
        )
    if not 0.01 <= calibration.targetEdgeUtilization <= 2.0:
        raise ValueError("targetEdgeUtilization must be in [0.01, 2.0]")

    edge_capacity = 0.0
    for node in config.infrastructure.nodes:
        if node.type != "SERVER":
            continue
        mips = node.mips
        cores = node.cores
        if node.serverClass and node.serverClass in config.infrastructure.serverClasses:
            server_class = config.infrastructure.serverClasses[node.serverClass]
            mips = server_class.mips
            cores = server_class.cores
        elif mips is None or cores is None:
            # Materialize the Java generator's legacy homogeneous defaults in
            # the canonical document instead of leaving capacity implicit.
            node.mips = 5_000.0
            node.cores = 8
            node.ram = node.ram if node.ram is not None else 16_384
            node.storage = node.storage if node.storage is not None else 100_000
            node.idleConsumption = (
                node.idleConsumption if node.idleConsumption is not None else 50.0
            )
            node.maxConsumption = (
                node.maxConsumption if node.maxConsumption is not None else 200.0
            )
            mips = node.mips
            cores = node.cores
        if mips is None or cores is None or mips <= 0 or cores <= 0:
            raise ValueError(f"Edge server {node.id!r} has unresolved compute capacity")
        edge_capacity += float(mips) * int(cores)
    if edge_capacity <= 0:
        raise ValueError("Resolved Edge capacity must be positive")

    if not config.applications:
        raise ValueError("At least one application is required for load calibration")
    remaining_devices = config.infrastructure.deviceCount
    device_counts: dict[str, int] = {}
    for index, application in enumerate(config.applications):
        if index == len(config.applications) - 1:
            count = remaining_devices
        else:
            count = int(application.usagePercentage * config.infrastructure.deviceCount / 100)
            if count > remaining_devices:
                raise ValueError("Application usage percentages over-allocate Edge devices")
        device_counts[application.name] = count
        remaining_devices -= count

    def offered_mi_per_second() -> float:
        return sum(
            device_counts[application.name] * application.rate * application.taskLength
            for application in config.applications
        )

    offered = offered_mi_per_second()
    if offered <= 0:
        raise ValueError("Application mix must produce positive offered compute load")
    rate_scale = 1.0
    if calibration.mode == "TARGET_EDGE_UTILIZATION":
        rate_scale = calibration.targetEdgeUtilization * edge_capacity / offered
        for application in config.applications:
            application.rate *= rate_scale
        offered = offered_mi_per_second()

    peak_multiplier = max(config.loadPattern.multipliers, default=1.0)
    calibration.edgeCapacityMiPerSecond = edge_capacity
    calibration.baseOfferedMiPerSecond = offered
    calibration.baseOfferedUtilization = offered / edge_capacity
    calibration.peakMultiplier = peak_multiplier
    calibration.peakOfferedUtilization = offered * peak_multiplier / edge_capacity
    calibration.rateScaleApplied = rate_scale
    calibration.applicationDeviceCounts = device_counts


def _server_class_sequence(
    data: Mapping[str, Any],
    config: SimConfig,
    server_count: int,
    seed: int,
) -> list[str] | None:
    """Return the seeded class order used by both review and execution."""
    if bool(data.get("heterogeneous", False)):
        raw_specs = data.get("hetero_configs")
        if not isinstance(raw_specs, Mapping) or not raw_specs:
            raw_specs = config.infrastructure.serverClasses

        classes: list[str] = []
        if isinstance(raw_specs, Mapping):
            for class_name, spec in raw_specs.items():
                if isinstance(spec, Mapping):
                    count = int(spec.get("count", 1))
                else:
                    count = int(getattr(spec, "count", 1))
                if count <= 0:
                    raise ValueError(f"Server class {class_name!r} must have a positive count")
                classes.extend([str(class_name)] * count)
        if classes:
            providers = data.get("providers")
            broker = data.get("broker_config", data.get("broker", {}))
            paired = (
                isinstance(providers, list)
                and len(providers) == 2
                and isinstance(broker, Mapping)
                and bool(broker.get("requireSymmetricInfrastructure", True))
            )
            if paired:
                counts = {
                    str(class_name): int(
                        spec.get("count", 1) if isinstance(spec, Mapping)
                        else getattr(spec, "count", 1)
                    )
                    for class_name, spec in raw_specs.items()
                }
                odd = sorted(name for name, count in counts.items() if count % 2 != 0)
                if odd:
                    raise ValueError(
                        "Label-symmetric heterogeneous experiments require an even count "
                        f"for every server class; adjust {', '.join(odd)}"
                    )
                baseline = [
                    name for name, count in counts.items()
                    for _ in range(count // 2)
                ]
                random.Random(seed).shuffle(baseline)
                return baseline + list(baseline)
            random.Random(seed).shuffle(classes)
            return classes

    if data.get("homo_config"):
        return ["baseline"] * server_count
    return None
