import { useState } from 'react';
import { Network, Smartphone } from 'lucide-react';
import type { SharedConfig, DeviceClass } from '../App';
import LinkVariabilityEditor from './network/LinkVariabilityEditor';

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
    /** Render inside a scenario step: no page heading or width cap. */
    embedded?: boolean;
    /** Which cards to show. Defaults to both. */
    sections?: Array<'network' | 'devices'>;
}

const NETWORK_LABELS: Record<string, { label: string; desc: string }> = {
    wan: { label: 'WAN', desc: 'Wide area network (cloud uplink)' },
    man: { label: 'MAN', desc: 'Metro link between edge data centers' },
    wifi: { label: 'WiFi', desc: 'Local wireless (802.11ac/ax)' },
    cellular: { label: 'Cellular', desc: 'Mobile network (4G/5G)' },
    ethernet: { label: 'Ethernet', desc: 'Wired local network for fixed nodes' },
};

const DEVICE_LABELS: Record<string, string> = {
    smartphone_high: 'Smartphone (High)',
    smartphone_low: 'Smartphone (Low)',
    tablet: 'Tablet',
    laptop: 'Laptop',
};

const DEVICE_FIELDS: { key: keyof DeviceClass; label: string; unit: string; step: number; min?: number; max?: number }[] = [
    { key: 'percentage', label: 'Mix %', unit: '%', step: 5, min: 0, max: 100 },
    { key: 'cores', label: 'CPU Cores', unit: '', step: 1, min: 1 },
    { key: 'mips', label: 'MIPS', unit: '', step: 500, min: 100 },
    { key: 'ram', label: 'RAM', unit: 'MB', step: 1000, min: 256 },
    { key: 'storage', label: 'Storage', unit: 'MB', step: 16000, min: 1000 },
    { key: 'batteryCapacity', label: 'Battery', unit: 'Wh', step: 1, min: 0 },
    { key: 'idleConsumption', label: 'Idle Power', unit: 'W', step: 0.1, min: 0 },
    { key: 'maxConsumption', label: 'Max Power', unit: 'W', step: 0.5, min: 0 },
    { key: 'speed', label: 'Speed', unit: 'm/s', step: 0.1, min: 0 },
];

