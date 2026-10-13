import { Plus, Trash2 } from 'lucide-react';
import type { HeteroConfig, HomoConfig, SharedConfig } from '../../App';

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

export default function ServerCapacityConfig({ sharedConfig, setSharedConfig }: Props) {
    const updateConfig = <K extends keyof SharedConfig>(key: K, value: SharedConfig[K]) => {
        setSharedConfig(prev => ({ ...prev, [key]: value }));
    };

    const rebalanceSiteCounts = (sites: SharedConfig['placement']['edgeSites'], total: number) => {
        if (!sites.length) return sites;
        const kept = sites.slice(0, Math.max(1, Math.min(sites.length, total)));
        const previousTotal = kept.reduce((sum, site) => sum + site.serverCount, 0);
        const remaining = total - kept.length;
        const fractions: Array<{ index: number; value: number }> = [];
        const allocations = kept.map((site, index) => {
            const share = previousTotal > 0 ? site.serverCount / previousTotal : 1 / kept.length;
            const extra = Math.floor(remaining * share);
            fractions.push({ index, value: remaining * share - extra });
            return { ...site, serverCount: 1 + extra };
        });
        let assigned = allocations.reduce((sum, site) => sum + site.serverCount, 0);
        fractions.sort((left, right) => right.value - left.value);
        for (let index = 0; assigned < total; index = (index + 1) % fractions.length) {
            allocations[fractions[index].index].serverCount += 1;
            assigned += 1;
        }
        return allocations;
    };

    const updateServerCount = (value: number | 'Custom', explicitCustomCount?: number) => {
        setSharedConfig(previous => {
            const requestedTotal = value === 'Custom'
                ? (explicitCustomCount ?? previous.customServerCount)
                : value;
            const minimumPairedTotal = previous.providerMode && previous.heteroConfigs
                ? Object.keys(previous.heteroConfigs).length * 2 : 2;
            const boundedTotal = previous.providerMode
                ? Math.max(minimumPairedTotal, requestedTotal) : requestedTotal;
            const nextTotal = previous.providerMode && boundedTotal % 2 !== 0
                ? boundedTotal + 1 : boundedTotal;
            const providers = previous.providers.map(provider => ({
                ...provider, serverCount: nextTotal / 2,
            })) as SharedConfig['providers'];
            const heteroConfigs = previous.heteroConfigs
                ? rebalanceClassCounts(previous.heteroConfigs, nextTotal, previous.providerMode)
                : undefined;
            return {
                ...previous,
                serverCount: value,
                customServerCount: value === 'Custom' ? nextTotal : previous.customServerCount,
                providers,
                heteroConfigs,
                placement: {
                    ...previous.placement,
                    edgeSites: rebalanceSiteCounts(previous.placement.edgeSites, nextTotal),
                },
            };
        });
    };

    const rebalanceClassCounts = (
        classes: Record<string, HeteroConfig>, total: number, paired: boolean,
    ): Record<string, HeteroConfig> => {
        const entries = Object.entries(classes);
        const previousTotal = entries.reduce((sum, [, spec]) => sum + spec.count, 0);
        const allocationTotal = paired ? total / 2 : total;
        const unit = paired ? 2 : 1;
        const remaining = Math.max(0, allocationTotal - entries.length);
        const exact = entries.map(([, spec]) => remaining * spec.count / Math.max(1, previousTotal));
        const counts = exact.map(value => 1 + Math.floor(value));
        let assigned = counts.reduce((sum, value) => sum + value, 0);
        const order = exact.map((value, index) => ({ index, fraction: value - counts[index] }))
            .sort((left, right) => right.fraction - left.fraction || left.index - right.index);
        for (let index = 0; assigned < allocationTotal; index += 1) {
            counts[order[index % order.length].index] += 1;
            assigned += 1;
        }
        return Object.fromEntries(entries.map(([name, spec], index) => [
            name, { ...spec, count: counts[index] * unit },
        ]));
    };

    const updateHeteroConfig = (cls: string, field: keyof HeteroConfig, value: number) => {
        setSharedConfig(prev => ({
            ...prev,
            heteroConfigs: {
                ...prev.heteroConfigs,
                [cls]: {
                    ...prev.heteroConfigs![cls],
                    [field]: field === 'count' && prev.providerMode
                        ? Math.max(2, Math.ceil(value / 2) * 2) : value
                }
            }
        }));
    };

    const addHeteroClass = () => {
        if (!sharedConfig.heteroConfigs) return;
        const currentClasses = Object.keys(sharedConfig.heteroConfigs).sort();
        const lastClass = currentClasses[currentClasses.length - 1] || '@';
        const nextClass = String.fromCharCode(lastClass.charCodeAt(0) + 1);

        // Use class 'A' specs as a template for the new class
        const template = sharedConfig.heteroConfigs['A'] || { cores: 10, mips: 10000, ram: 32000, storage: 500000, idleConsumption: 50, maxConsumption: 100, count: 5 };

        setSharedConfig(prev => ({
            ...prev,
            heteroConfigs: {
                ...prev.heteroConfigs,
                        [nextClass]: { ...template, count: sharedConfig.providerMode ? 2 : 1 }
            }
        }));
    };

    const removeHeteroClass = (cls: string) => {
        if (!sharedConfig.heteroConfigs || Object.keys(sharedConfig.heteroConfigs).length <= 1) return;
        const newConfigs = { ...sharedConfig.heteroConfigs };
        delete newConfigs[cls];
        const total = sharedConfig.serverCount === 'Custom'
            ? sharedConfig.customServerCount : sharedConfig.serverCount;
        setSharedConfig(prev => ({
            ...prev,
            heteroConfigs: rebalanceClassCounts(newConfigs, total, prev.providerMode),
        }));
    };

    const resolvedServerCount = sharedConfig.serverCount === 'Custom'
        ? sharedConfig.customServerCount : sharedConfig.serverCount;
    const classCount = sharedConfig.heteroConfigs
        ? Object.values(sharedConfig.heteroConfigs).reduce((sum, spec) => sum + spec.count, 0)
        : resolvedServerCount;
    const edgeCapacity = sharedConfig.heteroConfigs
        ? Object.values(sharedConfig.heteroConfigs).reduce(
            (sum, spec) => sum + spec.count * spec.cores * spec.mips, 0,
        )
        : resolvedServerCount * sharedConfig.homoConfig.cores * sharedConfig.homoConfig.mips;
    let remainingDevices = sharedConfig.deviceCount;
    const rawOfferedLoad = sharedConfig.applications.reduce((sum, application, index) => {
        const devices = index === sharedConfig.applications.length - 1
            ? remainingDevices
            : Math.floor(application.usagePercentage * sharedConfig.deviceCount / 100);
        remainingDevices -= devices;
        return sum + Math.max(0, devices) * application.rate * application.taskLength;
    }, 0);
    const rawUtilization = edgeCapacity > 0 ? rawOfferedLoad / edgeCapacity : 0;
    const targetUtilization = sharedConfig.workloadCalibration?.mode === 'TARGET_EDGE_UTILIZATION'
        ? sharedConfig.workloadCalibration.targetEdgeUtilization : rawUtilization;
    const peakMultiplier: Record<string, number> = {
        steady: 1, ramp_up: 1, ramp_down: 1, burst: 3, sustained_overload: 3,
        sawtooth: 1.5, peak_hours: 1.8, random: 1.5,
    };
    const peakUtilization = targetUtilization * (peakMultiplier[sharedConfig.loadPattern] ?? 1);

    return (
        <div className="space-y-6">
            {/* Server Count */}
            <div className="grid grid-cols-1 lg:grid-cols-[190px_1fr] gap-x-6 gap-y-3 items-start text-sm">
                <div>
                    <div className="font-semibold text-[var(--ink)]">Server count</div>
                    <div className="text-[11px] text-[var(--ink3)] mt-1">Scale of the simulated edge pool.</div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    {[20, 100, 'Custom'].map((opt) => {
                        const active = sharedConfig.serverCount === opt;
                        return (
                        <button
                            key={opt}
                            type="button"
                            onClick={() => updateServerCount(opt as number | 'Custom')}
                            aria-pressed={active}
                            className={`option-card ${active ? 'option-card-active' : ''}`}
                        >
                            {opt === 'Custom' ? 'Custom' : `${opt} servers`}
                        </button>
                    )})}
                    {sharedConfig.serverCount === 'Custom' && (
                        <label className="sr-only" htmlFor="custom-server-count">Custom server count</label>
                    )}
                    {sharedConfig.serverCount === 'Custom' && (
                        <input
                            id="custom-server-count"
                            type="number"
                            min={sharedConfig.providerMode ? 2 : 1}
                            step={sharedConfig.providerMode ? 2 : 1}
                            value={sharedConfig.customServerCount}
                            onChange={(e) => {
                                const count = Math.max(1, parseInt(e.target.value) || 1);
                                updateServerCount('Custom', count);
                            }}
                            className="field-input w-28 text-center ml-1"
                        />
                    )}
                </div>
            </div>

            <div className="field-panel p-4 space-y-4" aria-label="Capacity and offered-load calibration">
                <div className="flex flex-col gap-2 md:flex-row md:items-start md:justify-between">
                    <div>
                        <div className="section-label">Capacity-normalized workload</div>
                        <p className="mt-1 max-w-3xl text-[11px] leading-5 text-[var(--ink3)]">
                            MIPS is interpreted per core. CES resolves the exact paired server mix, then scales
                            Poisson application rates to the requested base utilization. Temporal multipliers are
                            applied afterward, so overload remains explicit and auditable.
                        </p>
                    </div>
                    <label className="text-[11px] text-[var(--ink3)]">Calibration mode
                        <select className="field-input mt-1 block min-w-52"
                            value={sharedConfig.workloadCalibration?.mode ?? 'EXPLICIT_RATE'}
                            onChange={event => setSharedConfig(previous => ({
                                ...previous,
                                workloadCalibration: {
                                    ...(previous.workloadCalibration ?? { targetEdgeUtilization: 0.65 }),
                                    mode: event.target.value as SharedConfig['workloadCalibration']['mode'],
                                },
                            }))}>
                            <option value="TARGET_EDGE_UTILIZATION">Target Edge utilization</option>
                            <option value="EXPLICIT_RATE">Explicit application rates</option>
                        </select>
                    </label>
                </div>
                {sharedConfig.workloadCalibration?.mode === 'TARGET_EDGE_UTILIZATION' && (
                    <label className="block text-[11px] text-[var(--ink3)]">Base offered utilization
                        <div className="mt-1 flex items-center gap-3">
                            <input type="range" min={0.05} max={1.25} step={0.05}
                                className="min-w-0 flex-1" value={sharedConfig.workloadCalibration.targetEdgeUtilization}
                                onChange={event => setSharedConfig(previous => ({
                                    ...previous,
                                    workloadCalibration: {
                                        ...previous.workloadCalibration,
                                        targetEdgeUtilization: Number(event.target.value),
                                    },
                                }))} />
                            <input type="number" min={0.01} max={2} step={0.05}
                                className="field-input w-24 font-mono"
                                value={sharedConfig.workloadCalibration.targetEdgeUtilization}
                                onChange={event => setSharedConfig(previous => ({
                                    ...previous,
                                    workloadCalibration: {
                                        ...previous.workloadCalibration,
                                        targetEdgeUtilization: Math.min(2, Math.max(0.01, Number(event.target.value))),
                                    },
                                }))} />
                        </div>
                    </label>
                )}
                <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                    <div className="rounded-md border border-[var(--line)] bg-[var(--surface)] p-3"><div className="section-label !text-[8px]">Class assignment</div><div className="mt-1 font-mono text-xs">{classCount} / {resolvedServerCount}</div></div>
                    <div className="rounded-md border border-[var(--line)] bg-[var(--surface)] p-3"><div className="section-label !text-[8px]">Edge capacity</div><div className="mt-1 font-mono text-xs">{(edgeCapacity / 1_000_000).toFixed(3)} M MI/s</div></div>
                    <div className="rounded-md border border-[var(--line)] bg-[var(--surface)] p-3"><div className="section-label !text-[8px]">Base offered load</div><div className="mt-1 font-mono text-xs">{(targetUtilization * 100).toFixed(1)}%</div></div>
                    <div className="rounded-md border border-[var(--line)] bg-[var(--surface)] p-3"><div className="section-label !text-[8px]">Pattern peak</div><div className={`mt-1 font-mono text-xs ${peakUtilization > 1 ? 'text-amber-600' : ''}`}>{(peakUtilization * 100).toFixed(1)}%</div></div>
                </div>
                {classCount !== resolvedServerCount && (
                    <p className="text-[11px] text-red-600" role="alert">
                        Class counts must equal the server count before this experiment can be reviewed.
                    </p>
                )}
            </div>

            {/* Homogeneous vs Heterogeneous Selection */}
            <div className="grid grid-cols-1 lg:grid-cols-[190px_1fr] gap-x-6 gap-y-3 items-start text-sm">
                <div>
                    <div className="font-semibold text-[var(--ink)]">Capacity model</div>
                    <div className="text-[11px] text-[var(--ink3)] mt-1">Use one class or tiered server classes.</div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    {['Homogeneous', 'Heterogeneous'].map((opt) => {
                        const active = (opt === 'Heterogeneous' && sharedConfig.heteroConfigs) || (opt === 'Homogeneous' && !sharedConfig.heteroConfigs);
                        return (
                        <button key={opt} type="button" onClick={() => {
                            if (opt === 'Homogeneous') {
                                const rest = { ...sharedConfig };
                                delete rest.heteroConfigs;
                                setSharedConfig(rest);
                            } else {
                                if (!sharedConfig.heteroConfigs) {
                                    setSharedConfig({
                                        ...sharedConfig,
                                        heteroConfigs: {
                                            A: { cores: 20, mips: 23809, ram: 115663, storage: 1893492, idleConsumption: 125, maxConsumption: 220, count: 6 },
                                            B: { cores: 15, mips: 19048, ram: 77108, storage: 1211834, idleConsumption: 105, maxConsumption: 185, count: 8 },
                                            C: { cores: 10, mips: 14286, ram: 48193, storage: 757396, idleConsumption: 85, maxConsumption: 150, count: 6 },
                                        }
                                    });
                                }
                            }
                        }} aria-pressed={Boolean(active)} className={`option-card ${active ? 'option-card-active' : ''}`}>
                            {opt}
                        </button>
                    )})}
                </div>
            </div>

            {/* Specification Details */}
            {!sharedConfig.heteroConfigs && (
                <div className="mt-4 pt-4 border-t border-[var(--line)]">
                    <div className="section-label mb-4">Homogeneous Server Specifications</div>
                    <div className="field-panel p-5 space-y-3 relative overflow-hidden">
                        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-4 text-xs">
                            {([
                                { label: 'Cores', field: 'cores' },
                                { label: 'MIPS', field: 'mips' },
                                { label: 'RAM (MB)', field: 'ram' },
                                { label: 'Storage (MB)', field: 'storage' },
                                { label: 'Idle (W)', field: 'idleConsumption' },
                                { label: 'Max (W)', field: 'maxConsumption' }
                            ] as const satisfies readonly { label: string; field: keyof HomoConfig }[]).map(({ label, field }) => {
                                const inputId = `homogeneous-${field}`;
                                return (
                                <div key={field}>
                                    <label htmlFor={inputId} className="text-[var(--ink2)] font-semibold block mb-1.5">{label}</label>
                                    <input
                                        id={inputId}
                                        type="number"
                                        min="1"
                                        value={sharedConfig.homoConfig[field]}
                                        onChange={e => updateConfig('homoConfig', { ...sharedConfig.homoConfig, [field]: Math.max(1, parseInt(e.target.value) || 1) })}
                                        className="field-input w-full"
                                    />
                                </div>
                            )})}
                        </div>
                    </div>
                </div>
            )}

            {sharedConfig.heteroConfigs && (
                <div className="mt-4 pt-4 border-t border-[var(--line)]">
                    <div className="flex items-center justify-between mb-4">
                        <div>
                            <div className="section-label">Heterogeneous Class Specifications</div>
                            <div className="text-[11px] text-[var(--ink3)] mt-1">Each class becomes a server tier in generated CES infrastructure.</div>
                        </div>
                        <button
                            type="button"
                            onClick={addHeteroClass}
                            className="btn-level-2 flex items-center space-x-2 px-3 py-1.5 rounded-md text-xs"
                        >
                            <Plus className="w-3.5 h-3.5" />
                            <span>ADD CLASS</span>
                        </button>
                    </div>
                    <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
                        {(Object.entries(sharedConfig.heteroConfigs) as [string, HeteroConfig][]).sort(([a], [b]) => a.localeCompare(b)).map(([cls, specs]) => (
                            <div key={cls} className="field-panel p-5 space-y-4 relative group min-w-0">
                                <div className="flex items-start justify-between gap-4">
                                    <div>
                                        <div className="text-[15px] font-black text-[var(--ink)]">Class {cls}</div>
                                        <div className="text-[10px] text-[var(--ink3)] mt-0.5 uppercase tracking-widest">Server capacity tier</div>
                                    </div>
                                    <div className="flex items-center space-x-2">
                                        <span className="soft-chip">{cls}</span>
                                    {Object.keys(sharedConfig.heteroConfigs!).length > 1 && (
                                        <button
                                            type="button"
                                            onClick={() => removeHeteroClass(cls)}
                                            className="text-[#b0ada8] hover:text-red-400 transition-colors"
                                            aria-label={`Remove server class ${cls}`}
                                        >
                                            <Trash2 className="w-3.5 h-3.5" />
                                        </button>
                                    )}
                                    </div>
                                </div>

                                <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-xs pt-1">
                                    {([
                                        { label: 'Count', field: 'count' },
                                        { label: 'Cores', field: 'cores' },
                                        { label: 'MIPS', field: 'mips' },
                                        { label: 'RAM (MB)', field: 'ram' },
                                        { label: 'Storage (MB)', field: 'storage' },
                                        { label: 'Idle (W)', field: 'idleConsumption' },
                                        { label: 'Max (W)', field: 'maxConsumption' }
                                    ] as const satisfies readonly { label: string; field: keyof HeteroConfig }[]).map(({ label, field }) => {
                                        const inputId = `heterogeneous-${cls}-${field}`;
                                        return (
                                        <div key={field} className={field === 'count' ? 'col-span-2 md:col-span-4' : ''}>
                                            <label htmlFor={inputId} className="text-[var(--ink2)] font-semibold block mb-1.5">{label}</label>
                                            <input
                                                id={inputId}
                                                type="number"
                                                min="1"
                                                value={specs[field]}
                                                onChange={e => updateHeteroConfig(cls, field, Math.max(1, parseInt(e.target.value) || 1))}
                                                className="field-input w-full"
                                            />
                                        </div>
                                    )})}
                                </div>
                            </div>
                        ))}
                    </div>
                </div>
            )}
        </div>
    );
}
