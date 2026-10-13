import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { Play, Loader2, Server, ExternalLink, Square, X } from 'lucide-react';
import type { SharedConfig, ActiveJob, ResourceSpec, UserNotice } from '../../App';
import ResourceConfig from '../ResourceConfig';
import ConfigurationEvidencePanel from '../ConfigurationEvidencePanel';
import { NON_RL_PRICING_MODELS, PRICING_MODEL_OPTIONS } from '../../pricingModels';
import type { EvidenceState } from '../../scenario/submission';
import { executionEnvironment, executionEnvironmentLabel } from '../../computeTargets';

interface ControlPanelProps {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
    activeCount: number;
    activeJob: ActiveJob | null;
    running: boolean;
    onStart: () => void;
    onStop: () => void;
    isSubmitting: boolean;
    evidenceState: EvidenceState;
    onVerify: () => Promise<unknown>;
    notice: UserNotice | null;
    onDismissNotice: () => void;
}

function formatElapsedTime(startedAt?: string): string {
    if (!startedAt) return '--';
    const start = new Date(startedAt).getTime();
    const now = Date.now();
    const elapsed = Math.max(0, now - start);

    const hours = Math.floor(elapsed / 3600000);
    const minutes = Math.floor((elapsed % 3600000) / 60000);
    const seconds = Math.floor((elapsed % 60000) / 1000);

    if (hours > 0) return `${hours}h ${minutes}m`;
    if (minutes > 0) return `${minutes}m ${seconds}s`;
    return `${seconds}s`;
}

function calculateProgress(startedAt?: string, durationMinutes?: number): number {
    if (!startedAt || !durationMinutes) return 0;
    const start = new Date(startedAt).getTime();
    const now = Date.now();
    const elapsed = now - start;
    const totalMs = durationMinutes * 60 * 1000;
    return Math.min(100, Math.max(0, (elapsed / totalMs) * 100));
}

