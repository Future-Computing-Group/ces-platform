import { useEffect, useState } from 'react';
import { Link, Navigate, useParams } from 'react-router-dom';
import { ArrowLeft, ArrowRight, Check } from 'lucide-react';
import type { SharedConfig } from '../../App';
import type { EvidenceState } from '../../scenario/submission';
import TopologyConfig from '../TopologyConfig';
import { EconomicsStep, PlacementStep, ReviewStep, WorkloadStep } from './ScenarioSteps';
import {
    DEFAULT_SCENARIO_STEP,
    SCENARIO_STEPS,
    isScenarioStep,
    scenarioStepPath,
    type ScenarioStepId,
} from './steps';

interface ScenarioWorkspaceProps {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
    evidenceState: EvidenceState;
    onVerify: () => Promise<unknown>;
    onStart: () => void;
    isSubmitting: boolean;
}

const VISITED_KEY = 'ces-scenario-visited-steps';

function loadVisited(): ScenarioStepId[] {
    try {
        const raw = window.sessionStorage.getItem(VISITED_KEY);
        const parsed: unknown = raw ? JSON.parse(raw) : [];
        return Array.isArray(parsed) ? parsed.filter((v): v is ScenarioStepId => isScenarioStep(v)) : [];
    } catch {
        return [];
    }
}

function saveVisited(steps: ScenarioStepId[]) {
    try {
        window.sessionStorage.setItem(VISITED_KEY, JSON.stringify(steps));
    } catch {
        /* Storage can be unavailable (private mode); progress marks are cosmetic. */
    }
}

function stepStatus(
    id: ScenarioStepId,
    current: ScenarioStepId,
    visited: ScenarioStepId[],
    evidence: EvidenceState,
): { text: string; done: boolean } {
    if (id === 'review') {
        if (evidence.status === 'valid') return { text: 'Verified', done: true };
        if (evidence.status === 'invalid') return { text: 'Needs changes', done: false };
        if (evidence.status === 'checking') return { text: 'Verifying…', done: false };
        return { text: id === current ? 'Editing' : 'Not verified', done: false };
    }
    if (id === current) return { text: 'Editing', done: false };
    if (visited.includes(id)) return { text: 'Reviewed', done: true };
    return { text: 'Defaults', done: false };
}

const ScenarioWorkspace = ({
    sharedConfig,
    setSharedConfig,
    evidenceState,
    onVerify,
    onStart,
    isSubmitting,
}: ScenarioWorkspaceProps) => {
    const { step } = useParams<{ step?: string }>();
    const [visited, setVisited] = useState<ScenarioStepId[]>(() => loadVisited());
    const current = isScenarioStep(step) ? step : null;

    useEffect(() => {
        if (!current) return;
        setVisited(prev => {
            if (prev.includes(current)) return prev;
            const next = [...prev, current];
            saveVisited(next);
            return next;
        });
    }, [current]);

    if (!current) {
        return <Navigate to={scenarioStepPath(DEFAULT_SCENARIO_STEP)} replace />;
    }

    const index = SCENARIO_STEPS.findIndex(s => s.id === current);
    const previous = SCENARIO_STEPS[index - 1];
    const next = SCENARIO_STEPS[index + 1];
    const stepProps = { sharedConfig, setSharedConfig };

    return (
        <div className="w-full max-w-[1400px] mx-auto flex flex-col gap-6">
            <header>
                <h1 className="page-title">Configure scenario</h1>
                <p className="page-subtitle">
                    Five steps from infrastructure to a verified run. Every step starts from working defaults.
                </p>
            </header>

            <nav aria-label="Setup steps">
                <ol className="stepper">
                    {SCENARIO_STEPS.map((s, i) => {
                        const status = stepStatus(s.id, current, visited, evidenceState);
                        const isCurrent = s.id === current;
                        return (
                            <li key={s.id}>
                                <Link
                                    to={scenarioStepPath(s.id)}
                                    className="stepper-link"
                                    aria-current={isCurrent ? 'step' : undefined}
                                >
                                    <span className={`stepper-index ${status.done && !isCurrent ? 'stepper-index-done' : ''}`}>
                                        {status.done && !isCurrent
                                            ? <Check className="w-3.5 h-3.5" strokeWidth={3} aria-label="done" />
                                            : i + 1}
                                    </span>
                                    <span className="flex flex-col">
                                        <span className="stepper-label">{s.label}</span>
                                        <span className="stepper-status">{status.text}</span>
                                    </span>
                                </Link>
                            </li>
                        );
                    })}
                </ol>
            </nav>

            <div key={current} className="page-transition">
                {current === 'infrastructure' && <TopologyConfig {...stepProps} />}
                {current === 'workload' && <WorkloadStep {...stepProps} />}
                {current === 'placement' && <PlacementStep {...stepProps} />}
                {current === 'economics' && <EconomicsStep {...stepProps} />}
                {current === 'review' && (
                    <ReviewStep
                        sharedConfig={sharedConfig}
                        evidenceState={evidenceState}
                        onVerify={onVerify}
                        onStart={onStart}
                        isSubmitting={isSubmitting}
                    />
                )}
            </div>

            <div className="step-footer">
                {previous ? (
                    <Link
                        to={scenarioStepPath(previous.id)}
                        className="btn-level-2 inline-flex items-center gap-2 min-h-[46px] px-5 rounded-[var(--radius)] text-[14px] no-underline"
                    >
                        <ArrowLeft className="w-4 h-4" aria-hidden="true" />
                        {previous.label}
                    </Link>
                ) : (
                    <span className="text-[13px] text-[var(--ink4)]">Changes are kept as you move between steps.</span>
                )}
                {next && (
                    <Link
                        to={scenarioStepPath(next.id)}
                        className="inline-flex items-center gap-2 min-h-[46px] px-5 rounded-[var(--radius)] text-[14px] font-semibold no-underline bg-[var(--selected-bg)] text-[var(--selected-ink)] hover:opacity-90"
                    >
                        Next: {next.nextLabel}
                        <ArrowRight className="w-4 h-4" aria-hidden="true" />
                    </Link>
                )}
            </div>
        </div>
    );
};

export default ScenarioWorkspace;
