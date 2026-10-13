"""Resolve declarative placement into simulator-consumable nodes and links.

CES uses a local Cartesian map for radio/Edge proximity. Remote Cloud regions
are intentionally represented by named WAN access paths instead of geographic
pins: a latitude/longitude would not determine Internet latency or bandwidth.
"""

from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy
import math
from typing import Sequence

from services.config_adapter import (
    CloudRegion,
    EdgeSite,
    PlacementConfig,
    SimConfig,
    LinkVariability,
    TopologyLink,
    TopologyNode,
)
from services import topology_generator


Coordinate = tuple[float, float]
Connection = tuple[Coordinate, Coordinate]


@dataclass(frozen=True)
class LinkOverride:
    source: Coordinate
    target: Coordinate
    bandwidth: float
    latency: float
    variability: LinkVariability | None = None


@dataclass(frozen=True)
class ResolvedTopology:
    coordinates: list[Coordinate]
    servers: list[Coordinate]
    connections: list[Connection]
    sites_by_coordinate: dict[Coordinate, EdgeSite]
    link_overrides: list[LinkOverride]


def resolve_topology(
    *,
    width: int,
    length: int,
    coverage: int,
    server_count: int,
    link_strategy: str,
    placement_strategy: str,
    seed: int | None,
    placement: PlacementConfig | None,
) -> ResolvedTopology:
    """Resolve generated or site-directed Edge placement deterministically."""
    edge_sites = placement.edgeSites if placement else []
    generated_count = 0 if edge_sites else server_count
    coordinates, generated_servers, raw_connections = topology_generator.generate_topology(
        width=width,
        length=length,
        coverage=coverage,
        server_count=generated_count,
        link_strategy=link_strategy,
        placement_strategy=placement_strategy,
        seed=seed,
    )
    normalized_coordinates: list[Coordinate] = [tuple(map(float, point)) for point in coordinates]
    connections: list[Connection] = [
        (tuple(map(float, source)), tuple(map(float, target)))
        for source, target in raw_connections
    ]
    if not edge_sites:
        return ResolvedTopology(
            coordinates=normalized_coordinates,
            servers=[tuple(map(float, point)) for point in generated_servers],
            connections=connections,
            sites_by_coordinate={},
            link_overrides=[],
        )

    occupied = set(normalized_coordinates)
    base_coordinates = list(normalized_coordinates)
    servers: list[Coordinate] = []
    sites_by_coordinate: dict[Coordinate, EdgeSite] = {}
    link_overrides: list[LinkOverride] = []
    spacing = max(2.0, min(float(coverage) / 4.0, 12.0))

    for site in edge_sites:
        for server_index in range(site.serverCount):
            coordinate = _unique_site_coordinate(
                site=site,
                index=server_index,
                spacing=spacing,
                width=width,
                length=length,
                occupied=occupied,
            )
            occupied.add(coordinate)
            normalized_coordinates.append(coordinate)
            servers.append(coordinate)
            sites_by_coordinate[coordinate] = site

            access_point = min(base_coordinates, key=lambda point: _distance(point, coordinate))
            connection = (coordinate, access_point)
            connections.append(connection)
            link_overrides.append(LinkOverride(
                source=coordinate,
                target=access_point,
                bandwidth=site.accessBandwidth,
                latency=site.accessLatency,
                variability=deepcopy(site.accessVariability),
            ))

    return ResolvedTopology(
        coordinates=normalized_coordinates,
        servers=servers,
        connections=connections,
        sites_by_coordinate=sites_by_coordinate,
        link_overrides=link_overrides,
    )


