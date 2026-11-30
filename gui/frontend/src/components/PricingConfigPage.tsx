import { Activity, BarChart3, PlayCircle, SlidersHorizontal, Tag } from 'lucide-react';
import type { DdpgConfig, SharedConfig } from '../App';
import { PRICING_MODEL_OPTIONS } from '../pricingModels';

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
    /** Render inside a scenario step: no page heading or width cap. */
    embedded?: boolean;
}

const MODEL_DESCRIPTIONS: Record<string, string> = {
    DDPG: 'Deep Deterministic Policy Gradient agent learns an optimal pricing policy through environment interaction. Requires training iterations.',
    Stackelberg: 'Leader-follower game where the edge provider (leader) sets prices anticipating the users’ (followers’) best response.',
    'Load-Proportional': 'Threshold-based pricing: raises price when CPU utilization exceeds the high threshold, lowers when below the low threshold.',
    Lyapunov: 'Lyapunov-based online optimization balances profit maximization with queue stability using the V parameter as trade-off weight.',
    Fixed: 'Constant-price control for sensitivity analysis, causal comparison, and price sweeps.',
};

const DDPG_FIELDS: { key: keyof DdpgConfig; label: string; desc: string; step: number }[] = [
    { key: 'learningRateActor', label: 'Actor Learning Rate', desc: 'Step size for updating the actor (policy) network', step: 0.0001 },
    { key: 'learningRateCritic', label: 'Critic Learning Rate', desc: 'Step size for updating the critic (value) network', step: 0.0001 },
    { key: 'discountFactor', label: 'Discount Factor (\u03B3)', desc: 'How much future rewards are valued vs. immediate rewards (0\u20131)', step: 0.01 },
    { key: 'tau', label: 'Soft Update (\u03C4)', desc: 'Rate of target network updates; smaller = more stable', step: 0.001 },
    { key: 'replayBufferSize', label: 'Replay Buffer', desc: 'Number of past transitions stored for experience replay', step: 500 },
    { key: 'batchSize', label: 'Batch Size', desc: 'Mini-batch size sampled from replay buffer per update', step: 16 },
    { key: 'noiseSD', label: 'Exploration Noise (\u03C3)', desc: 'Standard deviation of Ornstein-Uhlenbeck exploration noise', step: 0.05 },
    { key: 'noiseDecay', label: 'Noise Decay', desc: 'Rate at which exploration noise decreases over episodes', step: 0.000001 },
    { key: 'randomDecisionSteps', label: 'Random Steps', desc: 'Initial steps with purely random actions for exploration', step: 100 },
    { key: 'modelUpdates', label: 'Updates per Step', desc: 'Number of gradient updates per environment step', step: 1 },
];

