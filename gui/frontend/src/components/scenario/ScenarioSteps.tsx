import { Link } from 'react-router-dom';
import { CheckCircle2, FileWarning, Loader2, Pencil, Play } from 'lucide-react';
import type { SharedConfig } from '../../App';
import type { EvidenceState } from '../../scenario/submission';
import ApplicationsConfig from '../ApplicationsConfig';
import NetworkDeviceConfig from '../NetworkDeviceConfig';
import PricingConfigPage from '../PricingConfigPage';
import ArchitectureConfig from '../topology/ArchitectureConfig';
import ProviderConfig from '../topology/ProviderConfig';
import LoadPatternCard from './LoadPatternCard';
import { scenarioStepPath, type ScenarioStepId } from './steps';
import {
    DECISION_POLICY_LABELS,
    LOAD_PATTERN_LABELS,
    ORCHESTRATION_LABELS,
    serverTotal,
} from './summary';

export interface StepProps {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

/** Step 2: what the devices ask for, and how often. */
export function WorkloadStep({ sharedConfig, setSharedConfig }: StepProps) {
    return (
        <div className="flex flex-col gap-5">
            <ApplicationsConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} embedded />
            <div className="grid grid-cols-1 2xl:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] gap-5 items-start">
                <LoadPatternCard sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
                <NetworkDeviceConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} embedded sections={['devices']} />
            </div>
        </div>
    );
}

/** Step 3: who decides, what they optimise, and which limits apply. */
export function PlacementStep({ sharedConfig, setSharedConfig }: StepProps) {
    return (
        <div className="flex flex-col gap-5">
            <section className="premium-card" aria-label="Control">
                <ArchitectureConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} sections={['control']} />
            </section>
            <section className="premium-card" aria-label="Placement objective">
                <ArchitectureConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} sections={['objective']} />
            </section>
            <section className="premium-card" aria-label="Service-level objectives">
                <ArchitectureConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} sections={['slo']} />
            </section>
            {sharedConfig.orchestration === 'EDGE_AND_CLOUD' && (
                <section className="premium-card" aria-label="Cloud compute tier">
                    <ArchitectureConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} sections={['cloud']} />
                </section>
            )}
        </div>
    );
}

/** Step 4: prices, providers, costs and emissions. */
export function EconomicsStep({ sharedConfig, setSharedConfig }: StepProps) {
    return (
        <div className="flex flex-col gap-5">
            <PricingConfigPage sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} embedded />
            <section id="scenario-providers" className="premium-card" aria-labelledby="provider-market-heading">
                <h2 id="provider-market-heading" className="card-title mb-3">Provider market</h2>
                <ProviderConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} />
            </section>
            <section className="premium-card" aria-label="Provider economics">
                <ArchitectureConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} sections={['economics']} />
            </section>
            <section className="premium-card" aria-label="Operational carbon">
                <ArchitectureConfig sharedConfig={sharedConfig} setSharedConfig={setSharedConfig} sections={['carbon']} />
            </section>
        </div>
    );
}

interface ReviewStepProps {
    sharedConfig: SharedConfig;
    evidenceState: EvidenceState;
    onVerify: () => Promise<unknown>;
    onStart: () => void;
    isSubmitting: boolean;
}

interface ReviewGroup {
    step: ScenarioStepId;
    title: string;
    rows: Array<[string, string]>;
}

function reviewGroups(config: SharedConfig): ReviewGroup[] {
    const classes = config.heteroConfigs ? Object.keys(config.heteroConfigs).length : 1;
    const apps = config.applications.length;
    const slo = config.sloConfig;
    return [
        {
            step: 'infrastructure',
            title: 'Infrastructure',
            rows: [
                ['Edge servers', `${serverTotal(config)} in ${classes === 1 ? '1 class' : `${classes} classes`}`],
                ['Cloud regions', String(config.placement.cloudRegions.length)],
                ['Map', `${config.mapWidth} × ${config.mapLength} m`],
                ['Network', `${config.linkStrategy === 'tree' ? 'Spanning tree' : 'Distance mesh'} · ${config.placementStrategy === 'degree' ? 'degree-based' : 'random'} placement`],
            ],
        },
        {
            step: 'workload',
            title: 'Workload',
            rows: [
                ['Applications', `${apps} ${apps === 1 ? 'application' : 'applications'}`],
                ['Devices', String(config.deviceCount)],
                ['Offered load', config.workloadCalibration.mode === 'TARGET_EDGE_UTILIZATION'
                    ? `${Math.round(config.workloadCalibration.targetEdgeUtilization * 100)}% of Edge capacity`
                    : 'Explicit application rates'],
                ['Load pattern', LOAD_PATTERN_LABELS[config.loadPattern] ?? config.loadPattern],
            ],
        },
        {
            step: 'placement',
            title: 'Placement & SLOs',
            rows: [
                ['Control', config.providerMode ? 'Two providers' : config.controlArchitecture],
                ['Destinations', ORCHESTRATION_LABELS[config.orchestration] ?? config.orchestration],
                ['Objective', DECISION_POLICY_LABELS[config.decisionConfig.policy] ?? config.decisionConfig.policy],
                ['Deadline check', slo.enforceDeadline ? `On · margin ${slo.completionSafetyMargin}` : 'Off'],
                ['Success target', `${(slo.minSuccessRate * 100).toFixed(1).replace(/\.0$/, '')}%`],
            ],
        },
        {
            step: 'economics',
            title: 'Economics & carbon',
            rows: [
                ['Pricing', config.providerMode ? 'Per provider' : config.pricingModel],
                ['Electricity', `${config.economicsConfig.electricityPricePerKWh} ${config.economicsConfig.currencyCode}/kWh · PUE ${config.economicsConfig.powerUsageEffectiveness}`],
                ['Carbon accounting', config.carbonConfig.enabled ? 'On' : 'Off'],
            ],
        },
    ];
}

