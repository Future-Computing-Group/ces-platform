import type { DecisionPolicy, SharedConfig } from '../../App';

export type ArchitectureSection = 'control' | 'objective' | 'slo' | 'carbon' | 'cloud' | 'economics';

const ALL_SECTIONS: ArchitectureSection[] = ['control', 'objective', 'slo', 'carbon', 'cloud', 'economics'];

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
    /** Which groups of controls to render, in their fixed order. Defaults to all. */
    sections?: ArchitectureSection[];
}

export default function ArchitectureConfig({ sharedConfig, setSharedConfig, sections = ALL_SECTIONS }: Props) {
    const show = (section: ArchitectureSection) => sections.includes(section);
    // A single section is rendered as the body of its own card: no divider,
    // and its legend becomes the card title.
    const single = sections.length === 1;
    const groupClass = single ? '' : 'border-t border-[var(--line)] pt-4';
    const legendClass = single ? 'card-title mb-4' : 'text-sm font-medium text-[var(--ink2)] mb-3';
    const updateConfig = <K extends keyof SharedConfig>(key: K, value: SharedConfig[K]) => {
        setSharedConfig(prev => ({ ...prev, [key]: value }));
    };

    const updateCloud = (key: keyof SharedConfig['cloudConfig'], value: number) => {
        setSharedConfig(prev => ({
            ...prev,
            cloudConfig: {
                ...prev.cloudConfig,
                [key]: key === 'count' && prev.providerMode
                    ? Math.max(2, Math.ceil(value / 2) * 2) : value,
            },
            placement: key === 'count' && prev.placement.cloudRegions.length ? {
                ...prev.placement,
                cloudRegions: (() => {
                    const total = prev.providerMode
                        ? Math.max(2, Math.ceil(value / 2) * 2)
                        : Math.max(0, Math.floor(value));
                    if (prev.providerMode) {
                        return prev.providers.map(provider => ({
                            id: `cloud-${provider.id}`,
                            name: `${provider.name} Cloud`,
                            providerId: provider.id,
                            serverCount: total / 2,
                            accessLatency: prev.networkConfig.wan?.latency ?? 0.06,
                            accessBandwidth: prev.networkConfig.wan?.bandwidth ?? 20,
                            gatewaySiteId: prev.placement.edgeSites[0]?.id,
                            carbonIntensityGco2PerKWh: prev.carbonConfig.defaultCloudIntensityGco2PerKWh,
                            priceAction: prev.cloudConfig.priceAction,
                        }));
                    }
                    if (total === 0) return [];
                    const kept = prev.placement.cloudRegions
                        .slice(0, Math.min(prev.placement.cloudRegions.length, total))
                        .map(region => ({ ...region, serverCount: 1 }));
                    const assigned = kept.length;
                    if (kept.length) kept[0].serverCount += total - assigned;
                    return kept;
                })(),
            } : prev.placement,
        }));
    };

    type NumericEconomicsKey = Exclude<keyof SharedConfig['economicsConfig'], 'currencyCode'>;
    const updateEconomics = (key: NumericEconomicsKey, value: number) => {
        setSharedConfig(prev => ({
            ...prev,
            economicsConfig: { ...prev.economicsConfig, [key]: value },
        }));
    };

    const architectures = ['Centralized', 'Hybrid', 'Decentralized'] as const;
    const decisionPolicies: Array<{ value: DecisionPolicy; label: string; detail: string }> = [
        { value: 'WEIGHTED', label: 'Balanced', detail: 'Weighs latency, device battery energy and payment.' },
        { value: 'LATENCY_FIRST', label: 'Latency first', detail: 'Lowest feasible predicted completion time.' },
        { value: 'CARBON_FIRST', label: 'Carbon first', detail: 'Lowest feasible marginal operational emissions.' },
        { value: 'ENERGY_FIRST', label: 'Energy first', detail: 'Lowest device plus facility energy.' },
        { value: 'PAYMENT_FIRST', label: 'Payment first', detail: 'Lowest contracted user charge.' },
    ];

    const optionalNumber = (value: string) => value.trim() === '' ? null : Number(value);

    return (
        <div className="space-y-5">
            {show('control') && <>
            {single && <h2 className="card-title">Control</h2>}
            <fieldset className="grid grid-cols-1 md:grid-cols-[220px_1fr] gap-x-6 gap-y-3 items-center text-sm">
                <legend className="font-semibold text-[var(--ink2)] md:float-left">Control topology</legend>
                <div className="flex flex-wrap items-center gap-2">
                    {architectures.map((opt) => {
                        const active = sharedConfig.controlArchitecture === opt;
                        return (
                            <button
                                key={opt}
                                type="button"
                                onClick={() => updateConfig('controlArchitecture', opt)}
                                aria-pressed={active}
                                className={`choice-button ${active ? 'choice-button-active' : ''}`}
                            >
                                {opt}
                            </button>
                        );
                    })}
                </div>
            </fieldset>

            <div className="grid grid-cols-1 md:grid-cols-[220px_1fr] gap-x-6 gap-y-3 items-center text-sm">
                <label htmlFor="scenario-orchestration" className="font-semibold text-[var(--ink2)]">Execution destinations</label>
                <div>
                    <select
                        id="scenario-orchestration"
                        value={sharedConfig.orchestration}
                        onChange={e => setSharedConfig(previous => {
                            const orchestration = e.target.value;
                            if (orchestration !== 'EDGE_AND_CLOUD' || !previous.providerMode) {
                                return { ...previous, orchestration };
                            }
                            const count = Math.max(2, Math.ceil(previous.cloudConfig.count / 2) * 2);
                            const cloudRegions = previous.providers.map(provider => ({
                                id: `cloud-${provider.id}`,
                                name: `${provider.name} Cloud`,
                                providerId: provider.id,
                                serverCount: count / 2,
                                accessLatency: previous.networkConfig.wan?.latency ?? 0.06,
                                accessBandwidth: previous.networkConfig.wan?.bandwidth ?? 20,
                                gatewaySiteId: previous.placement.edgeSites[0]?.id,
                                carbonIntensityGco2PerKWh: previous.carbonConfig.defaultCloudIntensityGco2PerKWh,
                                priceAction: previous.cloudConfig.priceAction,
                            }));
                            return {
                                ...previous,
                                orchestration,
                                cloudConfig: { ...previous.cloudConfig, count },
                                placement: { ...previous.placement, cloudRegions },
                            };
                        })}
                        className="field-input min-w-[220px]"
                    >
                        <option value="EDGE_ONLY">Edge only</option>
                        <option value="EDGE_AND_CLOUD">Edge and Cloud</option>
                    </select>
                    <p className="text-[10px] text-[var(--ink3)] mt-1.5">
                        Where tasks may run. Edge and Cloud adds the Cloud tier.
                    </p>
                </div>
            </div>
            </>}

            {show('objective') && <fieldset className={groupClass}>
                <legend className={legendClass}>Placement objective</legend>
                <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
                    {decisionPolicies.map(policy => {
                        const active = sharedConfig.decisionConfig.policy === policy.value;
                        return (
                            <button key={policy.value} type="button"
                                onClick={() => setSharedConfig(previous => ({
                                    ...previous,
                                    decisionConfig: { ...previous.decisionConfig, policy: policy.value },
                                }))}
                                aria-pressed={active}
                                className={`text-left min-h-[76px] rounded-xl px-4 py-3 transition-colors ${active
                                    ? 'border-2 border-[var(--accent-deep)] bg-[var(--surface2)]'
                                    : 'border border-[var(--line)] bg-[var(--surface)] hover:border-[var(--line2)]'}`}>
                                <span className="block text-[14px] font-semibold text-[var(--ink)]">{policy.label}</span>
                                <span className="block text-[12.5px] leading-snug mt-1 text-[var(--ink3)]">{policy.detail}</span>
                            </button>
                        );
                    })}
                </div>
                <p className="text-[10px] text-[var(--ink3)] mt-2">
                    CES filters infeasible candidates first, then applies exactly one objective. Ties are deterministic.
                </p>
            </fieldset>}

            {show('slo') && <fieldset className={groupClass}>
                <legend className={legendClass}>Service-level objectives</legend>
                <label className="flex items-start gap-2 text-[14px] text-[var(--ink2)] mb-4">
                    <input type="checkbox" className="mt-0.5" checked={sharedConfig.sloConfig.enforceDeadline}
                        onChange={event => setSharedConfig(previous => ({
                            ...previous,
                            sloConfig: { ...previous.sloConfig, enforceDeadline: event.target.checked },
                        }))} />
                    <span>Reject placements whose predicted completion time, including the safety margin, exceeds the application deadline.</span>
                </label>
                <div className="grid grid-cols-2 md:grid-cols-3 min-[1600px]:grid-cols-6 gap-3">
                    <label className="text-[13px] font-semibold text-[var(--ink2)]">Completion margin
                        <input type="number" className="field-input mt-1 w-full" min={1} max={10} step={0.05}
                            value={sharedConfig.sloConfig.completionSafetyMargin}
                            onChange={event => setSharedConfig(previous => ({
                                ...previous,
                                sloConfig: { ...previous.sloConfig, completionSafetyMargin: Number(event.target.value) },
                            }))} />
                    </label>
                    <label className="text-[13px] font-semibold text-[var(--ink2)]">Success target (%)
                        <input type="number" className="field-input mt-1 w-full" min={0} max={100} step={0.1}
                            value={sharedConfig.sloConfig.minSuccessRate * 100}
                            onChange={event => setSharedConfig(previous => ({
                                ...previous,
                                sloConfig: { ...previous.sloConfig, minSuccessRate: Number(event.target.value) / 100 },
                            }))} />
                    </label>
                    <label className="text-[13px] font-semibold text-[var(--ink2)]">Payment cap / task
                        <input type="number" className="field-input mt-1 w-full" min={0} step="any" placeholder="No cap"
                            value={sharedConfig.sloConfig.maxPaymentPerTask ?? ''}
                            onChange={event => setSharedConfig(previous => ({
                                ...previous,
                                sloConfig: { ...previous.sloConfig, maxPaymentPerTask: optionalNumber(event.target.value) },
                            }))} />
                    </label>
                    <label className="text-[13px] font-semibold text-[var(--ink2)]">Carbon cap / task (g)
                        <input type="number" className="field-input mt-1 w-full" min={0} step="any" placeholder="No cap"
                            value={sharedConfig.sloConfig.maxCarbonPerTaskGco2 ?? ''}
                            onChange={event => setSharedConfig(previous => ({
                                ...previous,
                                sloConfig: { ...previous.sloConfig, maxCarbonPerTaskGco2: optionalNumber(event.target.value) },
                            }))} />
                    </label>
                    <label className="text-[13px] font-semibold text-[var(--ink2)] md:col-span-2">Carbon-rate target (gCO₂e/h)
                        <input type="number" className="field-input mt-1 w-full" min={0} step="any" placeholder="Report only"
                            value={sharedConfig.sloConfig.maxOperationalCarbonRateGco2PerHour ?? ''}
                            onChange={event => setSharedConfig(previous => ({
                                ...previous,
                                sloConfig: { ...previous.sloConfig, maxOperationalCarbonRateGco2PerHour: optionalNumber(event.target.value) },
                            }))} />
                    </label>
                </div>
                <p className="text-[10px] text-[var(--ink3)] mt-2">
                    Deadline, battery, payment, and per-task carbon are admission constraints. Success and carbon-rate targets are evaluated from completed run metrics.
                </p>
            </fieldset>}

            {show('carbon') && <fieldset className={groupClass}>
                <legend className={legendClass}>Operational carbon</legend>
                <label className="flex items-center gap-2 text-[14px] text-[var(--ink2)] mb-4">
                    <input type="checkbox" checked={sharedConfig.carbonConfig.enabled}
                        onChange={event => setSharedConfig(previous => ({
                            ...previous,
                            carbonConfig: { ...previous.carbonConfig, enabled: event.target.checked },
                            decisionConfig: !event.target.checked && previous.decisionConfig.policy === 'CARBON_FIRST'
                                ? { ...previous.decisionConfig, policy: 'WEIGHTED' }
                                : previous.decisionConfig,
                            sloConfig: !event.target.checked ? {
                                ...previous.sloConfig,
                                maxCarbonPerTaskGco2: null,
                                maxOperationalCarbonRateGco2PerHour: null,
                            } : previous.sloConfig,
                        }))} />
                    Enable location-based operational carbon accounting
                </label>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                    {([
                        ['deviceIntensityGco2PerKWh', 'Device gCO₂e/kWh'],
                        ['edgeIntensityGco2PerKWh', 'Edge gCO₂e/kWh'],
                        ['defaultCloudIntensityGco2PerKWh', 'Default Cloud gCO₂e/kWh'],
                    ] as const).map(([key, label]) => (
                        <label key={key} className="text-[13px] font-semibold text-[var(--ink2)]">{label}
                            <input type="number" className="field-input mt-1 w-full" min={0} step={1}
                                disabled={!sharedConfig.carbonConfig.enabled}
                                value={sharedConfig.carbonConfig[key]}
                                onChange={event => setSharedConfig(previous => ({
                                    ...previous,
                                    carbonConfig: { ...previous.carbonConfig, [key]: Number(event.target.value) },
                                }))} />
                        </label>
                    ))}
                    <label className="text-[13px] font-semibold text-[var(--ink2)]">Evidence / trace label
                        <input type="text" className="field-input mt-1 w-full" maxLength={200}
                            disabled={!sharedConfig.carbonConfig.enabled}
                            value={sharedConfig.carbonConfig.sourceLabel}
                            onChange={event => setSharedConfig(previous => ({
                                ...previous,
                                carbonConfig: { ...previous.carbonConfig, sourceLabel: event.target.value },
                            }))} />
                    </label>
                </div>
                <p className="text-[10px] text-[var(--ink3)] mt-2">
                    Intensities are fixed for one seeded run. Cloud-region overrides are configured in Locations. Facility PUE is applied to Edge and Cloud IT energy; network-link carbon is reported as outside the present boundary.
                </p>
            </fieldset>}

            {show('cloud') && sharedConfig.orchestration === 'EDGE_AND_CLOUD' && (
                <fieldset className={groupClass}>
                    <legend className={legendClass}>Cloud compute tier</legend>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                        {([
                            ['count', 'Instances', 1],
                            ['cores', 'Cores / instance', 1],
                            ['mips', 'MIPS / core', 100],
                            ['ram', 'RAM (MB)', 1024],
                            ['storage', 'Storage (MB)', 1000],
                            ['idleConsumption', 'Idle power (W)', 1],
                            ['maxConsumption', 'Max power (W)', 1],
                            ['priceAction', 'Normalized price action', 0.01],
                        ] as const).map(([key, label, step]) => (
                            <label key={key} className="text-[13px] font-semibold text-[var(--ink2)]">
                                {label}
                                <input
                                    type="number"
                                    min={key === 'priceAction' ? 0 : key === 'count' ? 0 : 1}
                                    max={key === 'priceAction' ? 1 : undefined}
                                    step={step}
                                    value={sharedConfig.cloudConfig[key]}
                                    onChange={event => updateCloud(key, Number(event.target.value))}
                                    className="field-input mt-1 w-full"
                                />
                            </label>
                        ))}
                    </div>
                    <p className="text-[10px] text-[var(--ink3)] mt-2">
                        The normalized action is converted to a monetary tariff by the economics assumptions below.
                    </p>
                </fieldset>
            )}

            {show('economics') && <fieldset className={groupClass}>
                <legend className={legendClass}>Provider economics</legend>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                    <label className="text-[13px] font-semibold text-[var(--ink2)]">
                        Currency code
                        <input
                            type="text"
                            maxLength={3}
                            value={sharedConfig.economicsConfig.currencyCode}
                            onChange={event => setSharedConfig(prev => ({
                                ...prev,
                                economicsConfig: {
                                    ...prev.economicsConfig,
                                    currencyCode: event.target.value.toUpperCase(),
                                },
                            }))}
                            className="field-input mt-1 w-full"
                        />
                    </label>
                    {([
                        ['electricityPricePerKWh', 'Electricity / kWh', 0.01, 0, undefined],
                        ['powerUsageEffectiveness', 'Facility PUE', 0.01, 1, undefined],
                        ['maxTariffPerGi', 'Maximum tariff / GI', 0.000001, 0.000000001, undefined],
                        ['referencePriceAction', 'Reference price action', 0.01, 0, 1],
                        ['ingressCostPerGb', 'Ingress / GB', 0.001, 0, undefined],
                        ['egressCostPerGb', 'Egress / GB', 0.001, 0, undefined],
                        ['slaPenaltyFraction', 'SLA penalty fraction', 0.01, 0, 1],
                        ['edgeInfrastructureCostPerServerHour', 'Edge server / hour', 0.01, 0, undefined],
                        ['cloudInfrastructureCostPerServerHour', 'Cloud server / hour', 0.01, 0, undefined],
                        ['pricingIntervalSeconds', 'Pricing interval (s)', 0.5, 0.001, 3600],
                    ] as const).map(([key, label, step, min, max]) => (
                        <label key={key} className="text-[13px] font-semibold text-[var(--ink2)]">
                            {label}
                            <input
                                type="number"
                                min={min}
                                max={max}
                                step={step}
                                value={sharedConfig.economicsConfig[key]}
                                onChange={event => updateEconomics(key, Number(event.target.value))}
                                className="field-input mt-1 w-full"
                            />
                        </label>
                    ))}
                </div>
                <p className="text-[10px] text-[var(--ink3)] mt-2">
                    These assumptions define task tariffs, facility energy, traffic, infrastructure, and SLA costs. Record the evidence source and sensitivity range for publication runs.
                </p>
            </fieldset>}
        </div>
    );
}