def apply_resolved_deployment(config: SimConfig, resolved: ResolvedTopology) -> None:
    """Attach site metadata, per-site access links, and explicit Cloud nodes."""
    for site in config.placement.edgeSites:
        if site.accessVariability is None:
            site.accessVariability = deepcopy(config.network["man"].variability)
    for region in config.placement.cloudRegions:
        if region.accessVariability is None:
            region.accessVariability = deepcopy(config.network["wan"].variability)
    nodes_by_coordinate = {(node.x, node.y): node for node in config.infrastructure.nodes}
    for coordinate, site in resolved.sites_by_coordinate.items():
        node = nodes_by_coordinate[coordinate]
        node.tier = site.tier
        node.siteId = site.id
        node.siteName = site.name
        node.isPeripheral = site.tier == "LOCAL_EDGE"

    links_by_endpoints = {
        frozenset((link.source, link.target)): link
        for link in config.infrastructure.links
    }
    node_id_by_coordinate = {
        (node.x, node.y): node.id for node in config.infrastructure.nodes
    }
    for override in resolved.link_overrides:
        source_id = node_id_by_coordinate[override.source]
        target_id = node_id_by_coordinate[override.target]
        link = links_by_endpoints[frozenset((source_id, target_id))]
        link.bandwidth = override.bandwidth
        link.latency = override.latency
        link.variability = deepcopy(
            override.variability or config.network["man"].variability
        )

    _append_cloud_regions(config, config.placement.cloudRegions)


def _append_cloud_regions(config: SimConfig, regions: Sequence[CloudRegion]) -> None:
    if not regions:
        return
    cloud = config.infrastructure.cloud
    edge_servers = [node for node in config.infrastructure.nodes if node.type == "SERVER"]
    if not edge_servers:
        raise ValueError("Cloud regions require at least one Edge gateway server")

    for region in regions:
        candidates = [node for node in edge_servers if node.siteId == region.gatewaySiteId]
        gateway = candidates[0] if candidates else next(
            (node for node in edge_servers if node.isPeripheral), edge_servers[0]
        )
        for index in range(region.serverCount):
            node_id = f"cloud-{region.id}-{index + 1}"
            config.infrastructure.nodes.append(TopologyNode(
                id=node_id,
                x=-1.0,
                y=-1.0,
                type="CLOUD",
                level=-1,
                cluster=-1,
                isHead=True,
                isOrchestrator=False,
                isPeripheral=False,
                tier="CLOUD",
                siteId=region.id,
                siteName=region.name,
                regionId=region.id,
                mips=float(cloud.mips),
                cores=cloud.cores,
                ram=cloud.ram,
                storage=cloud.storage,
                idleConsumption=cloud.idleConsumption,
                maxConsumption=cloud.maxConsumption,
                carbonIntensityGco2PerKWh=(
                    region.carbonIntensityGco2PerKWh
                    if region.carbonIntensityGco2PerKWh is not None
                    else config.carbon.defaultCloudIntensityGco2PerKWh
                ),
                priceAction=(
                    region.priceAction
                    if region.priceAction is not None
                    else cloud.priceAction
                ),
                providerId=region.providerId,
            ))
            config.infrastructure.links.append(TopologyLink(
                source=gateway.id,
                target=node_id,
                bandwidth=region.accessBandwidth,
                latency=region.accessLatency,
                type="WAN",
                variability=deepcopy(
                    region.accessVariability or config.network["wan"].variability
                ),
            ))


def _unique_site_coordinate(
    *,
    site: EdgeSite,
    index: int,
    spacing: float,
    width: int,
    length: int,
    occupied: set[Coordinate],
) -> Coordinate:
    """Place co-located servers in a compact deterministic ring without overlap."""
    for attempt in range(index, index + 10_000):
        if attempt == 0:
            dx = 0.0
            dy = 0.0
        else:
            ring = 1 + (attempt - 1) // 8
            position = (attempt - 1) % 8
            angle = position * math.pi / 4.0
            dx = ring * spacing * math.cos(angle)
            dy = ring * spacing * math.sin(angle)
        coordinate = (
            round(min(float(width), max(0.0, site.x + dx)), 6),
            round(min(float(length), max(0.0, site.y + dy)), 6),
        )
        if coordinate not in occupied:
            return coordinate
    raise ValueError(f"Could not place unique servers for Edge site {site.id!r}")


def _distance(left: Coordinate, right: Coordinate) -> float:
    return math.hypot(left[0] - right[0], left[1] - right[1])