/** Step 5: everything on one page, then verify and run. */
export function ReviewStep({ sharedConfig, evidenceState, onVerify, onStart, isSubmitting }: ReviewStepProps) {
    const groups = reviewGroups(sharedConfig);
    return (
        <div className="flex flex-col gap-5">
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
                {groups.map(group => (
                    <section key={group.step} className="premium-card" aria-labelledby={`review-${group.step}`}>
                        <div className="flex items-center justify-between gap-3 mb-3">
                            <h2 id={`review-${group.step}`} className="card-title">{group.title}</h2>
                            <Link
                                to={scenarioStepPath(group.step)}
                                className="btn-level-2 inline-flex items-center gap-1.5 min-h-[36px] px-3 rounded-[var(--radius)] text-[13px] no-underline"
                                aria-label={`Edit ${group.title}`}
                            >
                                <Pencil className="w-3.5 h-3.5" aria-hidden="true" />
                                Edit
                            </Link>
                        </div>
                        <dl className="m-0 grid grid-cols-[minmax(0,0.9fr)_minmax(0,1.4fr)] gap-x-4 gap-y-2 text-[14px]">
                            {group.rows.map(([label, value]) => (
                                <div key={label} className="contents">
                                    <dt className="text-[var(--ink4)]">{label}</dt>
                                    <dd className="m-0 font-semibold text-[var(--ink)]">{value}</dd>
                                </div>
                            ))}
                        </dl>
                    </section>
                ))}
            </div>

            <section className="premium-card flex flex-wrap items-center justify-between gap-4" aria-labelledby="review-verify-heading">
                <div className="flex items-start gap-3 min-w-0">
                    {evidenceState.status === 'valid'
                        ? <CheckCircle2 className="w-5 h-5 mt-0.5 text-[var(--success)] shrink-0" aria-hidden="true" />
                        : evidenceState.status === 'checking'
                            ? <Loader2 className="w-5 h-5 mt-0.5 animate-spin text-[var(--ink3)] shrink-0" aria-hidden="true" />
                            : <FileWarning className="w-5 h-5 mt-0.5 text-[var(--warning)] shrink-0" aria-hidden="true" />}
                    <div className="min-w-0">
                        <h2 id="review-verify-heading" className="card-title">
                            {evidenceState.status === 'valid' ? 'Configuration verified'
                                : evidenceState.status === 'invalid' ? 'Configuration has problems'
                                    : evidenceState.status === 'checking' ? 'Verifying…' : 'Not verified yet'}
                        </h2>
                        <p className="card-subtitle break-words">
                            {evidenceState.status === 'valid'
                                ? `${evidenceState.evidence.nodeCount} nodes · ${evidenceState.evidence.linkCount} links · SHA-256 ${evidenceState.evidence.configSha256.slice(0, 12)}…`
                                : evidenceState.status === 'invalid'
                                    ? evidenceState.message
                                    : 'Verification resolves the exact configuration the simulator will run. It also runs before every submission.'}
                        </p>
                    </div>
                </div>
                <div className="flex flex-wrap gap-2">
                    <button
                        type="button"
                        onClick={() => void onVerify().catch(() => undefined)}
                        disabled={evidenceState.status === 'checking'}
                        className="btn-level-2 min-h-[44px] px-4 rounded-[var(--radius)] text-[14px]"
                    >
                        Verify configuration
                    </button>
                    <button
                        type="button"
                        onClick={onStart}
                        disabled={isSubmitting}
                        className="btn-level-1 inline-flex items-center gap-2 min-h-[44px] px-5 rounded-[var(--radius)] text-[14px]"
                    >
                        {isSubmitting
                            ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                            : <Play className="w-4 h-4 fill-current" aria-hidden="true" />}
                        Review and run
                    </button>
                </div>
            </section>
        </div>
    );
}
