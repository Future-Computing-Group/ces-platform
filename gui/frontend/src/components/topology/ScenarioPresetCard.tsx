import { CheckCircle2, FlaskConical, Presentation, ShieldCheck } from 'lucide-react';
import { useState } from 'react';

import type { SharedConfig } from '../../App';
import {
    createSupervisorDemoConfig,
    SUPERVISOR_DEMO_PRESET,
} from '../../scenario/presets';

interface Props {
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

const demoFacts = [
    '1 simulated minute',
    '20 devices',
    '6 heterogeneous Edge servers',
    '2 symmetric providers',
    '2 paired Cloud regions',
    'carbon-first + deadline SLO',
] as const;

export default function ScenarioPresetCard({ setSharedConfig }: Props) {
    const [confirming, setConfirming] = useState(false);
    const [loaded, setLoaded] = useState(false);

    const loadPreset = () => {
        setSharedConfig(previous => createSupervisorDemoConfig(previous));
        setConfirming(false);
        setLoaded(true);
    };

    return (
        <section className="field-panel border-[var(--accent-line)] p-4" aria-labelledby="quick-start-heading">
            <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
                <div className="flex min-w-0 items-start gap-3">
                    <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-[var(--accent-line)] bg-[var(--accent-soft)] text-[var(--accent-strong)]">
                        <Presentation className="h-4 w-4" aria-hidden="true" />
                    </div>
                    <div className="min-w-0">
                        <div className="section-label mb-1">Quick start</div>
                        <h2 id="quick-start-heading" className="text-sm font-semibold text-[var(--ink)]">
                            {SUPERVISOR_DEMO_PRESET.name}
                        </h2>
                        <p className="mt-1 max-w-3xl text-[11px] leading-5 text-[var(--ink2)]">
                            {SUPERVISOR_DEMO_PRESET.description} It loads a local one-minute pilot that is safe to inspect, verify, export, and optionally run.
                        </p>
                        <div className="mt-2 flex flex-wrap gap-1.5" aria-label="Supervisor demo contents">
                            {demoFacts.map(fact => (
                                <span key={fact} className="soft-chip text-[9px]">{fact}</span>
                            ))}
                        </div>
                    </div>
                </div>

                {!confirming && (
                    <button
                        type="button"
                        onClick={() => setConfirming(true)}
                        className="btn-level-1 flex min-h-10 shrink-0 items-center justify-center gap-2 rounded-md px-4 text-xs font-semibold"
                    >
                        <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />
                        Load demo
                    </button>
                )}
            </div>

            {confirming && (
                <div
                    role="alertdialog"
                    aria-modal="false"
                    aria-labelledby="load-demo-confirmation-heading"
                    aria-describedby="load-demo-confirmation-description"
                    className="mt-4 flex flex-col gap-3 rounded-md border border-[var(--line)] bg-[var(--surface)] p-3 sm:flex-row sm:items-center sm:justify-between"
                >
                    <div className="flex items-start gap-2">
                        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent-strong)]" aria-hidden="true" />
                        <div>
                            <h3 id="load-demo-confirmation-heading" className="text-xs font-semibold text-[var(--ink)]">
                                Replace the current scenario?
                            </h3>
                            <p id="load-demo-confirmation-description" className="mt-1 text-[10px] leading-4 text-[var(--ink2)]">
                                Scientific scenario and run values will be replaced. Local compute-target definitions and readiness checks are retained, and the local target is selected.
                            </p>
                        </div>
                    </div>
                    <div className="flex shrink-0 gap-2">
                        <button type="button" onClick={() => setConfirming(false)} className="btn-level-3 rounded-md px-3 py-2 text-[11px] font-semibold">
                            Keep current
                        </button>
                        <button type="button" onClick={loadPreset} className="btn-level-1 rounded-md px-3 py-2 text-[11px] font-semibold">
                            Replace with demo
                        </button>
                    </div>
                </div>
            )}

            {loaded && !confirming && (
                <div className="mt-3 flex items-start gap-2 text-[10px] leading-4 text-[var(--accent-strong)]" role="status">
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>
                        Demo loaded. Review the continuum map, provider factors and SLOs, then use Verify to inspect the exact resolved configuration before running.
                    </span>
                </div>
            )}
        </section>
    );
}
