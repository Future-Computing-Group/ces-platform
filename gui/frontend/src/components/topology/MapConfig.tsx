import type { SharedConfig } from '../../App';

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

export default function MapConfig({ sharedConfig, setSharedConfig }: Props) {
    const updateConfig = <K extends keyof SharedConfig>(key: K, value: SharedConfig[K]) => {
        setSharedConfig(prev => ({ ...prev, [key]: value }));
    };

    const updateMapDimension = (key: 'mapLength' | 'mapWidth', value: number) => {
        setSharedConfig(previous => {
            const mapLength = key === 'mapLength' ? value : previous.mapLength;
            const mapWidth = key === 'mapWidth' ? value : previous.mapWidth;
            return {
                ...previous,
                [key]: value,
                placement: {
                    ...previous.placement,
                    devices: {
                        ...previous.placement.devices,
                        zones: previous.placement.devices.zones.map(zone => {
                            const radius = Math.min(zone.radius, mapWidth / 2, mapLength / 2);
                            return {
                                ...zone,
                                radius,
                                x: Math.min(mapWidth - radius, Math.max(radius, zone.x)),
                                y: Math.min(mapLength - radius, Math.max(radius, zone.y)),
                            };
                        }),
                    },
                    edgeSites: previous.placement.edgeSites.map(site => ({
                        ...site,
                        x: Math.min(mapWidth, site.x),
                        y: Math.min(mapLength, site.y),
                    })),
                },
            };
        });
    };

    return (
        <div className="space-y-3">
            <div className="section-label">Map</div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                    <label htmlFor="map-length" className="text-[10px] font-medium text-[var(--ink2)] uppercase block mb-1">Length (m)</label>
                    <input
                        id="map-length"
                        type="number"
                        min="100"
                        value={sharedConfig.mapLength}
                        onChange={e => updateMapDimension('mapLength', Math.max(100, parseInt(e.target.value) || 100))}
                        className="field-input w-full font-mono"
                    />
                </div>
                <div>
                    <label htmlFor="map-width" className="text-[10px] font-medium text-[var(--ink2)] uppercase block mb-1">Width (m)</label>
                    <input
                        id="map-width"
                        type="number"
                        min="100"
                        value={sharedConfig.mapWidth}
                        onChange={e => updateMapDimension('mapWidth', Math.max(100, parseInt(e.target.value) || 100))}
                        className="field-input w-full font-mono"
                    />
                </div>
                <div>
                    <label htmlFor="map-coverage-radius" className="text-[10px] font-medium text-[var(--ink2)] uppercase block mb-1">Coverage Radius (m)</label>
                    <input
                        id="map-coverage-radius"
                        type="number"
                        min="1"
                        value={sharedConfig.coverageRadius}
                        onChange={e => updateConfig('coverageRadius', Math.max(1, parseInt(e.target.value) || 1))}
                        className="field-input w-full font-mono"
                    />
                </div>
            </div>
        </div>
    );
}
