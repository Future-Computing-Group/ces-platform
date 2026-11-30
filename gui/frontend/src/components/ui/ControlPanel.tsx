import { useState, useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ExternalLink, Loader2, Play, Server, Square, X } from 'lucide-react';
import type { SharedConfig, ActiveJob, ResourceSpec, UserNotice } from '../../App';
import ResourceConfig from '../ResourceConfig';
import ConfigurationEvidencePanel from '../ConfigurationEvidencePanel';
import type { EvidenceState } from '../../scenario/submission';
import { executionEnvironment, executionEnvironmentLabel } from '../../computeTargets';
import { summarizeScenario } from '../scenario/summary';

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
    const elapsed = Math.max(0, Date.now() - new Date(startedAt).getTime());
    const hours = Math.floor(elapsed / 3600000);
    const minutes = Math.floor((elapsed % 3600000) / 60000);
    const seconds = Math.floor((elapsed % 60000) / 1000);
    if (hours > 0) return `${hours}h ${minutes}m`;
    if (minutes > 0) return `${minutes}m ${seconds}s`;
    return `${seconds}s`;
}

function calculateProgress(startedAt?: string, durationMinutes?: number): number {
    if (!startedAt || !durationMinutes) return 0;
    const elapsed = Date.now() - new Date(startedAt).getTime();
    return Math.min(100, Math.max(0, (elapsed / (durationMinutes * 60 * 1000)) * 100));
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
    const summary = summarizeScenario(sharedConfig);

    const parameterFields = [
        { label: 'Duration (min)', key: 'duration' as const },
        { label: 'Seed', key: 'seed' as const },
        { label: 'Iterations', key: 'iterations' as const },
        { label: 'Devices', key: 'deviceCount' as const },
    ];

    return (
        <aside
            id="run-controls"
            className="app-control-panel w-full md:w-[var(--rail-w)] border-l flex flex-col h-full shrink-0 z-20"
            aria-label="Run controls"
        >
            <div className="flex-1 overflow-y-auto no-scrollbar">
                {notice && (
                    <div
                        className={`run-notice run-notice-${notice.tone}`}
                        role={notice.tone === 'error' ? 'alert' : 'status'}
                        aria-live={notice.tone === 'error' ? 'assertive' : 'polite'}
                    >
                        <div>
                            <span>{notice.message}</span>
                            {notice.href && <Link to={notice.href} className="block mt-2 underline">View failure evidence</Link>}
                        </div>
                        <button type="button" onClick={onDismissNotice} aria-label="Dismiss notification">
                            <X className="w-4 h-4" aria-hidden="true" />
                        </button>
                    </div>
                )}

                <section className="rail-section" aria-labelledby="scenario-summary-heading">
                    <h2 id="scenario-summary-heading" className="rail-heading mb-3">Scenario summary</h2>
                    <dl className="summary-grid">
                        {summary.map(item => (
                            <div key={item.label}>
                                <dt>{item.label}</dt>
                                <dd>{item.value}</dd>
                            </div>
                        ))}
                    </dl>
                </section>

                <ConfigurationEvidencePanel state={evidenceState} onVerify={onVerify} />

                <section className="rail-section" aria-labelledby="run-settings-heading">
                    <h2 id="run-settings-heading" className="rail-heading mb-3">Run settings</h2>
                    <div className="grid grid-cols-2 gap-x-3 gap-y-3">
                        {parameterFields.map((p) => {
                            const inputId = `run-setting-${p.key}`;
                            return (
                                <div key={p.key} className="flex flex-col gap-1">
                                    <label htmlFor={inputId} className="text-[12px] text-[var(--ink3)]">{p.label}</label>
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
                    </div>
                    <div className="flex flex-col gap-1 mt-3">
                        <label htmlFor="run-setting-target" className="text-[12px] text-[var(--ink3)]">Target</label>
                        <select
                            id="run-setting-target"
                            value={sharedConfig.selectedTargetId}
                            onChange={(e) => setSharedConfig(prev => ({ ...prev, selectedTargetId: e.target.value }))}
                            className="field-input"
                        >
                            {(sharedConfig.computeTargets || []).map(t => (
                                <option key={t.id} value={t.id}>
                                    {t.name} — {executionEnvironmentLabel(t)}
                                </option>
                            ))}
                        </select>
                        <p className={`text-[12px] mt-1 ${remoteTargetReady ? 'text-[var(--ink4)]' : 'text-[var(--warning-ink)]'}`}>
                            {selectedEnvironment === 'local'
                                ? 'Local readiness is checked during verification.'
                                : selectedTargetCheck?.reachable
                                    ? 'Target ready.'
                                    : selectedTargetCheck ? 'Target unavailable. Check it again.' : 'Check this target before submitting.'}
                        </p>
                    </div>
                    <details className="mt-3 rounded-[var(--radius)] border border-[var(--line)] px-3">
                        <summary className="min-h-[40px] flex items-center text-[13px] font-semibold cursor-pointer text-[var(--ink2)]">
                            Container resources
                        </summary>
                        <div className="-mx-3">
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
                        </div>
                    </details>
                    <p className="text-[12px] leading-5 text-[var(--ink4)] mt-3 mb-0">
                        Each run is saved with its configuration, software version and seed.
                    </p>
                </section>

                <section className="rail-section border-b-0" aria-labelledby="active-run-heading">
                    <h2 id="active-run-heading" className="rail-heading mb-3">Active run</h2>
                    {activeCount > 0 && activeJob ? (
                        <button
                            type="button"
                            onClick={() => navigate(`/simulations/${activeJob.id}`)}
                            className="w-full text-left bg-[var(--surface2)] border border-[var(--line)] rounded-[var(--radius)] p-3 hover:border-[var(--line2)] transition-colors group"
                        >
                            <div className="flex justify-between items-center gap-2 mb-2">
                                <div className="text-[13px] font-semibold truncate">
                                    {activeJob.config?.topology || sharedConfig.controlArchitecture[0]}_{activeJob.config?.server_count || sharedConfig.serverCount} · seed {activeJob.config?.seed || sharedConfig.seed}
                                </div>
                                <span className="soft-chip">
                                    {activeJob.status === 'running' ? 'Running' : 'Queued'}
                                </span>
                            </div>
                            <div
                                className="h-1.5 bg-[var(--bg3)] rounded-full overflow-hidden mb-2"
                                role="progressbar"
                                aria-label="Active run progress estimate"
                                aria-valuemin={0}
                                aria-valuemax={100}
                                aria-valuenow={Math.round(progress)}
                            >
                                <div
                                    className="h-full bg-[var(--accent-deep)] transition-all duration-1000"
                                    style={{ width: `${Math.max(2, progress)}%` }}
                                />
                            </div>
                            <div className="flex justify-between text-[12px] text-[var(--ink3)]">
                                <span>{progress.toFixed(0)}% complete</span>
                                <span>{elapsedTime} elapsed</span>
                            </div>
                            {(activeJob.targetName || activeJob.config?.target_name) && (
                                <div className="mt-2 flex items-center gap-1.5 text-[12px] text-[var(--ink3)]">
                                    <Server className="w-3.5 h-3.5" aria-hidden="true" />
                                    <span className="truncate">{activeJob.targetName || activeJob.config?.target_name}</span>
                                </div>
                            )}
                            <div className="mt-1.5 flex items-center justify-between">
                                <div className="text-[11px] text-[var(--ink4)] font-mono truncate">
                                    {activeJob.id.substring(0, 12)}…
                                </div>
                                <ExternalLink className="w-3.5 h-3.5 text-[var(--ink4)] group-hover:text-[var(--accent)]" aria-hidden="true" />
                            </div>
                        </button>
                    ) : activeCount > 0 ? (
                        <div className="flex items-center gap-2 text-[13px] text-[var(--ink3)]">
                            <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                            Loading job details…
                        </div>
                    ) : (
                        <p className="text-[13px] text-[var(--ink4)] m-0">No active runs</p>
                    )}
                </section>
            </div>

            <div className="p-4 border-t border-[var(--line)] bg-[var(--surface)] flex flex-col gap-2">
                <button
                    type="button"
                    onClick={onStart}
                    disabled={isSubmitting || !remoteTargetReady}
                    className="w-full h-12 btn-level-1 rounded-[var(--radius)] flex items-center justify-center gap-2 text-[15px]"
                >
                    {isSubmitting
                        ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                        : <Play className="w-4 h-4 fill-current" aria-hidden="true" />}
                    {runButtonLabel}
                </button>
                {!remoteTargetReady && (
                    <button
                        type="button"
                        onClick={() => navigate('/config/compute')}
                        className="w-full min-h-[36px] text-center text-[12px] font-semibold text-[var(--warning-ink)] hover:underline"
                    >
                        Configure and check this target before submission
                    </button>
                )}
                {running && (
                    <button
                        type="button"
                        onClick={onStop}
                        className="w-full h-10 btn-level-3-destructive rounded-[var(--radius)] text-[13px] flex items-center justify-center gap-2"
                    >
                        <Square className="w-3.5 h-3.5" aria-hidden="true" />
                        Stop Active Run
                    </button>
                )}
            </div>
        </aside>
    );
};

export default ControlPanel;
