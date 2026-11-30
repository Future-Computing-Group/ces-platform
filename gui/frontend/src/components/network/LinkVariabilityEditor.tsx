import { useEffect, useMemo, useState } from 'react';

import type { LinkCalibrationSource, LinkVariability } from '../../App';

interface Props {
    value?: LinkVariability;
    inheritedValue?: LinkVariability;
    onChange: (value: LinkVariability | undefined) => void;
    correlationGroup: string;
    compact?: boolean;
}

const assumptionSource = (): LinkCalibrationSource => ({
    kind: 'ASSUMPTION',
    label: 'Pilot sensitivity trace',
    version: 'unvalidated-v1',
    uri: '',
    sha256: '',
    observationStart: '',
    observationEnd: '',
    method: '',
    sourceLocation: '',
    targetLocation: '',
});

const initialProfile = (correlationGroup: string): LinkVariability => ({
    mode: 'EMPIRICAL_TRACE',
    updateIntervalSeconds: 60,
    replayMode: 'HOLD_LAST',
    offsetStrategy: 'SEEDED',
    fixedOffset: 0,
    correlationGroup,
    latencySamplesSeconds: [0.005, 0.008, 0.012],
    bandwidthSamplesMbps: [1000, 750, 500],
    source: assumptionSource(),
});

const formatSamples = (profile?: LinkVariability) => profile
    ? profile.latencySamplesSeconds.map((latency, index) => (
        `${(latency * 1000).toFixed(6).replace(/0+$/, '').replace(/\.$/, '')},${profile.bandwidthSamplesMbps[index]}`
    )).join('\n')
    : '';

const percentile = (values: number[], fraction: number) => {
    if (!values.length) return 0;
    const sorted = [...values].sort((left, right) => left - right);
    return sorted[Math.min(sorted.length - 1, Math.floor((sorted.length - 1) * fraction))];
};

