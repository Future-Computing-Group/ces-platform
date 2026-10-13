import type { CloudRegion, DeviceZone, EdgeSite, SharedConfig } from '../../App';

export type ContinuumComponentType = 'device-zone' | 'local-edge' | 'regional-edge' | 'cloud-region';

const clamp = (value: number, minimum: number, maximum: number) =>
    Math.min(maximum, Math.max(minimum, value));

const nextId = (prefix: string, existing: readonly string[]) => {
    let index = 1;
    while (existing.includes(`${prefix}-${index}`)) index += 1;
    return `${prefix}-${index}`;
};

const edgeServerCount = (config: SharedConfig) => config.serverCount === 'Custom'
    ? config.customServerCount : config.serverCount;

const mapPoint = (config: SharedConfig, x: number, y: number) => ({
    x: clamp(x, 0, config.mapWidth),
    y: clamp(y, 0, config.mapLength),
});

/**
 * Add a component without violating the canonical placement-count invariants.
 * Explicit Edge sites partition the fixed Edge server pool. Named Cloud regions
 * partition the configured Cloud instance pool; the first named region adopts
 * the existing generic pool, while later additions grow it by one instance.
 */
export function addContinuumComponent(
    config: SharedConfig,
    type: ContinuumComponentType,
    x = config.mapWidth / 2,
    y = config.mapLength / 2,
): SharedConfig {
    const point = mapPoint(config, x, y);

    if (type === 'device-zone') {
        const zones = config.placement.devices.zones;
        if (config.placement.devices.mode === 'uniform' && zones.length > 0) {
            const [first, ...rest] = zones;
            return {
                ...config,
                placement: {
                    ...config.placement,
                    devices: {
                        mode: 'weighted_zones',
                        zones: [{ ...first, ...point }, ...rest],
                    },
                },
            };
        }
        const id = nextId('device-zone', zones.map(zone => zone.id));
        const zone: DeviceZone = {
            id,
            name: `Device population ${zones.length + 1}`,
            ...point,
            radius: Math.max(10, Math.min(config.mapWidth, config.mapLength) / 8),
            weight: 1,
        };
        return {
            ...config,
            placement: {
                ...config.placement,
                devices: { mode: 'weighted_zones', zones: [...zones, zone] },
            },
        };
    }

    if (type === 'cloud-region') {
        if (config.orchestration !== 'EDGE_AND_CLOUD') return config;
        const regions = config.placement.cloudRegions;
        const firstNamedRegion = regions.length === 0;
        if (config.providerMode && firstNamedRegion) {
            const count = Math.max(2, Math.ceil(config.cloudConfig.count / 2) * 2);
            return {
                ...config,
                cloudConfig: { ...config.cloudConfig, count },
                placement: {
                    ...config.placement,
                    cloudRegions: config.providers.map(provider => ({
                        id: `cloud-${provider.id}`,
                        name: `${provider.name} Cloud`,
                        providerId: provider.id,
                        serverCount: count / 2,
                        accessLatency: config.networkConfig.wan?.latency ?? 0.06,
                        accessBandwidth: config.networkConfig.wan?.bandwidth ?? 20,
                        gatewaySiteId: config.placement.edgeSites[0]?.id,
                        carbonIntensityGco2PerKWh: config.carbonConfig.defaultCloudIntensityGco2PerKWh,
                        priceAction: config.cloudConfig.priceAction,
                    })),
                },
            };
        }
        const region: CloudRegion = {
            id: nextId('cloud-region', regions.map(item => item.id)),
            name: `Cloud region ${regions.length + 1}`,
            serverCount: firstNamedRegion ? Math.max(1, config.cloudConfig.count) : 1,
            accessLatency: config.networkConfig.wan?.latency ?? 0.06,
            accessBandwidth: config.networkConfig.wan?.bandwidth ?? 20,
            gatewaySiteId: config.placement.edgeSites[0]?.id,
            carbonIntensityGco2PerKWh: config.carbonConfig?.defaultCloudIntensityGco2PerKWh ?? 300,
            priceAction: config.cloudConfig.priceAction,
            providerId: config.providerMode
                ? config.providers[regions.length % 2].id : undefined,
        };
        return {
            ...config,
            cloudConfig: {
                ...config.cloudConfig,
                count: firstNamedRegion ? Math.max(1, config.cloudConfig.count) : config.cloudConfig.count + 1,
            },
            placement: { ...config.placement, cloudRegions: [...regions, region] },
        };
    }

    const sites = config.placement.edgeSites.map(site => ({ ...site }));
    const totalServers = edgeServerCount(config);
    const tier: EdgeSite['tier'] = type === 'local-edge' ? 'LOCAL_EDGE' : 'REGIONAL_EDGE';
    if (sites.length === 0) {
        const site: EdgeSite = {
            id: nextId(type, []),
            name: type === 'local-edge' ? 'Local Edge 1' : 'Regional Edge 1',
            tier,
            ...point,
            serverCount: totalServers,
            accessLatency: config.networkConfig.man?.latency ?? 0.005,
            accessBandwidth: config.networkConfig.man?.bandwidth ?? 1000,
        };
        return { ...config, placement: { ...config.placement, edgeSites: [site] } };
    }

    if (sites.length >= totalServers) return config;
    const donor = sites.reduce((largest, site) => site.serverCount > largest.serverCount ? site : largest);
    if (donor.serverCount <= 1) return config;
    donor.serverCount -= 1;
    const sameTierCount = sites.filter(site => site.tier === tier).length;
    const site: EdgeSite = {
        id: nextId(type, sites.map(item => item.id)),
        name: `${tier === 'LOCAL_EDGE' ? 'Local Edge' : 'Regional Edge'} ${sameTierCount + 1}`,
        tier,
        ...point,
        serverCount: 1,
        accessLatency: config.networkConfig.man?.latency ?? 0.005,
        accessBandwidth: config.networkConfig.man?.bandwidth ?? 1000,
    };
    return { ...config, placement: { ...config.placement, edgeSites: [...sites, site] } };
}