const ControlPanel: React.FC<ControlPanelProps> = ({
    sharedConfig,
    setSharedConfig,
    activeCount,
    activeJob,
    running,
    onStart,
    onStop,
    isSubmitting,
    evidenceState,
    onVerify,
    notice,
    onDismissNotice,
}) => {
    const navigate = useNavigate();
    const [elapsedTime, setElapsedTime] = useState<string>('--');
    const [progress, setProgress] = useState<number>(0);

    useEffect(() => {
        if (!activeJob?.startedAt) {
            setElapsedTime('--');
            setProgress(0);
            return;
        }

        const updateTime = () => {
            setElapsedTime(formatElapsedTime(activeJob.startedAt));
            const duration = activeJob.config?.duration || sharedConfig.duration;
            setProgress(calculateProgress(activeJob.startedAt, duration));
        };

        updateTime();
        const interval = setInterval(updateTime, 1000);
        return () => clearInterval(interval);
    }, [activeJob?.startedAt, activeJob?.config?.duration, sharedConfig.duration]);

    useEffect(() => {
        if ((sharedConfig.providerMode || sharedConfig.pricingModel !== 'DDPG')
            && sharedConfig.executionMode !== 'eval') {
            setSharedConfig(prev => ({ ...prev, executionMode: 'eval' }));
        }
    }, [sharedConfig.providerMode, sharedConfig.pricingModel, sharedConfig.executionMode, setSharedConfig]);

    const selectedTarget = sharedConfig.computeTargets.find(t => t.id === sharedConfig.selectedTargetId);
    const selectedEnvironment = executionEnvironment(selectedTarget);
    const selectedTargetCheck = selectedTarget
        ? sharedConfig.targetCheckResults?.[selectedTarget.id]
        : undefined;
    const remoteTargetReady = selectedEnvironment === 'local' || selectedTargetCheck?.reachable === true;
    const runButtonLabel = selectedEnvironment === 'local'
        ? 'Run Locally'
        : selectedEnvironment === 'hpc-slurm' ? 'Submit to Slurm' : 'Run on remote Docker';
    const resourcePricingModel = sharedConfig.providerMode
        ? sharedConfig.providers.some(provider => provider.pricing.model === 'LOAD_PROPORTIONAL')
            ? 'Load-Proportional'
            : 'Fixed'
        : sharedConfig.pricingModel;

    const handleActiveJobClick = () => {
        if (activeJob?.id) {
            navigate(`/simulations/${activeJob.id}`);
        }
    };
    const parameterFields = [
        { label: 'Duration (min)', key: 'duration' as const },
        { label: 'Seed', key: 'seed' as const },
        { label: 'Iterations', key: 'iterations' as const },
        { label: 'Devices', key: 'deviceCount' as const },
    ];

    return (
        <aside id="run-controls" className="app-control-panel w-full md:w-[288px] border-l flex flex-col h-full shrink-0 z-20" aria-label="Run controls">
            <div className="flex-1 overflow-y-auto no-scrollbar">

                {notice && (
                    <div
                        className={`run-notice run-notice-${notice.tone}`}
                        role={notice.tone === 'error' ? 'alert' : 'status'}
                        aria-live={notice.tone === 'error' ? 'assertive' : 'polite'}
                    >
                        <span>{notice.message}</span>
                        <button type="button" onClick={onDismissNotice} aria-label="Dismiss notification">
                            <X className="w-3.5 h-3.5" aria-hidden="true" />
                        </button>
                    </div>
                )}

                {/* Active Job */}
                <div className="p-3.5 border-b border-[var(--line)]">
                    <div className="section-label mb-3">Active run</div>
                    {activeCount > 0 && activeJob ? (
                        <button
                            type="button"
                            onClick={handleActiveJobClick}
                            className="w-full text-left bg-[var(--surface2)] border border-[var(--line)] rounded-lg p-3 cursor-pointer hover:border-[var(--accent-line)] transition-all group"
                        >
                            <div className="flex justify-between items-center mb-2">
                                <div className="text-[12px] font-semibold truncate pr-2 group-hover:text-[var(--accent-strong)] transition-colors">
                                    {activeJob.config?.topology || sharedConfig.controlArchitecture[0]}_{activeJob.config?.server_count || sharedConfig.serverCount} · seed {activeJob.config?.seed || sharedConfig.seed}
                                </div>
                                <span className="text-[9px] px-1.5 py-0.5 rounded-full font-bold flex items-center gap-1 bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-line)]">
                                    {activeJob.status === 'running' ? 'Running' : 'Queued'}
                                </span>
                            </div>
                            <div
                                className="h-1.5 bg-[var(--bg)] rounded-full overflow-hidden mb-2"
                                role="progressbar"
                                aria-label="Active run progress estimate"
                                aria-valuemin={0}
                                aria-valuemax={100}
                                aria-valuenow={Math.round(progress)}
                            >
                                <div
                                    className={`h-full transition-all duration-1000 ${progress < 100 ? 'bg-[var(--accent)]' : 'bg-[var(--accent-strong)]'}`}
                                    style={{ width: `${Math.max(2, progress)}%` }}
                                />
                            </div>
                            <div className="flex justify-between text-[11px] text-[var(--ink3)]">
                                <span>{progress.toFixed(0)}% complete</span>
                                <span>{elapsedTime} elapsed</span>
                            </div>
                            {/* Backend target */}
                            {(activeJob.targetName || activeJob.config?.target_name) && (
                                <div className="mt-2 flex items-center gap-1.5 text-[10px] text-[var(--ink2)]">
                                    <Server className="w-3 h-3 opacity-60" />
                                    <span className="truncate">{activeJob.targetName || activeJob.config?.target_name}</span>
                                </div>
                            )}
                            <div className="mt-1.5 flex items-center justify-between">
                                <div className="text-[10px] text-[var(--ink3)] font-mono truncate">
                                    {activeJob.id.substring(0, 12)}...
                                </div>
                                <ExternalLink className="w-3 h-3 text-[var(--ink3)] group-hover:text-[var(--accent-strong)] transition-colors" />
                            </div>
                        </button>
                    ) : activeCount > 0 ? (
                        <div className="bg-[var(--surface2)] border border-[var(--line)] rounded-md p-3">
                            <div className="flex items-center gap-2 text-[12px] text-[var(--ink2)]">
                                <Loader2 className="w-3 h-3 animate-spin" />
                                Loading job details...
                            </div>
                        </div>
                    ) : (
                        <div className="text-[12px] text-[var(--ink3)] py-4 text-center">No active runs</div>
                    )}
                </div>

                <ConfigurationEvidencePanel state={evidenceState} onVerify={onVerify} />

                {/* Parameters */}
                <div className="p-3.5 border-b border-[var(--line)]">
                    <div className="section-label mb-3">Run settings</div>
                    <div className="field-panel">
                        {parameterFields.map((p) => {
                            const inputId = `run-setting-${p.key}`;
                            return (
                                <div key={p.key} className="field-row flex flex-col">
                                    <div className="flex justify-between items-center mb-1">
                                        <label htmlFor={inputId} className="field-label">{p.label}</label>
                                    </div>
                                    <input
                                        id={inputId}
                                        type="number"
                                        min={1}
                                        value={sharedConfig[p.key]}
                                        onChange={(e) => {
                                            const val = Math.max(1, parseInt(e.target.value) || 1);
                                            setSharedConfig(prev => ({ ...prev, [p.key]: val }));
                                        }}
                                        className="field-input"
                                    />
                                </div>
                            );
                        })}
                        <div className="field-row flex flex-col">
                            <div className="flex justify-between items-center mb-1">
                                <label htmlFor="run-setting-target" className="field-label">Target</label>
                            </div>
                            <select
                                id="run-setting-target"
                                value={sharedConfig.selectedTargetId}
                                onChange={(e) => setSharedConfig(prev => ({ ...prev, selectedTargetId: e.target.value }))}
                                className="field-input text-[var(--accent)] font-medium appearance-none"
                            >
                                {(sharedConfig.computeTargets || []).map(t => (
                                    <option key={t.id} value={t.id}>
                                        {t.name} — {executionEnvironmentLabel(t)}
                                    </option>
                                ))}
                            </select>
                            <div className={`mt-1.5 text-[10px] ${remoteTargetReady ? 'text-[var(--ink3)]' : 'text-amber-500'}`}>
                                {executionEnvironmentLabel(selectedTarget)} · {
                                    selectedEnvironment === 'local'
                                        ? 'local readiness is checked during verification'
                                        : selectedTargetCheck?.reachable
                                            ? 'ready'
                                            : selectedTargetCheck ? 'unavailable; check the target again' : 'readiness check required'
                                }
                            </div>
                        </div>
                    </div>
                    <p className="text-[10px] text-[var(--ink3)] mt-2">
                        These values define the run submitted to the simulation queue.
                    </p>
                </div>

                {/* Resource Configuration */}
                <ResourceConfig
                    pricingModel={resourcePricingModel}
                    deviceCount={sharedConfig.deviceCount}
                    serverCount={typeof sharedConfig.serverCount === 'number' ? sharedConfig.serverCount : sharedConfig.customServerCount}
                    topology={sharedConfig.controlArchitecture}
                    loadPattern={sharedConfig.loadPattern}
                    duration={sharedConfig.duration}
                    iterations={sharedConfig.iterations}
                    resourceMode={sharedConfig.resourceMode}
                    resourceSpec={sharedConfig.resourceSpec}
                    selectedTargetId={sharedConfig.selectedTargetId}
                    computeTargets={sharedConfig.computeTargets}
                    onResourceModeChange={(mode) => setSharedConfig(prev => ({ ...prev, resourceMode: mode }))}
                    onResourceSpecChange={(spec: ResourceSpec) => setSharedConfig(prev => ({ ...prev, resourceSpec: spec }))}
                />

                {sharedConfig.providerMode ? (
                    <div className="p-3.5 border-b border-[var(--line)]">
                        <div className="flex items-center justify-between gap-2 mb-3">
                            <div className="section-label">Provider pricing</div>
                            <span className="text-[9px] text-[var(--accent-strong)] font-bold bg-[var(--accent-soft)] border border-[var(--accent-line)] px-2 py-0.5 rounded">
                                Eval only
                            </span>
                        </div>
                        <div className="space-y-2">
                            {sharedConfig.providers.map(provider => (
                                <div key={provider.id} className="field-panel px-2.5 py-2">
                                    <div className="flex items-center justify-between gap-2 text-[10px]">
                                        <span className="font-semibold text-[var(--ink)]">{provider.name}</span>
                                        <span className="font-mono text-[var(--accent-strong)]">
                                            {provider.pricing.model === 'LOAD_PROPORTIONAL' ? 'Load-proportional' : 'Fixed'}
                                        </span>
                                    </div>
                                    <div className="mt-1 text-[9px] text-[var(--ink3)]">
                                        {provider.controlTopology === 'CENTRALIZED' ? 'Centralized' : 'Decentralized'} control
                                    </div>
                                </div>
                            ))}
                        </div>
                        <p className="mt-2 text-[9px] leading-4 text-[var(--ink3)]">
                            Explicit provider rules govern this run. Legacy global pricing and RL controls are inactive.
                        </p>
                        <button type="button" onClick={() => navigate('/config/pricing')}
                            className="choice-button mt-3 w-full px-3 py-2 text-[10px] font-semibold">
                            View all pricing options
                        </button>
                    </div>
                ) : (
                    <>
                        {/* Pricing Model */}
                        <div className="p-3.5 border-b border-[var(--line)]">
                            <div className="section-label mb-3">Pricing model</div>
                            <div className="grid grid-cols-2 gap-2">
                                {PRICING_MODEL_OPTIONS.map(({ id, label }) => (
                                    <button
                                        key={id}
                                        type="button"
                                        onClick={() => setSharedConfig(prev => ({ ...prev, pricingModel: id }))}
                                        aria-pressed={sharedConfig.pricingModel === id}
                                        className={`choice-button py-2 px-1 rounded-md text-[11px] font-semibold flex items-center justify-center ${sharedConfig.pricingModel === id ? 'choice-button-active' : ''}`}
                                    >
                                        {label}
                                    </button>
                                ))}
                            </div>
                        </div>

                        {/* Execution Mode */}
                        <div className="p-3.5 border-b border-[var(--line)]">
                            <div className="flex justify-between items-center mb-4">
                                <div className="section-label">RL mode</div>
                                {NON_RL_PRICING_MODELS.has(sharedConfig.pricingModel) && (
                                    <span className="text-[9px] text-[var(--accent-strong)] font-bold bg-[var(--accent-soft)] border border-[var(--accent-line)] px-2 py-0.5 rounded">Eval only</span>
                                )}
                            </div>
                            <div className="flex flex-col gap-2">
                                {[
                                    { id: 'both', label: 'Train + Eval' },
                                    { id: 'train', label: 'Train only' },
                                    { id: 'eval', label: 'Eval only' }
                                ].map(m => {
                                    const isDisabled = NON_RL_PRICING_MODELS.has(sharedConfig.pricingModel) && m.id !== 'eval';
                                    return (
                                        <button
                                            key={m.id}
                                            type="button"
                                            disabled={isDisabled}
                                            onClick={() => setSharedConfig(prev => ({ ...prev, executionMode: m.id }))}
                                            aria-pressed={sharedConfig.executionMode === m.id}
                                            className={`choice-button flex-1 py-2 px-3 rounded-md text-[11px] font-semibold flex items-center justify-center ${sharedConfig.executionMode === m.id ? 'choice-button-active' : ''} ${isDisabled ? 'cursor-not-allowed opacity-50' : ''}`}
                                            title={isDisabled ? "Only evaluation is available for non-RL models" : ""}
                                        >
                                            {m.label}
                                        </button>
                                    );
                                })}
                            </div>
                        </div>
                    </>
                )}

                {/* Summary */}
                <div className="p-3.5">
                    <div className="section-label mb-3">Run summary</div>
                    <div className="bg-[var(--surface2)] border border-[var(--line)] rounded-md p-3 text-[10px] text-[var(--ink2)] leading-relaxed">
                        {sharedConfig.providerMode ? '2 providers · global broker' : sharedConfig.controlArchitecture} · {sharedConfig.serverCount} servers · {sharedConfig.heteroConfigs ? 'Hetero' : 'Homo'}<br />
                        {sharedConfig.providerMode
                            ? `${sharedConfig.providers[0].pricing.model === 'FIXED' ? 'Fixed' : 'Load-proportional'} / ${sharedConfig.providers[1].pricing.model === 'FIXED' ? 'Fixed' : 'Load-proportional'}`
                            : sharedConfig.pricingModel} · {sharedConfig.executionMode} · {sharedConfig.iterations} iters · {sharedConfig.duration}min<br />
                        {sharedConfig.deviceCount} devices · seed {sharedConfig.seed}<br />
                        {sharedConfig.resourceSpec && (
                            <>
                                <span className="text-[var(--accent-strong)]">
                                    {(sharedConfig.resourceSpec.memory_mb / 1024).toFixed(1)}GB · {sharedConfig.resourceSpec.cpu_cores} cores
                                </span>
                                <br />
                            </>
                        )}
                        <span className="text-[var(--accent-strong)]">{selectedTarget?.name || 'Local'}</span>
                    </div>
                </div>

            </div>

            <div className="p-3.5 border-t border-[var(--line)] bg-[var(--surface)]">
                <button
                    type="button"
                    onClick={onStart}
                    disabled={isSubmitting || !remoteTargetReady}
                    className="w-full h-10 btn-level-1 rounded-lg flex items-center justify-center gap-2 text-[13px] font-medium"
                >
                    {isSubmitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-3.5 h-3.5 fill-current" />}
                    {runButtonLabel}
                </button>
                {!remoteTargetReady && (
                    <button
                        type="button"
                        onClick={() => navigate('/config/compute')}
                        className="mt-2 w-full text-center text-[10px] font-medium text-amber-500 hover:underline"
                    >
                        Configure and check this target before submission
                    </button>
                )}
                <button
                    type="button"
                    onClick={onStop}
                    disabled={!running}
                    className="w-full h-9 mt-2 btn-level-3-destructive rounded-lg text-[12px] font-medium flex items-center justify-center gap-2"
                >
                    <Square className="w-3 h-3" />
                    Stop Active Run
                </button>
            </div>
        </aside>
    );
};

export default ControlPanel;