export default function LinkVariabilityEditor({ value, inheritedValue, onChange, correlationGroup, compact = false }: Props) {
    const [samples, setSamples] = useState(formatSamples(value));
    const [sampleError, setSampleError] = useState('');

    useEffect(() => setSamples(formatSamples(value)), [value]);

    const summary = useMemo(() => value ? {
        count: value.latencySamplesSeconds.length,
        p50Latency: percentile(value.latencySamplesSeconds, 0.5) * 1000,
        p95Latency: percentile(value.latencySamplesSeconds, 0.95) * 1000,
        p50Bandwidth: percentile(value.bandwidthSamplesMbps, 0.5),
    } : null, [value]);

    const update = (patch: Partial<LinkVariability>) => {
        if (value) onChange({ ...value, ...patch, realizedOffset: undefined });
    };
    const updateSource = (patch: Partial<LinkCalibrationSource>) => {
        if (value) update({ source: { ...value.source, ...patch } });
    };
    const commitSamples = () => {
        const rows = samples.split(/\r?\n/).map(row => row.trim()).filter(Boolean);
        const paired = rows.map((row, index) => {
            const parts = row.split(/[;,\s]+/).filter(Boolean).map(Number);
            if (parts.length !== 2 || !Number.isFinite(parts[0]) || parts[0] < 0
                || !Number.isFinite(parts[1]) || parts[1] <= 0) {
                throw new Error(`Row ${index + 1} must be latency_ms,bandwidth_mbps`);
            }
            return parts;
        });
        if (paired.length < 2) {
            setSampleError('At least two paired observations are required.');
            return;
        }
        setSampleError('');
        update({
            latencySamplesSeconds: paired.map(row => row[0] / 1000),
            bandwidthSamplesMbps: paired.map(row => row[1]),
            fixedOffset: Math.min(value?.fixedOffset ?? 0, paired.length - 1),
        });
    };
    const importCalibration = async (file?: File) => {
        if (!file) return;
        try {
            const document = JSON.parse(await file.text()) as Record<string, unknown>;
            const candidate = (document.variability ?? document) as LinkVariability;
            if (candidate.mode !== 'EMPIRICAL_TRACE'
                || !Number.isFinite(candidate.updateIntervalSeconds) || candidate.updateIntervalSeconds <= 0
                || !['HOLD_LAST', 'LOOP'].includes(candidate.replayMode)
                || !['FIXED', 'SEEDED'].includes(candidate.offsetStrategy)
                || !/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(candidate.correlationGroup)
                || !Array.isArray(candidate.latencySamplesSeconds)
                || !Array.isArray(candidate.bandwidthSamplesMbps)
                || candidate.latencySamplesSeconds.length < 2
                || candidate.latencySamplesSeconds.length !== candidate.bandwidthSamplesMbps.length
                || !Number.isInteger(candidate.fixedOffset) || candidate.fixedOffset < 0
                || candidate.fixedOffset >= candidate.latencySamplesSeconds.length
                || candidate.latencySamplesSeconds.some(item => !Number.isFinite(item) || item < 0)
                || candidate.bandwidthSamplesMbps.some(item => !Number.isFinite(item) || item <= 0)
                || !candidate.source || !candidate.source.kind
                || !candidate.source.label || !candidate.source.version) {
                throw new Error('Expected a CES empirical calibration profile with paired samples.');
            }
            const imported = { ...candidate, realizedOffset: undefined };
            setSamples(formatSamples(imported));
            setSampleError('');
            onChange(imported);
        } catch (error) {
            setSampleError(error instanceof Error ? error.message : 'Could not import calibration JSON.');
        }
    };

    const inheritedCount = inheritedValue?.latencySamplesSeconds.length ?? 0;

    return (
        <details className={`border-t border-[var(--line)] ${compact ? 'mt-3 pt-2' : 'mt-4 pt-3'}`}>
            <summary className="cursor-pointer text-[10px] font-semibold text-[var(--ink2)] select-none">
                Temporal variability · {value ? `${summary?.count} paired samples`
                    : inheritedValue ? `inherited · ${inheritedCount} paired samples` : 'constant'}
            </summary>
            <div className="mt-3 space-y-3">
                <label className="flex items-start gap-2 text-[10px] text-[var(--ink2)]">
                    <input type="checkbox" checked={Boolean(value)} className="mt-0.5"
                        onChange={event => onChange(event.target.checked
                            ? { ...(inheritedValue ?? initialProfile(correlationGroup)), realizedOffset: undefined }
                            : undefined)} />
                    <span>{inheritedValue && !value
                        ? 'Override the inherited global trace for this location.'
                        : 'Replay a paired empirical latency/throughput series instead of one constant.'}</span>
                </label>
                {inheritedValue && !value && <p className="text-[9px] text-[var(--ink3)]">
                    This location currently inherits the global profile and its correlation group.
                </p>}
                {value && <>
                    <label className="block text-[10px] text-[var(--ink3)]">Import calibration artifact
                        <input type="file" accept="application/json,.json" className="mt-1 block w-full text-[10px]"
                            onChange={event => void importCalibration(event.target.files?.[0])} />
                    </label>
                    <div className="grid grid-cols-2 gap-2">
                        <label className="text-[10px] text-[var(--ink3)]">Update interval (s)
                            <input className="field-input mt-1 w-full" type="number" min={0.001} step={1}
                                value={value.updateIntervalSeconds}
                                onChange={event => update({ updateIntervalSeconds: Math.max(0.001, Number(event.target.value)) })} />
                        </label>
                        <label className="text-[10px] text-[var(--ink3)]">End-of-trace rule
                            <select className="field-input mt-1 w-full" value={value.replayMode}
                                onChange={event => update({ replayMode: event.target.value as LinkVariability['replayMode'] })}>
                                <option value="HOLD_LAST">Hold final sample</option>
                                <option value="LOOP">Loop trace</option>
                            </select>
                        </label>
                        <label className="text-[10px] text-[var(--ink3)]">Start offset
                            <select className="field-input mt-1 w-full" value={value.offsetStrategy}
                                onChange={event => update({ offsetStrategy: event.target.value as LinkVariability['offsetStrategy'] })}>
                                <option value="SEEDED">Seeded</option>
                                <option value="FIXED">Fixed</option>
                            </select>
                        </label>
                        <label className="text-[10px] text-[var(--ink3)]">Correlation group
                            <input className="field-input mt-1 w-full" value={value.correlationGroup}
                                onChange={event => update({ correlationGroup: event.target.value.replace(/[^A-Za-z0-9_.:-]/g, '') || correlationGroup })} />
                        </label>
                    </div>
                    {value.offsetStrategy === 'FIXED' && <label className="text-[10px] text-[var(--ink3)] block">Fixed sample offset
                        <input className="field-input mt-1 w-full" type="number" min={0}
                            max={Math.max(0, value.latencySamplesSeconds.length - 1)} value={value.fixedOffset}
                            onChange={event => update({ fixedOffset: Math.max(0, Math.floor(Number(event.target.value))) })} />
                    </label>}
                    <label className="text-[10px] text-[var(--ink3)] block">Paired observations: latency ms, throughput Mbps
                        <textarea className="field-input mt-1 w-full min-h-24 font-mono" value={samples}
                            onChange={event => setSamples(event.target.value)} onBlur={commitSamples}
                            aria-invalid={Boolean(sampleError)} />
                    </label>
                    {sampleError && <p className="text-[10px] text-[var(--red)]">{sampleError}</p>}
                    {summary && <p className="text-[9px] font-mono text-[var(--ink3)]">
                        n={summary.count} · latency p50/p95={summary.p50Latency.toFixed(2)}/{summary.p95Latency.toFixed(2)} ms · throughput p50={summary.p50Bandwidth.toFixed(1)} Mbps
                    </p>}
                    <div className="grid grid-cols-2 gap-2">
                        <label className="text-[10px] text-[var(--ink3)]">Evidence class
                            <select className="field-input mt-1 w-full" value={value.source.kind}
                                onChange={event => updateSource({ kind: event.target.value as LinkCalibrationSource['kind'] })}>
                                <option value="ASSUMPTION">Pilot assumption</option>
                                <option value="MEASURED">Measured path</option>
                                <option value="PUBLIC_DATASET">Public dataset</option>
                            </select>
                        </label>
                        <label className="text-[10px] text-[var(--ink3)]">Dataset version
                            <input className="field-input mt-1 w-full" value={value.source.version}
                                onChange={event => updateSource({ version: event.target.value })} />
                        </label>
                    </div>
                    <label className="text-[10px] text-[var(--ink3)] block">Source label
                        <input className="field-input mt-1 w-full" value={value.source.label}
                            onChange={event => updateSource({ label: event.target.value })} />
                    </label>
                    {value.source.kind !== 'ASSUMPTION' && <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        {([
                            ['uri', 'Dataset URL / URI'], ['sha256', 'Raw-data SHA-256'],
                            ['observationStart', 'Observation start (ISO-8601)'],
                            ['observationEnd', 'Observation end (ISO-8601)'],
                            ['sourceLocation', 'Measurement source'], ['targetLocation', 'Measurement target'],
                        ] as const).map(([key, label]) => <label key={key} className="text-[10px] text-[var(--ink3)]">{label}
                            <input className="field-input mt-1 w-full font-mono" value={value.source[key]}
                                onChange={event => updateSource({ [key]: event.target.value })} />
                        </label>)}
                        <label className="text-[10px] text-[var(--ink3)] sm:col-span-2">Measurement method
                            <input className="field-input mt-1 w-full" value={value.source.method}
                                onChange={event => updateSource({ method: event.target.value })} />
                        </label>
                    </div>}
                    <p className="text-[9px] text-[var(--ink3)]">
                        Select measured/public evidence only after all provenance fields are complete. Pilot assumptions remain clearly marked and cannot pass the publication freeze gate.
                    </p>
                </>}
            </div>
        </details>
    );
}