const NetworkDeviceConfig = ({ sharedConfig, setSharedConfig, embedded = false, sections = ['network', 'devices'] }: Props) => {
    const [expandedDevice, setExpandedDevice] = useState<string | null>(null);

    const totalPercent = Object.values(sharedConfig.deviceClasses).reduce((s, d) => s + d.percentage, 0);

    const updateNetwork = (type: string, field: 'bandwidth' | 'latency', value: number) => {
        setSharedConfig(prev => ({
            ...prev,
            networkConfig: {
                ...prev.networkConfig,
                [type]: { ...prev.networkConfig[type], [field]: value },
            },
        }));
    };

    const updateDevice = (cls: string, field: keyof DeviceClass, value: number | boolean) => {
        setSharedConfig(prev => ({
            ...prev,
            deviceClasses: {
                ...prev.deviceClasses,
                [cls]: { ...prev.deviceClasses[cls], [field]: value },
            },
        }));
    };

    const addDeviceClass = () => {
        const id = `custom_${Date.now()}`;
        setSharedConfig(prev => ({
            ...prev,
            deviceClasses: {
                ...prev.deviceClasses,
                [id]: {
                    percentage: 0, cores: 4, mips: 4000, ram: 4000, storage: 64000,
                    battery: true, batteryCapacity: 15, idleConsumption: 0.8, maxConsumption: 5.0,
                    mobility: true, speed: 1.0,
                },
            },
        }));
        setExpandedDevice(id);
    };

    const removeDeviceClass = (cls: string) => {
        setSharedConfig(prev => {
            const next = { ...prev.deviceClasses };
            delete next[cls];
            return { ...prev, deviceClasses: next };
        });
        if (expandedDevice === cls) setExpandedDevice(null);
    };

    return (
        <div className={embedded ? 'space-y-5' : 'space-y-6 max-w-5xl mx-auto'}>
            {!embedded && <div>
                <h1 className="text-2xl font-semibold text-[var(--ink)]">Network & Devices</h1>
                <p className="text-sm text-[var(--ink2)] mt-1">
                    Configure network link properties and edge device population characteristics.
                </p>
            </div>}

            {/* Network Configuration */}
            {sections.includes('network') && <div className="premium-card">
                <div className="text-[var(--ink)] text-sm font-semibold mb-4 flex items-center gap-2">
                    <Network className="section-heading-icon" />
                    Network Links
                </div>
                <p className="text-xs text-[var(--ink2)] mb-4">
                    Bandwidth and latency for each network type. These values are used by PureEdgeSim's network model to simulate data transfer delays.
                </p>
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
                    {Object.entries(sharedConfig.networkConfig).map(([type, link]) => (
                        <div key={type} className="field-panel p-4">
                            <div className="text-xs font-bold text-[var(--ink)] mb-1">
                                {NETWORK_LABELS[type]?.label || type.toUpperCase()}
                            </div>
                            <div className="text-[10px] text-[var(--ink3)] mb-3">{NETWORK_LABELS[type]?.desc || ''}</div>
                            <div className="space-y-3">
                                <div>
                                    <label htmlFor={`network-${type}-bandwidth`} className="text-[13px] font-semibold text-[var(--ink2)] block mb-1.5">
                                        Bandwidth (Mbps)
                                    </label>
                                    <input
                                        id={`network-${type}-bandwidth`}
                                        type="number"
                                        step={type === 'wifi' || type === 'man' || type === 'ethernet' ? 100 : 10}
                                        min={1}
                                        value={link.bandwidth}
                                        onChange={(e) => updateNetwork(type, 'bandwidth', Math.max(1, parseFloat(e.target.value) || 1))}
                                        className="field-input w-full font-mono"
                                    />
                                </div>
                                <div>
                                    <label htmlFor={`network-${type}-latency`} className="text-[13px] font-semibold text-[var(--ink2)] block mb-1.5">
                                        Latency (seconds)
                                    </label>
                                    <input
                                        id={`network-${type}-latency`}
                                        type="number"
                                        step={0.001}
                                        min={0.0001}
                                        value={link.latency}
                                        onChange={(e) => updateNetwork(type, 'latency', Math.max(0.0001, parseFloat(e.target.value) || 0.001))}
                                        className="field-input w-full font-mono"
                                    />
                                </div>
                                <LinkVariabilityEditor
                                    value={link.variability}
                                    correlationGroup={`network-${type}`}
                                    compact
                                    onChange={variability => setSharedConfig(prev => ({
                                        ...prev,
                                        networkConfig: {
                                            ...prev.networkConfig,
                                            [type]: { ...prev.networkConfig[type], variability },
                                        },
                                    }))}
                                />
                            </div>
                        </div>
                    ))}
                </div>
            </div>}

            {/* Device Classes */}
            {sections.includes('devices') && <div className="premium-card">
                <div className="flex justify-between items-center mb-4">
                    <div className="flex items-center gap-2">
                        <Smartphone className="section-heading-icon" />
                        <span className="text-[var(--ink)] text-sm font-semibold">Device Classes</span>
                    </div>
                    <div className="flex items-center gap-3">
                        <span className={`text-xs font-mono ${totalPercent === 100 ? 'text-[var(--accent)]' : 'text-[var(--red)] font-bold'}`}>
                            Total: {totalPercent}%
                        </span>
                        <button
                            type="button"
                            onClick={addDeviceClass}
                            className="btn-level-2 text-[10px] font-semibold px-2.5 py-1 rounded-md"
                        >
                            + Add Class
                        </button>
                    </div>
                </div>
                <p className="text-xs text-[var(--ink2)] mb-4">
                    Define the mix of edge devices. Percentages control how many of each type are spawned out of the total device count ({sharedConfig.deviceCount}).
                    {totalPercent !== 100 && (
                        <span className="text-[var(--red)] font-medium ml-1">Percentages must sum to 100%.</span>
                    )}
                </p>

                <div className="space-y-2">
                    {Object.entries(sharedConfig.deviceClasses).map(([cls, dev]) => {
                        const isExpanded = expandedDevice === cls;
                        const label = DEVICE_LABELS[cls] || cls.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
                        return (
                            <div key={cls} className="border border-[var(--line)] rounded-lg overflow-hidden">
                                {/* Header row */}
                                <div className="flex items-center bg-[var(--surface2)]">
                                    <button
                                        type="button"
                                        className="flex flex-1 min-w-0 items-center gap-3 px-4 py-3 text-left hover:bg-[var(--surface3)] transition-colors"
                                        onClick={() => setExpandedDevice(isExpanded ? null : cls)}
                                        aria-expanded={isExpanded}
                                        aria-controls={`device-class-${cls}-details`}
                                    >
                                        <span className="text-[10px] text-[var(--ink4)] w-4" aria-hidden="true">{isExpanded ? '\u25BC' : '\u25B6'}</span>
                                        <span className="text-sm font-medium text-[var(--ink)] flex-1">{label}</span>
                                        <span className="text-xs font-mono text-[var(--ink2)]">{dev.percentage}%</span>
                                        <span className="hidden sm:inline text-xs font-mono text-[var(--ink4)]">{dev.cores}C / {dev.mips} MIPS</span>
                                        <span className={`text-[10px] px-1.5 py-0.5 rounded ${dev.mobility ? 'status-success' : 'bg-gray-100 dark:bg-gray-500/10 text-gray-500'}`}>
                                            {dev.mobility ? 'Mobile' : 'Static'}
                                        </span>
                                    </button>
                                    {!Object.keys(DEVICE_LABELS).includes(cls) && (
                                        <button
                                            type="button"
                                            onClick={() => removeDeviceClass(cls)}
                                            className="text-[10px] text-[var(--red)] hover:text-[var(--red)] px-3 py-2 mr-1"
                                            aria-label={`Remove device class ${label}`}
                                        >
                                            Remove
                                        </button>
                                    )}
                                </div>

                                {/* Expanded detail */}
                                {isExpanded && (
                                    <div id={`device-class-${cls}-details`} className="px-4 py-4 border-t border-[var(--line)] bg-[var(--surface)]">
                                        <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-5 gap-3 mb-3">
                                            {DEVICE_FIELDS.map(({ key, label: fLabel, unit, step, min, max }) => {
                                                const inputId = `device-class-${cls}-${key}`;
                                                return (
                                                <div key={key}>
                                                    <label htmlFor={inputId} className="text-[13px] font-semibold text-[var(--ink2)] block mb-1.5">
                                                        {fLabel} {unit && <span className="text-[var(--ink4)]">({unit})</span>}
                                                    </label>
                                                    <input
                                                        id={inputId}
                                                        type="number"
                                                        step={step}
                                                        min={min}
                                                        max={max}
                                                        value={dev[key] as number}
                                                        onChange={(e) => updateDevice(cls, key, Math.max(min ?? 0, parseFloat(e.target.value) || 0))}
                                                        className="field-input w-full font-mono text-xs"
                                                    />
                                                </div>
                                            )})}
                                        </div>
                                        <div className="flex gap-4">
                                            <label className="flex items-center gap-2 text-xs text-[var(--ink2)] cursor-pointer">
                                                <input
                                                    type="checkbox"
                                                    checked={dev.mobility}
                                                    onChange={(e) => updateDevice(cls, 'mobility', e.target.checked)}
                                                    className="range-input rounded border-[var(--line)]"
                                                />
                                                Mobile
                                            </label>
                                            <label className="flex items-center gap-2 text-xs text-[var(--ink2)] cursor-pointer">
                                                <input
                                                    type="checkbox"
                                                    checked={dev.battery}
                                                    onChange={(e) => updateDevice(cls, 'battery', e.target.checked)}
                                                    className="range-input rounded border-[var(--line)]"
                                                />
                                                Battery-powered
                                            </label>
                                        </div>
                                    </div>
                                )}
                            </div>
                        );
                    })}
                </div>
            </div>}
        </div>
    );
};

export default NetworkDeviceConfig;
