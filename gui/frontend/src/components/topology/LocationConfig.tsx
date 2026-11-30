import { Cloud, RadioTower, Smartphone } from 'lucide-react';

import type { CloudRegion, DeviceZone, EdgeSite, SharedConfig } from '../../App';
import LinkVariabilityEditor from '../network/LinkVariabilityEditor';

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

const numeric = (value: string, fallback: number, minimum = 0) => {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? Math.max(minimum, parsed) : fallback;
};

const nextId = (prefix: string, existing: string[]) => {
    let index = existing.length + 1;
    while (existing.includes(`${prefix}-${index}`)) index += 1;
    return `${prefix}-${index}`;
};

export default function LocationConfig({ sharedConfig, setSharedConfig }: Props) {
    const serverCount = sharedConfig.serverCount === 'Custom'
        ? sharedConfig.customServerCount : sharedConfig.serverCount;
    const edgeTotal = sharedConfig.placement.edgeSites.reduce((sum, site) => sum + site.serverCount, 0);
    const cloudTotal = sharedConfig.placement.cloudRegions.reduce((sum, region) => sum + region.serverCount, 0);
    const customEdgePlacement = sharedConfig.placement.edgeSites.length > 0;

    const updatePlacement = (update: Partial<SharedConfig['placement']>) => {
        setSharedConfig(previous => ({
            ...previous,
            placement: { ...previous.placement, ...update },
        }));
    };

    const setDeviceMode = (mode: SharedConfig['placement']['devices']['mode']) => {
        setSharedConfig(previous => ({
            ...previous,
            placement: {
                ...previous.placement,
                devices: { ...previous.placement.devices, mode },
            },
        }));
    };

    const updateZone = (id: string, update: Partial<DeviceZone>) => {
        updatePlacement({
            devices: {
                ...sharedConfig.placement.devices,
                zones: sharedConfig.placement.devices.zones.map(zone => zone.id === id ? { ...zone, ...update } : zone),
            },
        });
    };

    const addZone = () => {
        const zones = sharedConfig.placement.devices.zones;
        const id = nextId('zone', zones.map(zone => zone.id));
        updatePlacement({
            devices: {
                ...sharedConfig.placement.devices,
                zones: [...zones, {
                    id,
                    name: `Device zone ${zones.length + 1}`,
                    x: sharedConfig.mapWidth / 2,
                    y: sharedConfig.mapLength / 2,
                    radius: Math.max(1, Math.min(sharedConfig.mapWidth, sharedConfig.mapLength) / 4),
                    weight: 1,
                }],
            },
        });
    };

    const removeZone = (id: string) => {
        if (sharedConfig.placement.devices.zones.length <= 1) return;
        updatePlacement({
            devices: {
                ...sharedConfig.placement.devices,
                zones: sharedConfig.placement.devices.zones.filter(zone => zone.id !== id),
            },
        });
    };

    const enableSitePlacement = () => updatePlacement({
        edgeSites: [{
            id: 'local-edge-1', name: 'Local Edge 1', tier: 'LOCAL_EDGE',
            x: sharedConfig.mapWidth / 2, y: sharedConfig.mapLength / 2,
            serverCount, accessLatency: sharedConfig.networkConfig.man?.latency ?? 0.005,
            accessBandwidth: sharedConfig.networkConfig.man?.bandwidth ?? 1000,
        }],
    });

    const updateSite = (id: string, update: Partial<EdgeSite>) => updatePlacement({
        edgeSites: sharedConfig.placement.edgeSites.map(site => site.id === id ? { ...site, ...update } : site),
    });

    const addSite = () => {
        const sites = sharedConfig.placement.edgeSites.map(site => ({ ...site }));
        if (sites.length >= serverCount) return;
        const donor = [...sites].sort((left, right) => right.serverCount - left.serverCount)[0];
        if (donor && donor.serverCount > 1) donor.serverCount -= 1;
        const id = nextId('edge-site', sites.map(site => site.id));
        updatePlacement({
            edgeSites: [...sites, {
                id, name: `Edge site ${sites.length + 1}`, tier: 'REGIONAL_EDGE',
                x: sharedConfig.mapWidth * 0.75, y: sharedConfig.mapLength * 0.75,
                serverCount: 1, accessLatency: sharedConfig.networkConfig.man?.latency ?? 0.005,
                accessBandwidth: sharedConfig.networkConfig.man?.bandwidth ?? 1000,
            }],
        });
    };

    const removeSite = (id: string) => {
        const removed = sharedConfig.placement.edgeSites.find(site => site.id === id);
        const remaining = sharedConfig.placement.edgeSites.filter(site => site.id !== id).map(site => ({ ...site }));
        if (remaining.length && removed) remaining[0].serverCount += removed.serverCount;
        updatePlacement({
            edgeSites: remaining,
            cloudRegions: sharedConfig.placement.cloudRegions.map(region =>
                region.gatewaySiteId === id ? { ...region, gatewaySiteId: undefined } : region),
        });
    };

    const updateRegion = (id: string, update: Partial<CloudRegion>) => {
        const pairedKeys: Array<keyof CloudRegion> = [
            'serverCount', 'accessLatency', 'accessBandwidth', 'gatewaySiteId',
            'carbonIntensityGco2PerKWh', 'priceAction', 'accessVariability',
        ];
        const pairedUpdate = sharedConfig.providerMode
            && Object.keys(update).some(key => pairedKeys.includes(key as keyof CloudRegion));
        setSharedConfig(previous => {
            const cloudRegions = previous.placement.cloudRegions.map(region => (
                region.id === id || pairedUpdate ? { ...region, ...update } : region
            ));
            const count = cloudRegions.reduce((sum, region) => sum + region.serverCount, 0);
            return {
                ...previous,
                cloudConfig: pairedUpdate ? { ...previous.cloudConfig, count } : previous.cloudConfig,
                placement: { ...previous.placement, cloudRegions },
            };
        });
    };

    const addRegion = () => {
        const regions = sharedConfig.placement.cloudRegions.map(region => ({ ...region }));
        if (sharedConfig.providerMode && regions.length === 0) {
            const count = Math.max(2, Math.ceil(sharedConfig.cloudConfig.count / 2) * 2);
            setSharedConfig(previous => ({
                ...previous,
                cloudConfig: { ...previous.cloudConfig, count },
                placement: {
                    ...previous.placement,
                    cloudRegions: previous.providers.map(provider => ({
                        id: `cloud-${provider.id}`,
                        name: `${provider.name} Cloud`,
                        providerId: provider.id,
                        serverCount: count / 2,
                        accessLatency: previous.networkConfig.wan?.latency ?? 0.06,
                        accessBandwidth: previous.networkConfig.wan?.bandwidth ?? 20,
                        gatewaySiteId: previous.placement.edgeSites[0]?.id,
                        carbonIntensityGco2PerKWh: previous.carbonConfig.defaultCloudIntensityGco2PerKWh,
                        priceAction: previous.cloudConfig.priceAction,
                    })),
                },
            }));
            return;
        }
        if (regions.length >= sharedConfig.cloudConfig.count) return;
        const donor = [...regions].sort((left, right) => right.serverCount - left.serverCount)[0];
        if (donor && donor.serverCount > 1) donor.serverCount -= 1;
        const id = nextId('cloud-region', regions.map(region => region.id));
        updatePlacement({
            cloudRegions: [...regions, {
                id, name: `Cloud region ${regions.length + 1}`,
                serverCount: regions.length ? 1 : sharedConfig.cloudConfig.count,
                accessLatency: sharedConfig.networkConfig.wan?.latency ?? 0.06,
                accessBandwidth: sharedConfig.networkConfig.wan?.bandwidth ?? 20,
                gatewaySiteId: sharedConfig.placement.edgeSites[0]?.id,
                carbonIntensityGco2PerKWh: sharedConfig.carbonConfig.defaultCloudIntensityGco2PerKWh,
                priceAction: sharedConfig.cloudConfig.priceAction,
                providerId: sharedConfig.providerMode
                    ? sharedConfig.providers[regions.length % 2].id : undefined,
            }],
        });
    };

    const removeRegion = (id: string) => {
        if (sharedConfig.providerMode) {
            setSharedConfig(previous => ({
                ...previous,
                orchestration: 'EDGE_ONLY',
                cloudConfig: { ...previous.cloudConfig, count: 0 },
                placement: { ...previous.placement, cloudRegions: [] },
            }));
            return;
        }
        const removed = sharedConfig.placement.cloudRegions.find(region => region.id === id);
        const remaining = sharedConfig.placement.cloudRegions.filter(region => region.id !== id).map(region => ({ ...region }));
        if (remaining.length && removed) remaining[0].serverCount += removed.serverCount;
        updatePlacement({ cloudRegions: remaining });
    };

    return (
        <div className="space-y-6">
            <div>
                <div className="section-label mb-1">Coordinate system</div>
                <p className="scenario-subcopy">
                    Local positions use Cartesian metres. Remote Cloud regions use measured access latency and bandwidth because map distance is not a defensible proxy for Internet delay.
                </p>
            </div>

            <section className="field-panel p-4 space-y-4" aria-labelledby="device-placement-heading">
                <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4">
                    <div>
                        <h3 id="device-placement-heading" className="text-sm font-semibold text-[var(--ink)] flex items-center gap-2">
                            <Smartphone className="section-heading-icon" /> Device locations
                        </h3>
                        <p className="text-[11px] text-[var(--ink3)] mt-1">Choose uniform spawning or a reproducible weighted population model.</p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                        {(['uniform', 'weighted_zones'] as const).map(mode => (
                            <button key={mode} type="button" onClick={() => setDeviceMode(mode)}
                                aria-pressed={sharedConfig.placement.devices.mode === mode}
                                className={`choice-button whitespace-nowrap ${sharedConfig.placement.devices.mode === mode ? 'choice-button-active' : ''}`}>
                                {mode === 'uniform' ? 'Uniform' : 'Weighted zones'}
                            </button>
                        ))}
                    </div>
                </div>
                {sharedConfig.placement.devices.mode === 'weighted_zones' && (
                    <div className="space-y-3">
                        {sharedConfig.placement.devices.zones.map(zone => (
                            <div key={zone.id} className="border border-[var(--line)] rounded-md p-3">
                                <div className="grid grid-cols-2 md:grid-cols-6 gap-2">
                                    <label className="text-[10px] text-[var(--ink3)] md:col-span-2">Name
                                        <input className="field-input mt-1" value={zone.name} onChange={event => updateZone(zone.id, { name: event.target.value })} />
                                    </label>
                                    {([
                                        ['x', 'X (m)', 0], ['y', 'Y (m)', 0], ['radius', 'Radius (m)', 1], ['weight', 'Weight', 0.001],
                                    ] as const).map(([key, label, minimum]) => (
                                        <label key={key} className="text-[10px] text-[var(--ink3)]">{label}
                                            <input type="number" className="field-input mt-1 font-mono" min={minimum} step={key === 'weight' ? 0.1 : 1}
                                                value={zone[key]} onChange={event => updateZone(zone.id, { [key]: numeric(event.target.value, zone[key], minimum) })} />
                                        </label>
                                    ))}
                                </div>
                                <button type="button" onClick={() => removeZone(zone.id)} disabled={sharedConfig.placement.devices.zones.length <= 1}
                                    className="text-[10px] text-[var(--red)] mt-2 disabled:opacity-40">Remove zone</button>
                            </div>
                        ))}
                        <button type="button" className="btn-level-2 px-3 py-1.5 text-xs rounded-md" onClick={addZone}>Add device zone</button>
                    </div>
                )}
            </section>

            <section className="field-panel p-4 space-y-4" aria-labelledby="edge-placement-heading">
                <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4">
                    <div>
                        <h3 id="edge-placement-heading" className="text-sm font-semibold text-[var(--ink)] flex items-center gap-2">
                            <RadioTower className="section-heading-icon" /> Edge sites
                        </h3>
                        <p className="text-[11px] text-[var(--ink3)] mt-1">Local sites can connect directly to devices; regional sites are reached through the MAN graph.</p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                        <button type="button" onClick={() => updatePlacement({ edgeSites: [] })} aria-pressed={!customEdgePlacement}
                            className={`choice-button whitespace-nowrap ${!customEdgePlacement ? 'choice-button-active' : ''}`}>Generated</button>
                        <button type="button" onClick={enableSitePlacement} aria-pressed={customEdgePlacement}
                            className={`choice-button whitespace-nowrap ${customEdgePlacement ? 'choice-button-active' : ''}`}>Named sites</button>
                    </div>
                </div>
                {customEdgePlacement && (
                    <div className="space-y-3">
                        <div className={`text-[11px] font-mono ${edgeTotal === serverCount ? 'text-[var(--accent-strong)]' : 'text-[var(--red)]'}`} role="status">
                            Assigned servers: {edgeTotal} / {serverCount}
                        </div>
                        {sharedConfig.placement.edgeSites.map(site => (
                            <div key={site.id} className="border border-[var(--line)] rounded-md p-3">
                                <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-2">
                                    <label className="text-[10px] text-[var(--ink3)] md:col-span-2">Site name
                                        <input className="field-input mt-1" value={site.name} onChange={event => updateSite(site.id, { name: event.target.value })} />
                                    </label>
                                    <label className="text-[10px] text-[var(--ink3)]">Tier
                                        <select className="field-input mt-1" value={site.tier} onChange={event => updateSite(site.id, { tier: event.target.value as EdgeSite['tier'] })}>
                                            <option value="LOCAL_EDGE">Local Edge</option><option value="REGIONAL_EDGE">Regional Edge</option>
                                        </select>
                                    </label>
                                    {([
                                        ['serverCount', 'Servers', 1, 1], ['x', 'X (m)', 1, 0], ['y', 'Y (m)', 1, 0],
                                        ['accessLatency', 'Access latency (s)', 0.001, 0.000001], ['accessBandwidth', 'Access Mbps', 1, 0.001],
                                    ] as const).map(([key, label, step, minimum]) => (
                                        <label key={key} className="text-[10px] text-[var(--ink3)]">{label}
                                            <input type="number" className="field-input mt-1 font-mono" min={minimum} step={step} value={site[key]}
                                                onChange={event => updateSite(site.id, { [key]: numeric(event.target.value, site[key], minimum) })} />
                                        </label>
                                    ))}
                                </div>
                                <LinkVariabilityEditor
                                    value={site.accessVariability}
                                    inheritedValue={sharedConfig.networkConfig.man?.variability}
                                    correlationGroup={`edge-site-${site.id}`}
                                    onChange={accessVariability => updateSite(site.id, { accessVariability })}
                                />
                                <button type="button" onClick={() => removeSite(site.id)} className="text-[10px] text-[var(--red)] mt-2">Remove site</button>
                            </div>
                        ))}
                        <button type="button" className="btn-level-2 px-3 py-1.5 text-xs rounded-md" onClick={addSite}
                            disabled={sharedConfig.placement.edgeSites.length >= serverCount}>Add Edge site</button>
                    </div>
                )}
            </section>

            {sharedConfig.orchestration === 'EDGE_AND_CLOUD' && (
                <section className="field-panel p-4 space-y-4" aria-labelledby="cloud-placement-heading">
                    <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4">
                        <div>
                            <h3 id="cloud-placement-heading" className="text-sm font-semibold text-[var(--ink)] flex items-center gap-2">
                                <Cloud className="section-heading-icon" /> Cloud regions
                            </h3>
                            <p className="text-[11px] text-[var(--ink3)] mt-1">Each region resolves to Cloud nodes and a region-specific WAN path.</p>
                        </div>
                        <div className={`text-[11px] font-mono ${cloudTotal === sharedConfig.cloudConfig.count || !sharedConfig.placement.cloudRegions.length ? 'text-[var(--accent-strong)]' : 'text-[var(--red)]'}`}>
                            {cloudTotal} / {sharedConfig.cloudConfig.count} instances assigned
                        </div>
                    </div>
                    {sharedConfig.placement.cloudRegions.map(region => (
                        <div key={region.id} className="border border-[var(--line)] rounded-md p-3">
                            <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-2">
                                <label className="text-[10px] text-[var(--ink3)] md:col-span-2">Region name
                                    <input className="field-input mt-1" value={region.name} onChange={event => updateRegion(region.id, { name: event.target.value })} />
                                </label>
                                {([
                                    ['serverCount', 'Instances', 1, 1], ['accessLatency', 'WAN latency (s)', 0.001, 0.000001], ['accessBandwidth', 'WAN Mbps', 1, 0.001],
                                    ['carbonIntensityGco2PerKWh', 'Carbon (gCO₂e/kWh)', 1, 0], ['priceAction', 'Price action', 0.01, 0],
                                ] as const).map(([key, label, step, minimum]) => (
                                    <label key={key} className="text-[10px] text-[var(--ink3)]">{label}
                                        <input type="number" className="field-input mt-1 font-mono" min={minimum} step={step}
                                            max={key === 'priceAction' ? 1 : undefined}
                                            value={region[key] ?? (key === 'carbonIntensityGco2PerKWh'
                                                ? sharedConfig.carbonConfig.defaultCloudIntensityGco2PerKWh
                                                : sharedConfig.cloudConfig.priceAction)}
                                            onChange={event => updateRegion(region.id, {
                                                [key]: numeric(
                                                    event.target.value,
                                                    region[key] ?? (key === 'carbonIntensityGco2PerKWh'
                                                        ? sharedConfig.carbonConfig.defaultCloudIntensityGco2PerKWh
                                                        : sharedConfig.cloudConfig.priceAction),
                                                    minimum,
                                                ),
                                            })} />
                                    </label>
                                ))}
                                <label className="text-[10px] text-[var(--ink3)] md:col-span-2">Edge gateway
                                    <select className="field-input mt-1" value={region.gatewaySiteId ?? ''}
                                        onChange={event => updateRegion(region.id, { gatewaySiteId: event.target.value || undefined })}>
                                        <option value="">First local Edge server</option>
                                        {sharedConfig.placement.edgeSites.map(site => <option key={site.id} value={site.id}>{site.name}</option>)}
                                    </select>
                                </label>
                                {sharedConfig.providerMode && (
                                    <label className="text-[10px] text-[var(--ink3)]">Provider
                                        <select className="field-input mt-1" value={region.providerId ?? ''}
                                            disabled aria-readonly="true">
                                            {sharedConfig.providers.map(provider => (
                                                <option key={provider.id} value={provider.id}>{provider.name}</option>
                                            ))}
                                        </select>
                                    </label>
                                )}
                            </div>
                            <LinkVariabilityEditor
                                value={region.accessVariability}
                                inheritedValue={sharedConfig.networkConfig.wan?.variability}
                                correlationGroup={`cloud-region-${region.id}`}
                                onChange={accessVariability => updateRegion(region.id, { accessVariability })}
                            />
                            <button type="button" onClick={() => removeRegion(region.id)} className="text-[10px] text-[var(--red)] mt-2">
                                {sharedConfig.providerMode ? 'Disable paired Cloud tier' : 'Remove region'}
                            </button>
                        </div>
                    ))}
                    <button type="button" className="btn-level-2 px-3 py-1.5 text-xs rounded-md" onClick={addRegion}
                        disabled={sharedConfig.providerMode
                            ? sharedConfig.placement.cloudRegions.length > 0
                            : sharedConfig.placement.cloudRegions.length >= sharedConfig.cloudConfig.count}>
                        {sharedConfig.placement.cloudRegions.length ? 'Add Cloud region' : 'Configure Cloud regions'}
                    </button>
                    {!sharedConfig.placement.cloudRegions.length && (
                        <p className="text-[10px] text-[var(--ink3)]">
                            {sharedConfig.providerMode
                                ? 'Enable the Cloud tier to create one physically paired region for each provider.'
                                : 'No named region: CES uses the global WAN defaults for the generic Cloud tier.'}
                        </p>
                    )}
                </section>
            )}
        </div>
    );
}
