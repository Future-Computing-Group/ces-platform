import axios from 'axios';
import { useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react';
import { CheckCircle2, FileJson, FlaskConical, LockKeyhole, ShieldAlert } from 'lucide-react';
import { Link } from 'react-router-dom';

import { BACKEND_URL } from '../config';

interface WorkflowInput {
    key: string;
    flag: string;
    label: string;
    kind: 'path' | 'output_path' | 'secret_path' | 'url' | 'executable' | 'positive_integer' | 'boolean';
    required: boolean;
    help: string;
    default: string;
}

interface WorkflowRunner {
    script: string;
    note: string;
    inputs: WorkflowInput[];
}

interface ProtocolSummary {
    id: string;
    filename: string;
    schema: string;
    version: string;
    sha256: string;
    state: string;
    claim_boundary: string;
    dimensions: Array<{ label: string; value: string | number }>;
    runner: WorkflowRunner | null;
    registered?: boolean;
    document?: Record<string, unknown>;
}

interface WorkflowPlan {
    schema: string;
    valid: boolean;
    issues: Array<{ field: string; message: string }>;
    protocol: Pick<ProtocolSummary, 'id' | 'schema' | 'version' | 'sha256' | 'state' | 'claim_boundary'>;
    runner: string;
    display_argv: string[];
    launch_supported: boolean;
    launch_note: string;
}

function errorMessage(error: unknown): string {
    if (axios.isAxiosError(error)) {
        if (error.response?.status === 404) {
            return 'The active CES backend was started before the Scientific Workflows API was installed. Finish active runs, restart CES, and then retry this page. No running experiment was interrupted.';
        }
        return String(error.response?.data?.detail || error.message);
    }
    return error instanceof Error ? error.message : 'Scientific workflow request failed.';
}

function stateLabel(state: string): string {
    if (state === 'frozen') return 'Frozen protocol';
    if (state === 'development') return 'Development only';
    if (state === 'registered') return 'Registered';
    return 'Legacy contract';
}

export default function ScientificWorkflow() {
    const [protocols, setProtocols] = useState<ProtocolSummary[]>([]);
    const [selectedId, setSelectedId] = useState('');
    const [imported, setImported] = useState<ProtocolSummary | null>(null);
    const [inputs, setInputs] = useState<Record<string, string | boolean>>({});
    const [plan, setPlan] = useState<WorkflowPlan | null>(null);
    const [loading, setLoading] = useState(true);
    const [planning, setPlanning] = useState(false);
    const [message, setMessage] = useState('');
    const fileRef = useRef<HTMLInputElement>(null);

    const selected = useMemo(
        () => imported || protocols.find(protocol => protocol.id === selectedId) || null,
        [imported, protocols, selectedId],
    );

    useEffect(() => {
        let active = true;
        axios.get(`${BACKEND_URL}/api/scientific-workflows/protocols`)
            .then(response => {
                if (!active) return;
                const values = response.data?.data?.protocols || [];
                setProtocols(values);
                const firstRunnable = values.find((value: ProtocolSummary) => value.runner) || values[0];
                setSelectedId(firstRunnable?.id || '');
            })
            .catch(error => active && setMessage(errorMessage(error)))
            .finally(() => active && setLoading(false));
        return () => { active = false; };
    }, []);

    useEffect(() => {
        setPlan(null);
        setMessage('');
        const defaults: Record<string, string | boolean> = {};
        selected?.runner?.inputs.forEach(input => {
            defaults[input.key] = input.kind === 'boolean' ? false : input.default;
        });
        setInputs(defaults);
    }, [selected]);

    const selectProtocol = (id: string) => {
        setImported(null);
        setSelectedId(id);
    };

    const importProtocol = async (event: ChangeEvent<HTMLInputElement>) => {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (!file) return;
        try {
            const document = JSON.parse(await file.text());
            const response = await axios.post(`${BACKEND_URL}/api/scientific-workflows/inspect`, { document });
            setImported({
                ...response.data.data,
                id: `imported:${file.name}`,
                filename: file.name,
                registered: false,
            });
        } catch (error) {
            setMessage(error instanceof SyntaxError ? 'The imported protocol is not valid JSON.' : errorMessage(error));
        }
    };

    const validatePlan = async () => {
        if (!selected?.runner || selected.registered === false) return;
        setPlanning(true);
        setMessage('');
        setPlan(null);
        try {
            const response = await axios.post(`${BACKEND_URL}/api/scientific-workflows/plan`, {
                protocol_id: selected.id,
                expected_sha256: selected.sha256,
                inputs,
            });
            setPlan(response.data.data);
        } catch (error) {
            setMessage(errorMessage(error));
        } finally {
            setPlanning(false);
        }
    };

    const exportPlan = () => {
        if (!plan?.valid) return;
        const blob = new Blob([`${JSON.stringify({ ...plan, operationalInputs: inputs }, null, 2)}\n`], {
            type: 'application/json',
        });
        const href = URL.createObjectURL(blob);
        const anchor = document.createElement('a');
        anchor.href = href;
        anchor.download = `${selected?.id || 'scientific-workflow'}-plan.json`;
        anchor.click();
        URL.revokeObjectURL(href);
    };

    if (loading) {
        return <div className="p-8 text-sm text-[var(--ink3)]">Loading registered scientific protocols…</div>;
    }

    return (
        <div className="p-5 md:p-7 max-w-[1500px] mx-auto space-y-5">
            <header className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-4">
                <div>
                    <div className="flex items-center gap-2 text-[var(--accent-strong)] mb-2">
                        <FlaskConical className="w-4 h-4" />
                        <span className="section-label">Protocol-controlled execution</span>
                    </div>
                    <h1 className="text-2xl font-semibold text-[var(--ink)]">Scientific workflows</h1>
                    <p className="text-sm text-[var(--ink2)] mt-2 max-w-3xl leading-6">
                        Select a repository protocol or inspect an external one. Scientific parameters remain locked;
                        this page only collects operational paths and endpoints accepted by the existing runner.
                    </p>
                </div>
                <div className="flex gap-2">
                    <input ref={fileRef} className="hidden" type="file" accept="application/json,.json" onChange={importProtocol} />
                    <button type="button" className="btn-level-2 px-3 py-2 rounded-md text-xs"
                        onClick={() => fileRef.current?.click()}>
                        Inspect protocol file
                    </button>
                    <Link to="/config/compute" className="btn-level-2 px-3 py-2 rounded-md text-xs">
                        Execution targets
                    </Link>
                </div>
            </header>

            {message && <div role="alert" className="border border-[color-mix(in_srgb,var(--red)_35%,transparent)] bg-[var(--red-bg)] text-[var(--red)] rounded-md p-3 text-xs leading-5">{message}</div>}

            <div className="grid grid-cols-1 xl:grid-cols-[330px_minmax(0,1fr)] gap-5 items-start">
                <section className="premium-card !p-3" aria-label="Registered protocols">
                    <div className="section-label px-2 pt-1 pb-2">Repository protocols</div>
                    <div className="space-y-1 max-h-[68vh] overflow-y-auto pr-1">
                        {protocols.map(protocol => (
                            <button key={protocol.id} type="button" onClick={() => selectProtocol(protocol.id)}
                                aria-pressed={!imported && selectedId === protocol.id}
                                className={`w-full text-left rounded-md border px-3 py-3 transition-colors ${!imported && selectedId === protocol.id
                                    ? 'border-[var(--accent-line)] bg-[var(--accent-soft)]'
                                    : 'border-transparent hover:border-[var(--line)] hover:bg-[var(--surface2)]'}`}>
                                <div className="text-xs font-semibold text-[var(--ink)] break-words">{protocol.filename}</div>
                                <div className="flex items-center gap-2 mt-1.5 text-[10px] text-[var(--ink3)]">
                                    <span>{stateLabel(protocol.state)}</span>
                                    <span>·</span>
                                    <span>{protocol.runner ? 'runner mapped' : 'inspect only'}</span>
                                </div>
                            </button>
                        ))}
                    </div>
                </section>

                {selected && (
                    <div className="space-y-5 min-w-0">
                        <section className="premium-card">
                            <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-4">
                                <div className="min-w-0">
                                    <div className="flex items-center gap-2">
                                        <LockKeyhole className="w-4 h-4 text-[var(--accent-strong)]" />
                                        <h2 className="text-base font-semibold text-[var(--ink)] break-words">{selected.filename}</h2>
                                    </div>
                                    <div className="font-mono text-[10px] text-[var(--ink3)] mt-2 break-all">{selected.schema}</div>
                                </div>
                                <span className={`text-[10px] font-semibold px-2 py-1 rounded border ${selected.state === 'development'
                                    ? 'text-[var(--warning-ink)] border-[color-mix(in_srgb,var(--warning)_40%,transparent)] bg-[var(--warning-bg)]'
                                    : 'text-[var(--accent-strong)] border-[var(--accent-line)] bg-[var(--accent-soft)]'}`}>
                                    {stateLabel(selected.state)}
                                </span>
                            </div>
                            <div className="mt-4 grid grid-cols-1 md:grid-cols-[180px_1fr] gap-2 text-xs">
                                <div className="text-[var(--ink3)]">Protocol SHA-256</div>
                                <div className="font-mono text-[10px] text-[var(--ink)] break-all">{selected.sha256}</div>
                                <div className="text-[var(--ink3)]">Claim boundary</div>
                                <div className="text-[var(--ink2)] leading-5">{selected.claim_boundary}</div>
                            </div>
                            {selected.dimensions.length > 0 && (
                                <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 mt-4">
                                    {selected.dimensions.map(dimension => (
                                        <div className="field-panel px-3 py-2" key={dimension.label}>
                                            <div className="text-[9px] uppercase tracking-wide text-[var(--ink3)]">{dimension.label}</div>
                                            <div className="font-mono text-sm text-[var(--ink)] mt-1">{dimension.value}</div>
                                        </div>
                                    ))}
                                </div>
                            )}
                        </section>

                        <section className="premium-card">
                            <div className="flex items-start justify-between gap-3 mb-4">
                                <div>
                                    <h2 className="text-sm font-semibold text-[var(--ink)]">Operational inputs</h2>
                                    <p className="text-xs text-[var(--ink3)] mt-1">
                                        These values locate evidence and infrastructure. They do not amend the selected protocol.
                                    </p>
                                </div>
                                {selected.runner && <code className="text-[10px] text-[var(--accent-strong)]">{selected.runner.script}</code>}
                            </div>

                            {!selected.runner ? (
                                <div className="flex gap-3 border border-[color-mix(in_srgb,var(--warning)_40%,transparent)] bg-[var(--warning-bg)] rounded-md p-4">
                                    <ShieldAlert className="w-4 h-4 text-[var(--warning-ink)] shrink-0 mt-0.5" />
                                    <p className="text-xs text-[var(--ink2)] leading-5">
                                        This protocol can be inspected, but no currently compatible runner is registered. The GUI will not guess a command or silently map it to a newer experiment.
                                    </p>
                                </div>
                            ) : (
                                <>
                                    <p className="text-xs text-[var(--ink2)] mb-4">{selected.runner.note}</p>
                                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                                        {selected.runner.inputs.map(input => (
                                            input.kind === 'boolean' ? (
                                                <label key={input.key} className="field-panel px-3 py-3 flex items-start gap-2 text-xs text-[var(--ink2)]">
                                                    <input type="checkbox" className="mt-0.5"
                                                        checked={inputs[input.key] === true}
                                                        onChange={event => setInputs(previous => ({ ...previous, [input.key]: event.target.checked }))} />
                                                    <span><strong className="text-[var(--ink)]">{input.label}</strong><br />{input.help}</span>
                                                </label>
                                            ) : (
                                                <label key={input.key} className="text-[11px] text-[var(--ink3)]">
                                                    {input.label}{input.required && <span className="text-[var(--red)]"> *</span>}
                                                    <input className="field-input mt-1 w-full" type={input.kind === 'positive_integer' ? 'number' : 'text'}
                                                        min={input.kind === 'positive_integer' ? 1 : undefined}
                                                        autoComplete="off"
                                                        value={String(inputs[input.key] ?? '')}
                                                        onChange={event => setInputs(previous => ({ ...previous, [input.key]: event.target.value }))} />
                                                    <span className="block mt-1 leading-4">{input.help}</span>
                                                </label>
                                            )
                                        ))}
                                    </div>
                                    <div className="mt-5 flex flex-wrap gap-2">
                                        <button type="button" className="btn-level-1 px-4 py-2 rounded-md text-xs"
                                            disabled={planning} onClick={validatePlan}>
                                            {planning ? 'Validating…' : 'Validate workflow plan'}
                                        </button>
                                        {plan?.valid && (
                                            <button type="button" className="btn-level-2 px-4 py-2 rounded-md text-xs" onClick={exportPlan}>
                                                Export plan
                                            </button>
                                        )}
                                    </div>
                                </>
                            )}
                        </section>

                        {plan && (
                            <section className="premium-card" aria-live="polite">
                                <div className="flex items-center gap-2 mb-3">
                                    {plan.valid
                                        ? <CheckCircle2 className="w-4 h-4 text-[var(--success-ink)]" />
                                        : <ShieldAlert className="w-4 h-4 text-[var(--warning-ink)]" />}
                                    <h2 className="text-sm font-semibold text-[var(--ink)]">
                                        {plan.valid ? 'Workflow plan validated' : 'Workflow plan needs attention'}
                                    </h2>
                                </div>
                                {plan.issues.length > 0 && (
                                    <div className="space-y-1 mb-3">
                                        {plan.issues.map(issue => (
                                            <div className="text-xs text-[var(--warning-ink)]" key={`${issue.field}-${issue.message}`}>
                                                <strong>{issue.field}:</strong> {issue.message}
                                            </div>
                                        ))}
                                    </div>
                                )}
                                {plan.valid && (
                                    <div className="bg-[var(--bg)] border border-[var(--line)] rounded-md p-3 overflow-x-auto">
                                        <div className="flex items-center gap-2 text-[10px] text-[var(--ink3)] mb-2"><FileJson className="w-3 h-3" /> Argument-safe runner plan</div>
                                        <code className="text-[10px] text-[var(--ink2)] whitespace-pre-wrap break-all">
                                            {plan.display_argv.map(value => JSON.stringify(value)).join(' ')}
                                        </code>
                                    </div>
                                )}
                                <p className="text-[10px] text-[var(--ink3)] mt-3 leading-4">{plan.launch_note}</p>
                            </section>
                        )}
                    </div>
                )}
            </div>
        </div>
    );
}
