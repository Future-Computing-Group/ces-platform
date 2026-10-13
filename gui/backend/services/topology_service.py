from __future__ import annotations

from typing import Any, Dict

from services.config_adapter import ConfigAdapter
from services.deployment import resolve_topology


def get_topology_preview_data(
    topology: str,
    server_count: int,
    heterogeneous: bool,
    map_length: int = 1100,
    map_width: int = 1100,
    coverage_radius: int = 45,
    link_strategy: str = "tree",
    placement_strategy: str = "degree",
    seed: int | None = None,
    placement: dict | None = None,
) -> Dict[str, Any]:
    """Return a preview derived from the same placement resolver used for runs."""
    config = ConfigAdapter.from_dict({
        "topology": topology,
        "server_count": server_count,
        "heterogeneous": heterogeneous,
        "map_length": map_length,
        "map_width": map_width,
        "coverage_radius": coverage_radius,
        "placement": placement or {},
    })
    resolved = resolve_topology(
        width=map_width,
        length=map_length,
        coverage=coverage_radius,
        server_count=server_count,
        link_strategy=link_strategy,
        placement_strategy=placement_strategy,
        seed=seed,
        placement=config.placement,
    )

    server_coordinates = set(resolved.servers)
    coordinate_to_id: dict[tuple[float, float], str] = {}
    nodes: list[dict[str, Any]] = []
    server_index = 0
    ap_index = 0
    for coordinate in resolved.coordinates:
        if coordinate in server_coordinates:
            site = resolved.sites_by_coordinate.get(coordinate)
            node_id = f"server_{server_index}"
            server_index += 1
            node = {
                "id": node_id,
                "type": "server",
                "x": coordinate[0],
                "y": coordinate[1],
                "cluster": server_index - 1,
                "isHead": True,
                "tier": site.tier if site else "LOCAL_EDGE",
                "siteId": site.id if site else None,
                "siteName": site.name if site else None,
            }
        else:
            node_id = f"ap_{ap_index}"
            ap_index += 1
            node = {
                "id": node_id,
                "type": "ap",
                "x": coordinate[0],
                "y": coordinate[1],
                "cluster": -1,
                "isHead": False,
                "tier": "ACCESS",
                "siteId": None,
                "siteName": None,
            }
        coordinate_to_id[coordinate] = node_id
        nodes.append(node)

    links = [
        {
            "source": coordinate_to_id[source],
            "target": coordinate_to_id[target],
        }
        for source, target in resolved.connections
    ]
    return {
        "nodes": nodes,
        "links": links,
        "deviceZones": [zone.__dict__ for zone in config.placement.devices.zones]
        if config.placement.devices.mode == "weighted_zones" else [],
        "remoteRegions": [region.__dict__ for region in config.placement.cloudRegions],
    }


def preview_from_java_config(java_config: dict[str, Any]) -> Dict[str, Any]:
    """Render the exact immutable configuration used by the Java run."""
    infrastructure = java_config["infrastructure"]
    nodes = []
    for node in infrastructure.get("nodes", []):
        node_type = str(node.get("type", "AP")).lower()
        nodes.append({
            "id": node["id"],
            "type": "server" if node_type == "server" else node_type,
            "x": node.get("x", -1),
            "y": node.get("y", -1),
            "cluster": node.get("cluster", -1),
            "isHead": node.get("isHead", False),
            "tier": node.get("tier", "ACCESS"),
            "siteId": node.get("siteId"),
            "siteName": node.get("siteName"),
            "providerId": node.get("providerId"),
        })
    return {
        "nodes": nodes,
        "links": [
            {"source": link["source"], "target": link["target"], "type": link.get("type")}
            for link in infrastructure.get("links", [])
        ],
        "deviceZones": java_config.get("placement", {}).get("devices", {}).get("zones", []),
        "remoteRegions": java_config.get("placement", {}).get("cloudRegions", []),
        "providers": java_config.get("providers", []),
        "broker": java_config.get("broker"),
    }
