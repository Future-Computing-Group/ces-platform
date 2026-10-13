import { ArrowLeftRight, Building2, ShieldCheck } from 'lucide-react';

import type { ProviderConfig as ProviderDefinition, SharedConfig } from '../../App';

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

type StudyTemplate = 'symmetry' | 'pricing' | 'topology' | 'crossed';

const templateLabels: Array<{ id: StudyTemplate; label: string; detail: string }> = [
    { id: 'symmetry', label: 'Symmetry control', detail: 'Same centralized control and fixed price.' },
    { id: 'pricing', label: 'Pricing only', detail: 'Same control; fixed versus load-proportional.' },
    { id: 'topology', label: 'Topology only', detail: 'Centralized versus decentralized; same fixed price.' },
    { id: 'crossed', label: 'Crossed factors', detail: 'Centralized fixed versus decentralized load-proportional.' },
];

export default function ProviderConfig({ sharedConfig, setSharedConfig }: Props) {
    const totalServers = sharedConfig.serverCount === 'Custom'
        ? sharedConfig.customServerCount : sharedConfig.serverCount;

    const updateProvider = (index: 0 | 1, update: Partial<ProviderDefinition>) => {
        setSharedConfig(previous => {
            const providers = previous.providers.map((provider, providerIndex) => (
                providerIndex === index ? { ...provider, ...update } : provider
            )) as [ProviderDefinition, ProviderDefinition];
            return { ...previous, providers };
        });
    };

    const applyTemplate = (template: StudyTemplate) => {
        setSharedConfig(previous => {
            const half = Math.floor((previous.serverCount === 'Custom'
                ? previous.customServerCount : previous.serverCount) / 2);
            const basePrice = previous.providers[0].pricing.fixed.price;
            const make = (
                provider: ProviderDefinition,
                controlTopology: ProviderDefinition['controlTopology'],
                model: ProviderDefinition['pricing']['model'],
            ): ProviderDefinition => ({
                ...provider,
                serverCount: half,
                controlTopology,
                pricing: {
                    ...provider.pricing,
                    model,
                    fixed: { price: basePrice },
                },
            });
            const choices = {
                symmetry: [make(previous.providers[0], 'CENTRALIZED', 'FIXED'),
                    make(previous.providers[1], 'CENTRALIZED', 'FIXED')],
                pricing: [make(previous.providers[0], 'CENTRALIZED', 'FIXED'),
                    make(previous.providers[1], 'CENTRALIZED', 'LOAD_PROPORTIONAL')],
                topology: [make(previous.providers[0], 'CENTRALIZED', 'FIXED'),
                    make(previous.providers[1], 'DECENTRALIZED', 'FIXED')],
                crossed: [make(previous.providers[0], 'CENTRALIZED', 'FIXED'),
                    make(previous.providers[1], 'DECENTRALIZED', 'LOAD_PROPORTIONAL')],
            } satisfies Record<StudyTemplate, [ProviderDefinition, ProviderDefinition]>;
            return { ...previous, providerMode: true, linkStrategy: 'mesh', providers: choices[template] };
        });
    };

    const swapFactors = () => {
        setSharedConfig(previous => {
            const [left, right] = previous.providers;
            return {
                ...previous,
                providers: [
                    { ...left, controlTopology: right.controlTopology, pricing: structuredClone(right.pricing) },
                    { ...right, controlTopology: left.controlTopology, pricing: structuredClone(left.pricing) },
                ],
            };
        });
    };

    const providers = sharedConfig.providers ?? [];
    const balanced = providers.length === 2 && totalServers % 2 === 0
        && providers.every(provider => provider.serverCount === totalServers / 2);

    return (
        <div className="space-y-5">
            <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div className="max-w-3xl">
                    <div className="flex items-center gap-2 text-sm font-semibold text-[var(--ink)]">
                        <Building2 className="h-4 w-4 text-[var(--accent-strong)]" />
                        Explicit provider market
                    </div>
                    <p className="mt-1 text-[11px] leading-5 text-[var(--ink3)]">
                        Two administrative providers receive pairwise-identical server classes, coordinates,
                        access links, power models, and carbon assumptions. Only declared control and pricing
                        factors differ.
                    </p>
                </div>
                <label className="flex items-center gap-2 text-xs text-[var(--ink2)]">
                    <input type="checkbox" checked={sharedConfig.providerMode}
                        onChange={event => setSharedConfig(previous => {
                            if (!event.target.checked) return { ...previous, providerMode: false };
                            const total = previous.serverCount === 'Custom'
                                ? previous.customServerCount : previous.serverCount;
                            const normalized = total % 2 === 0 ? total : total + 1;
                            return {
                                ...previous,
                                providerMode: true,
                                linkStrategy: 'mesh',
                                customServerCount: previous.serverCount === 'Custom'
                                    ? normalized : previous.customServerCount,
                                providers: previous.providers.map(provider => ({
                                    ...provider, serverCount: normalized / 2,
                                })) as SharedConfig['providers'],
                            };
                        })} />
                    Enable two-provider broker
                </label>
            </div>

            {sharedConfig.providerMode && (
                <>
                    <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                        {templateLabels.map(template => (
                            <button key={template.id} type="button" onClick={() => applyTemplate(template.id)}
                                className="choice-button min-h-[68px] text-left">
                                <span className="block text-xs font-semibold">{template.label}</span>
                                <span className="mt-1 block text-[10px] leading-4 opacity-75">{template.detail}</span>
                            </button>
                        ))}
                    </div>

                    <div className="grid gap-4 xl:grid-cols-2">
                        {providers.map((provider, rawIndex) => {
                            const index = rawIndex as 0 | 1;
                            return (
                                <fieldset key={provider.id} className="field-panel space-y-4 p-4">
                                    <legend className="px-1 text-xs font-semibold uppercase tracking-[0.1em] text-[var(--ink2)]">
                                        Provider {index === 0 ? 'A' : 'B'}
                                    </legend>
                                    <div className="grid grid-cols-2 gap-3">
                                        <label className="text-[11px] text-[var(--ink3)]">Name
                                            <input className="field-input mt-1 w-full" value={provider.name}
                                                maxLength={80}
                                                onChange={event => updateProvider(index, { name: event.target.value.replaceAll(',', '') })} />
                                        </label>
                                        <label className="text-[11px] text-[var(--ink3)]">Servers
                                            <input className="field-input mt-1 w-full" value={provider.serverCount}
                                                readOnly aria-readonly="true" />
                                        </label>
                                        <label className="text-[11px] text-[var(--ink3)]">Control topology
                                            <select className="field-input mt-1 w-full" value={provider.controlTopology}
                                                onChange={event => updateProvider(index, {
                                                    controlTopology: event.target.value as ProviderDefinition['controlTopology'],
                                                })}>
                                                <option value="CENTRALIZED">Centralized</option>
                                                <option value="DECENTRALIZED">Decentralized</option>
                                            </select>
                                        </label>
                                        <label className="text-[11px] text-[var(--ink3)]">Posted pricing
                                            <select className="field-input mt-1 w-full" value={provider.pricing.model}
                                                onChange={event => updateProvider(index, {
                                                    pricing: { ...provider.pricing, model: event.target.value as ProviderDefinition['pricing']['model'] },
                                                })}>
                                                <option value="FIXED">Fixed</option>
                                                <option value="LOAD_PROPORTIONAL">Load-proportional</option>
                                            </select>
                                        </label>
                                    </div>
                                    {provider.pricing.model === 'FIXED' ? (
                                        <label className="block text-[11px] text-[var(--ink3)]">Normalized fixed price
                                            <input type="number" min={0} max={1} step={0.01}
                                                className="field-input mt-1 w-full" value={provider.pricing.fixed.price}
                                                onChange={event => updateProvider(index, {
                                                    pricing: { ...provider.pricing, fixed: { price: Number(event.target.value) } },
                                                })} />
                                        </label>
                                    ) : (
                                        <div className="grid grid-cols-2 gap-3">
                                            {(['lowThreshold', 'highThreshold', 'minimumPrice', 'maximumPrice'] as const).map(key => (
                                                <label key={key} className="text-[11px] text-[var(--ink3)]">
                                                    {{
                                                        lowThreshold: 'Low-load threshold',
                                                        highThreshold: 'High-load threshold',
                                                        minimumPrice: 'Minimum price',
                                                        maximumPrice: 'Maximum price',
                                                    }[key]}
                                                    <input type="number" min={0} max={1} step={0.01}
                                                        className="field-input mt-1 w-full" value={provider.pricing.greedy[key]}
                                                        onChange={event => updateProvider(index, {
                                                            pricing: {
                                                                ...provider.pricing,
                                                                greedy: { ...provider.pricing.greedy, [key]: Number(event.target.value) },
                                                            },
                                                        })} />
                                                </label>
                                            ))}
                                            <p className="col-span-2 text-[10px] leading-4 text-[var(--ink3)]">
                                                Load is admitted MI plus queued MI divided by this pricing group&apos;s
                                                MI capacity over one interval. Price changes linearly between the
                                                low and high thresholds.
                                            </p>
                                        </div>
                                    )}
                                    <div className="font-mono text-[10px] text-[var(--ink3)]">id: {provider.id}</div>
                                </fieldset>
                            );
                        })}
                    </div>

                    <div className="flex flex-col gap-3 rounded-md border border-[var(--line)] bg-[var(--surface2)] p-3 sm:flex-row sm:items-center sm:justify-between">
                        <div className="flex items-start gap-2 text-[11px] leading-5 text-[var(--ink2)]">
                            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent-strong)]" />
                            <span>
                                Seeded uniform tie-breaking and physical symmetry are locked for this validated study.
                                {balanced ? ` ${totalServers / 2} paired servers are assigned to each provider.`
                                    : ' Select an even server count to restore a balanced design.'}
                            </span>
                        </div>
                        <button type="button" onClick={swapFactors}
                            className="choice-button flex shrink-0 items-center justify-center gap-2 px-3 py-2 text-xs">
                            <ArrowLeftRight className="h-3.5 w-3.5" />
                            Swap A/B factors
                        </button>
                    </div>
                    <label className="flex items-start gap-3 rounded-md border border-[var(--line)] p-3 text-[11px] leading-5 text-[var(--ink2)]">
                        <input type="checkbox" className="mt-1" checked={sharedConfig.brokerConfig.allowLocalExecution}
                            onChange={event => setSharedConfig(previous => ({
                                ...previous,
                                brokerConfig: { ...previous.brokerConfig, allowLocalExecution: event.target.checked },
                            }))} />
                        <span>
                            Allow local-device execution. Keep this disabled for provider-market experiments so the
                            calibrated offered load reaches the provider infrastructure. Enable it only when local
                            execution is an explicit experimental factor.
                        </span>
                    </label>
                </>
            )}
        </div>
    );
}