const PricingConfigPage = ({ sharedConfig, setSharedConfig, embedded = false }: Props) => {
    const wrapperClass = embedded ? 'space-y-5' : 'space-y-6 max-w-5xl mx-auto';
    const activateProviderMode = () => setSharedConfig(previous => {
        const total = previous.serverCount === 'Custom'
            ? previous.customServerCount : previous.serverCount;
        const normalized = total % 2 === 0 ? total : total + 1;
        return {
            ...previous,
            providerMode: true,
            executionMode: 'eval',
            linkStrategy: 'mesh',
            customServerCount: previous.serverCount === 'Custom'
                ? normalized : previous.customServerCount,
            providers: previous.providers.map(provider => ({
                ...provider,
                serverCount: normalized / 2,
            })) as SharedConfig['providers'],
        };
    });

    const selectSingleProviderModel = (pricingModel: string) => setSharedConfig(previous => ({
        ...previous,
        providerMode: false,
        pricingModel,
        executionMode: pricingModel === 'DDPG' ? previous.executionMode : 'eval',
    }));

    const studyModeSelector = (
        <section className="premium-card" aria-labelledby="pricing-study-mode-heading">
            <h2 id="pricing-study-mode-heading" className="card-title mb-3">Pricing study mode</h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <button type="button" onClick={() => selectSingleProviderModel(sharedConfig.pricingModel)}
                    aria-pressed={!sharedConfig.providerMode}
                    className={`text-left min-h-[68px] rounded-xl px-4 py-3 transition-colors ${!sharedConfig.providerMode ? 'border-2 border-[var(--accent-deep)] bg-[var(--surface2)]' : 'border border-[var(--line)] bg-[var(--surface)] hover:border-[var(--line2)]'}`}>
                    <span className="block text-[14px] font-semibold text-[var(--ink)]">Single-provider models</span>
                    <span className="block text-[12.5px] leading-snug mt-1 text-[var(--ink3)]">DDPG, Stackelberg, Load-Proportional, Lyapunov, and Fixed.</span>
                </button>
                <button type="button" onClick={activateProviderMode}
                    aria-pressed={sharedConfig.providerMode}
                    className={`text-left min-h-[68px] rounded-xl px-4 py-3 transition-colors ${sharedConfig.providerMode ? 'border-2 border-[var(--accent-deep)] bg-[var(--surface2)]' : 'border border-[var(--line)] bg-[var(--surface)] hover:border-[var(--line2)]'}`}>
                    <span className="block text-[14px] font-semibold text-[var(--ink)]">Two-provider market</span>
                    <span className="block text-[12.5px] leading-snug mt-1 text-[var(--ink3)]">Independent Fixed or Load-Proportional rules for paired providers.</span>
                </button>
            </div>
        </section>
    );

    const modelSelector = (
        <section aria-labelledby="pricing-options-heading">
            <div className="flex items-end justify-between gap-3 mb-3">
                <div>
                    <h2 id="pricing-options-heading" className="card-title">Pricing model</h2>
                    {sharedConfig.providerMode && (
                        <p className="text-[10px] text-[var(--ink3)] mt-1">Selecting one switches from the two-provider market to that model.</p>
                    )}
                </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
                {PRICING_MODEL_OPTIONS.map(m => {
                    const active = !sharedConfig.providerMode && sharedConfig.pricingModel === m.id;
                    return (
                        <button
                            key={m.id}
                            type="button"
                            onClick={() => selectSingleProviderModel(m.id)}
                            aria-pressed={active}
                            className={`text-left p-4 rounded-xl transition-colors ${active
                                ? 'border-2 border-[var(--accent-deep)] bg-[var(--surface2)]'
                                : 'border border-[var(--line)] hover:border-[var(--line2)] bg-[var(--surface)]'
                                }`}
                        >
                            <div className="flex flex-wrap items-center gap-2 mb-1">
                                <span className="text-sm font-bold text-[var(--ink)]">{m.label}</span>
                                <span className="text-[9px] font-medium uppercase tracking-wider px-1.5 py-0.5 rounded bg-[var(--surface2)] text-[var(--ink2)] border border-[var(--line)]">
                                    {m.category}
                                </span>
                            </div>
                            <p className="text-[11px] text-[var(--ink2)] leading-relaxed">{MODEL_DESCRIPTIONS[m.id]}</p>
                        </button>
                    );
                })}
            </div>
        </section>
    );

    if (sharedConfig.providerMode) {
        return (
            <div className={wrapperClass}>
                {!embedded && <div>
                    <div className="section-label mb-2">Two-provider market</div>
                    <h1 className="text-2xl font-semibold text-[var(--ink)]">Provider-specific pricing</h1>
                    <p className="text-sm text-[var(--ink2)] mt-1 max-w-3xl">
                        Each provider owns an independent posted-price rule. The legacy global pricing agent and RL execution controls are inactive in this mode.
                    </p>
                </div>}

                {studyModeSelector}
                {modelSelector}

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {sharedConfig.providers.map(provider => (
                        <section key={provider.id} className="premium-card" aria-labelledby={`pricing-${provider.id}`}>
                            <div className="flex items-start justify-between gap-3">
                                <div>
                                    <h2 id={`pricing-${provider.id}`} className="text-sm font-semibold text-[var(--ink)]">{provider.name}</h2>
                                    <p className="mt-1 text-[10px] font-mono text-[var(--ink3)]">{provider.id}</p>
                                </div>
                                <span className="soft-chip text-[9px]">
                                    {provider.controlTopology === 'CENTRALIZED' ? 'Centralized' : 'Decentralized'} control
                                </span>
                            </div>
                            <div className="mt-4 field-panel p-3">
                                <div className="section-label mb-1">Posted-price rule</div>
                                <div className="text-sm font-semibold text-[var(--accent-strong)]">
                                    {provider.pricing.model === 'FIXED' ? 'Fixed' : 'Load-proportional'}
                                </div>
                                <p className="mt-2 text-[10px] leading-4 text-[var(--ink2)]">
                                    {provider.pricing.model === 'FIXED'
                                        ? `Constant normalized action ${provider.pricing.fixed.price.toFixed(2)}.`
                                        : `Price ${provider.pricing.greedy.minimumPrice.toFixed(2)}–${provider.pricing.greedy.maximumPrice.toFixed(2)} across utilization thresholds ${provider.pricing.greedy.lowThreshold.toFixed(2)}–${provider.pricing.greedy.highThreshold.toFixed(2)}.`}
                                </p>
                            </div>
                        </section>
                    ))}
                </div>

                <div className="field-panel border-[var(--accent-line)] p-4 text-[11px] leading-5 text-[var(--ink2)]">
                    Configure provider pricing, control topology, physical symmetry and A/B factor swaps in <strong className="text-[var(--ink)]">Provider market</strong>{embedded ? ' below' : ' (Scenario → Economics & carbon)'}. Provider-mode simulations always run in evaluation mode because Fixed and Load-Proportional rules do not train a neural policy.
                </div>
            </div>
        );
    }

    return (
        <div className={wrapperClass}>
            {!embedded && <div>
                <h1 className="text-2xl font-semibold text-[var(--ink)]">Pricing models</h1>
                <p className="text-sm text-[var(--ink2)] mt-1">
                    Select and configure the edge pricing strategy. This determines how the edge provider sets computational service prices in response to demand.
                </p>
            </div>}

            {studyModeSelector}
            {modelSelector}

            {/* DDPG Hyperparameters */}
            {sharedConfig.pricingModel === 'DDPG' && (
                <div className="premium-card">
                    <div className="card-title mb-1 flex items-center gap-2">
                        <SlidersHorizontal className="section-heading-icon" />
                        DDPG Hyperparameters
                    </div>
                    <p className="card-subtitle mb-4">
                        These parameters control the deep reinforcement learning training process. Defaults are tuned for the standard CES scenario.
                    </p>
                    <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
                        {DDPG_FIELDS.map(({ key, label, desc, step }) => {
                            const inputId = `pricing-ddpg-${key}`;
                            const descriptionId = `${inputId}-description`;
                            return (
                            <div key={key} className="group relative">
                                <label htmlFor={inputId} className="text-[13px] font-semibold text-[var(--ink2)] block mb-1.5">{label}</label>
                                <input
                                    id={inputId}
                                    aria-describedby={descriptionId}
                                    type="number"
                                    step={step}
                                    min={0}
                                    value={sharedConfig.ddpgConfig[key]}
                                    onChange={(e) => {
                                        const val = Math.max(0, parseFloat(e.target.value) || 0);
                                        setSharedConfig(prev => ({ ...prev, ddpgConfig: { ...prev.ddpgConfig, [key]: val } }));
                                    }}
                                    className="field-input w-full font-mono"
                                />
                                <div id={descriptionId} className="field-help-text">
                                    <span>
                                        {desc}
                                    </span>
                                </div>
                            </div>
                        )})}
                    </div>
                </div>
            )}

            {/* Load-Proportional Thresholds */}
            {sharedConfig.pricingModel === 'Load-Proportional' && (
                <div className="premium-card">
                    <div className="card-title mb-1 flex items-center gap-2">
                        <BarChart3 className="section-heading-icon" />
                        Load-Proportional Thresholds
                    </div>
                    <p className="card-subtitle mb-4">
                        CPU utilization thresholds that trigger price adjustments. Price increases above the high threshold and decreases below the low threshold.
                    </p>
                    <div className="grid grid-cols-2 gap-6 max-w-md">
                        <div>
                            <label htmlFor="pricing-low-threshold" className="text-[13px] font-semibold text-[var(--ink2)] block mb-1.5">Low Threshold</label>
                            <input
                                id="pricing-low-threshold"
                                type="number" step={0.05} min={0} max={1}
                                value={sharedConfig.greedyConfig.lowThreshold}
                                onChange={(e) => setSharedConfig(prev => ({ ...prev, greedyConfig: { ...prev.greedyConfig, lowThreshold: Math.min(1, Math.max(0, parseFloat(e.target.value) || 0)) } }))}
                                className="field-input w-full font-mono"
                            />
                            <div className="mt-2 h-2 bg-[var(--surface2)] rounded-full overflow-hidden">
                                <div className="h-full bg-[var(--accent)] rounded-full" style={{ width: `${sharedConfig.greedyConfig.lowThreshold * 100}%` }} />
                            </div>
                        </div>
                        <div>
                            <label htmlFor="pricing-high-threshold" className="text-[13px] font-semibold text-[var(--ink2)] block mb-1.5">High Threshold</label>
                            <input
                                id="pricing-high-threshold"
                                type="number" step={0.05} min={0} max={1}
                                value={sharedConfig.greedyConfig.highThreshold}
                                onChange={(e) => setSharedConfig(prev => ({ ...prev, greedyConfig: { ...prev.greedyConfig, highThreshold: Math.min(1, Math.max(0, parseFloat(e.target.value) || 0)) } }))}
                                className="field-input w-full font-mono"
                            />
                            <div className="mt-2 h-2 bg-[var(--surface2)] rounded-full overflow-hidden">
                                <div className="h-full bg-[var(--accent-deep)] rounded-full" style={{ width: `${sharedConfig.greedyConfig.highThreshold * 100}%` }} />
                            </div>
                        </div>
                    </div>
                </div>
            )}

            {/* Lyapunov V */}
            {sharedConfig.pricingModel === 'Lyapunov' && (
                <div className="premium-card">
                    <div className="card-title mb-1 flex items-center gap-2">
                        <Activity className="section-heading-icon" />
                        Lyapunov Control Parameter
                    </div>
                    <p className="card-subtitle mb-4">
                        The V parameter controls the trade-off between profit maximization and queue stability. Larger V prioritizes profit at the cost of longer queues.
                    </p>
                    <div className="max-w-xs">
                        <label htmlFor="pricing-lyapunov-v" className="text-[13px] font-semibold text-[var(--ink2)] block mb-1.5">V Parameter</label>
                        <input
                            id="pricing-lyapunov-v"
                            type="number" step={0.5} min={0.1}
                            value={sharedConfig.lyapunovConfig.v}
                            onChange={(e) => setSharedConfig(prev => ({ ...prev, lyapunovConfig: { v: Math.max(0.1, parseFloat(e.target.value) || 1) } }))}
                            className="field-input w-full font-mono"
                        />
                    </div>
                </div>
            )}

            {sharedConfig.pricingModel === 'Fixed' && (
                <div className="premium-card">
                    <div className="card-title mb-1 flex items-center gap-2">
                        <Tag className="section-heading-icon" />
                        Fixed-price control
                    </div>
                    <p className="card-subtitle mb-4">
                        Set one normalized price for the whole run. Use several seeded runs per value for a defensible price-response sweep.
                    </p>
                    <div className="max-w-xs">
                        <label htmlFor="pricing-fixed-price" className="text-[13px] font-semibold text-[var(--ink2)] block mb-1.5">Price per MI</label>
                        <input
                            id="pricing-fixed-price"
                            type="number" step={0.05} min={0} max={1}
                            value={sharedConfig.fixedPrice ?? 0.5}
                            onChange={(e) => setSharedConfig(prev => ({
                                ...prev,
                                fixedPrice: Math.min(1, Math.max(0, parseFloat(e.target.value) || 0)),
                            }))}
                            className="field-input w-full font-mono"
                        />
                    </div>
                </div>
            )}

            {/* Stackelberg — no tunable params */}
            {sharedConfig.pricingModel === 'Stackelberg' && (
                <div className="premium-card">
                    <div className="card-title mb-1 flex items-center gap-2">
                        <Tag className="section-heading-icon" />
                        Stackelberg Equilibrium
                    </div>
                    <p className="card-subtitle">
                        The Stackelberg model computes an analytical equilibrium price at each step. No additional hyperparameters are required.
                        The leader (edge provider) optimizes price knowing the follower (users) will respond rationally by choosing the offloading ratio that maximizes their utility.
                    </p>
                </div>
            )}

            {/* Execution Mode */}
            <div className="premium-card">
                <div className="card-title mb-1 flex items-center gap-2">
                    <PlayCircle className="section-heading-icon" />
                    Execution Mode
                </div>
                <p className="card-subtitle mb-4">
                    {sharedConfig.pricingModel === 'DDPG'
                        ? 'DDPG supports training (learning a policy), evaluation (using a trained policy), or both sequentially.'
                        : 'Non-RL models run in evaluation mode only (no training phase).'}
                </p>
                <div className="flex gap-2 max-w-md">
                    {[
                        { id: 'both', label: 'Train + Eval', rlOnly: true },
                        { id: 'train', label: 'Train Only', rlOnly: true },
                        { id: 'eval', label: 'Eval Only', rlOnly: false },
                    ].map(m => {
                        const disabled = m.rlOnly && sharedConfig.pricingModel !== 'DDPG';
                        return (
                            <button
                                key={m.id}
                                type="button"
                                disabled={disabled}
                                onClick={() => setSharedConfig(prev => ({ ...prev, executionMode: m.id }))}
                                aria-pressed={sharedConfig.executionMode === m.id}
                                className={`choice-button flex-1 py-2 ${sharedConfig.executionMode === m.id ? 'choice-button-active' : ''}`}
                            >
                                {m.label}
                            </button>
                        );
                    })}
                </div>
            </div>
        </div>
    );
};

export default PricingConfigPage;