export function moveContinuumComponent(
    config: SharedConfig,
    type: Exclude<ContinuumComponentType, 'cloud-region'>,
    id: string,
    x: number,
    y: number,
): SharedConfig {
    const point = mapPoint(config, x, y);
    if (type === 'device-zone') {
        return {
            ...config,
            placement: {
                ...config.placement,
                devices: {
                    ...config.placement.devices,
                    zones: config.placement.devices.zones.map(zone => zone.id === id ? { ...zone, ...point } : zone),
                },
            },
        };
    }
    return {
        ...config,
        placement: {
            ...config.placement,
            edgeSites: config.placement.edgeSites.map(site => site.id === id ? { ...site, ...point } : site),
        },
    };
}

export function removeContinuumComponent(
    config: SharedConfig,
    type: ContinuumComponentType,
    id: string,
): SharedConfig {
    if (type === 'device-zone') {
        const zones = config.placement.devices.zones.filter(zone => zone.id !== id);
        return {
            ...config,
            placement: {
                ...config.placement,
                devices: { mode: zones.length ? 'weighted_zones' : 'uniform', zones },
            },
        };
    }

    if (type === 'cloud-region') {
        const removed = config.placement.cloudRegions.find(region => region.id === id);
        const remaining = config.placement.cloudRegions.filter(region => region.id !== id).map(region => ({ ...region }));
        if (!removed) return config;
        if (config.providerMode) {
            return {
                ...config,
                orchestration: 'EDGE_ONLY',
                cloudConfig: { ...config.cloudConfig, count: 0 },
                placement: { ...config.placement, cloudRegions: [] },
            };
        }
        if (remaining.length === 0) {
            // Returning to the unnamed global Cloud retains its configured capacity.
            return { ...config, placement: { ...config.placement, cloudRegions: [] } };
        }
        remaining[0].serverCount += removed.serverCount;
        return { ...config, placement: { ...config.placement, cloudRegions: remaining } };
    }

    const removed = config.placement.edgeSites.find(site => site.id === id);
    const remaining = config.placement.edgeSites.filter(site => site.id !== id).map(site => ({ ...site }));
    if (!removed) return config;
    if (remaining.length) remaining[0].serverCount += removed.serverCount;
    const cloudRegions = config.placement.cloudRegions.map(region =>
        region.gatewaySiteId === id ? { ...region, gatewaySiteId: remaining[0]?.id } : region);
    return {
        ...config,
        placement: { ...config.placement, edgeSites: remaining, cloudRegions },
    };
}
