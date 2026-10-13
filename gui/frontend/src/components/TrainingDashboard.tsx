import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Activity, Clock, ExternalLink, Loader2, Search, Server, Smartphone, Tag, Timer, X, XCircle } from 'lucide-react';
import axios from 'axios';
import { BACKEND_URL } from '../config';

interface ActiveExperiment {
    id: string;
    status: string;
    pricingModel: string;
    createdAt?: string;
    startedAt?: string;
    config: Record<string, any>;
    metrics: {
        successRate: number;
        avgExecutionDelay: number;
        energyConsumption: number;
    };
    targetName?: string;
    containerRuntime?: string;
    remoteScheduler?: string;
    remoteJobId?: string;
    executionMode?: string;
    topology?: string;
    serverCount?: number | null;
    deviceCount?: number | null;
    experimentName?: string;
    campaignName?: string;
    batchId?: string;
}

interface FilterState {
    target: string;
    status: string;
    pricing: string;
    topology: string;
    search: string;
}

const DEFAULT_FILTERS: FilterState = {
    target: 'all',
    status: 'all',
    pricing: 'all',
    topology: 'all',
    search: '',
};

function formatDate(dateStr?: string): string {
    if (!dateStr) return '--';
    try {
        return new Date(dateStr).toLocaleString(undefined, {
            month: 'short',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit',
        });
    } catch {
        return '--';
    }
}

function elapsedFrom(startedAt?: string, nowMs?: number): string {
    if (!startedAt) return '--';
    const start = new Date(startedAt).getTime();
    if (Number.isNaN(start)) return '--';
    const now = nowMs ?? Date.now();
    const diff = Math.max(0, now - start);

    const hours = Math.floor(diff / 3600000);
    const minutes = Math.floor((diff % 3600000) / 60000);
    const seconds = Math.floor((diff % 60000) / 1000);

    if (hours > 0) return `${hours}h ${minutes}m`;
    if (minutes > 0) return `${minutes}m ${seconds}s`;
    return `${seconds}s`;
}

function isActiveStatus(status: string): boolean {
    const s = normalizeStatus(status).toLowerCase();
    return s === 'running' || s === 'queued';
}

function normalizeStatus(raw?: string): string {
    const normalized = String(raw || '').trim().toLowerCase();
    if (!normalized || normalized === 'unknown' || normalized === 'undefined' || normalized === 'null') {
        return 'queued';
    }
    return normalized;
}

function sanitizeLabel(value: unknown, fallback = 'N/A'): string {
    const normalized = String(value ?? '').trim();
    if (!normalized) return fallback;
    const lower = normalized.toLowerCase();
    if (lower === 'unknown' || lower === 'undefined' || lower === 'null') return fallback;
    return normalized;
}

function statusBadgeClass(status: string): string {
    const s = (status || '').toLowerCase();
    if (s === 'running') return 'bg-[var(--blue-bg)] text-[var(--accent-strong)] border-[var(--blue-line)]';
    if (s === 'queued') return 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border-[var(--accent-line)]';
    if (s === 'completed') return 'bg-[var(--accent-soft)] text-[var(--accent)] border-[var(--accent-line)]';
    if (s === 'failed') return 'bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/30';
    if (s === 'cancelled' || s === 'canceled') return 'bg-zinc-500/10 text-zinc-500 dark:text-zinc-400 border-zinc-500/20';
    return 'bg-[var(--surface2)] text-[var(--ink2)] border-[var(--line)]';
}

function targetBadgeClass(target: string): string {
    const t = (target || '').toLowerCase();
    if (t.includes('puhti')) return 'bg-purple-500/10 text-purple-700 dark:text-purple-300 border-purple-500/30';
    if (t.includes('mahti')) return 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/30';
    if (t.includes('local')) return 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/30';
    return 'bg-[var(--surface2)] text-[var(--ink2)] border-[var(--line)]';
}

function topologyLabel(code?: string): string {
    if (!code) return 'Topology N/A';
    const c = String(code).trim().toUpperCase();
    if (c === 'C') return 'Centralized';
    if (c === 'H') return 'Hybrid';
    if (c === 'D') return 'Decentralized';
    return c;
}

function shortTargetLabel(target?: string): string {
    const t = sanitizeLabel(target, 'LOCAL');
    if (t === 'N/A') return 'LOCAL';
    // strip common "eisim-" prefix for compact display
    return t.replace(/^eisim[-_]/i, '').toUpperCase();
}

export default function TrainingDashboard({ expIds, setRunning }: { expIds: string[]; setRunning?: (val: boolean) => void }) {
    const navigate = useNavigate();
    const expIdsRef = useRef<string[]>(expIds);
    const activeExpIdsRef = useRef<string[]>(expIds);
    const metadataMapRef = useRef<Record<string, any>>({});
    const pollIntervalRef = useRef<number | null>(null);

    const [metadataMap, setMetadataMap] = useState<Record<string, any>>({});
    const [activeExpIds, setActiveExpIds] = useState<string[]>(expIds);
    const [activeExperiments, setActiveExperiments] = useState<ActiveExperiment[]>([]);
    const [loading, setLoading] = useState(true);
    const [filters, setFilters] = useState<FilterState>(DEFAULT_FILTERS);
    const [nowTick, setNowTick] = useState<number>(Date.now());

    // Live ticker — re-renders elapsed counters every second without re-fetching data
    useEffect(() => {
        const id = window.setInterval(() => setNowTick(Date.now()), 1000);
        return () => clearInterval(id);
    }, []);

    useEffect(() => {
        activeExpIdsRef.current = activeExpIds;
    }, [activeExpIds]);

    useEffect(() => {
        metadataMapRef.current = metadataMap;
    }, [metadataMap]);

    const fetchMetadata = useCallback(async (id: string): Promise<any | null> => {
        try {
            const resp = await axios.get(`${BACKEND_URL}/api/queue/${id}`);
            return resp.data || null;
        } catch {
            return null;
        }
    }, []);

    const getInitialIds = useCallback(async (): Promise<{ ids: string[]; summaries: Record<string, any> }> => {
        if (expIdsRef.current.length > 0) return { ids: expIdsRef.current, summaries: {} };
        try {
            const resp = await axios.get(`${BACKEND_URL}/api/queue/active-status`);
            if (resp.data?.status === 'success' && Array.isArray(resp.data.data)) {
                const list = resp.data.data.filter((item: any) => isActiveStatus(item?.status));
                const ids = list.map((item: any) => String(item.id));
                // Seed a metadata-like summary so we have config-ish fields before per-job fetches arrive
                const summaries: Record<string, any> = {};
                for (const item of list) {
                    summaries[String(item.id)] = item;
                }
                return { ids, summaries };
            }
        } catch {
            // ignore
        }
        return { ids: [], summaries: {} };
    }, []);

    const fetchAllMetrics = useCallback(async (idsOverride?: string[]) => {
        const ids = idsOverride || (expIdsRef.current.length > 0 ? expIdsRef.current : activeExpIdsRef.current);
        if (ids.length === 0) {
            setActiveExpIds([]);
            setActiveExperiments([]);
            setLoading(false);
            if (setRunning) setRunning(false);
            return;
        }

        // Fetch and cache missing metadata
        const cachedMetadata = metadataMapRef.current;
        const missing = ids.filter(id => !cachedMetadata[id]);
        const fetchedMeta: Record<string, any> = {};
        if (missing.length > 0) {
            const rows = await Promise.all(missing.map(async id => [id, await fetchMetadata(id)] as const));
            rows.forEach(([id, meta]) => {
                if (meta) fetchedMeta[id] = meta;
            });
            if (Object.keys(fetchedMeta).length > 0) {
                const nextMetadata = { ...metadataMapRef.current, ...fetchedMeta };
                metadataMapRef.current = nextMetadata;
                setMetadataMap(nextMetadata);
            }
        }
        const mergedMeta = { ...cachedMetadata, ...fetchedMeta };

        try {
            const idsString = ids.join(',');
            const metricsResp = await axios.get(`${BACKEND_URL}/api/queue/batch-metrics?ids=${idsString}`);
            if (metricsResp.data?.status !== 'success') {
                setActiveExpIds([]);
                setActiveExperiments([]);
                setLoading(false);
                return;
            }

            const metricsData = metricsResp.data.data || {};

            const activeIds = Object.entries(metricsData)
                .filter(([, m]: [string, any]) => isActiveStatus(String(m?.status || '')))
                .map(([id]) => id);

            const activeList: ActiveExperiment[] = activeIds.map((id) => {
                const meta = mergedMeta[id] || {};
                const config = meta.config || {};
                const m = metricsData[id] || {};

                const targetName = sanitizeLabel(
                    m.targetName ?? config.target_name ?? (config.backend_target?.name) ?? (config.backend_target?.targetName) ?? meta.targetName,
                    'Local Machine'
                );

                return {
                    id,
                    status: normalizeStatus(String(m.status || meta.status || 'queued')),
                    pricingModel: sanitizeLabel(config.pricing_model || meta.pricingModel || m.pricingModel, 'N/A'),
                    createdAt: meta.created_at || meta.createdAt,
                    startedAt: meta.started_at || meta.startedAt,
                    config,
                    metrics: {
                        successRate: Number(m.successRate || 0),
                        avgExecutionDelay: Number(m.avgExecutionDelay || 0),
                        energyConsumption: Number(m.energyConsumption || 0),
                    },
                    targetName,
                    containerRuntime: m.containerRuntime || config.container_runtime,
                    remoteScheduler: m.remoteScheduler || config.remote_scheduler,
                    remoteJobId: m.remoteJobId || meta.remoteJobId,
                    executionMode: m.executionMode || config.execution_mode || config.mode,
                    topology: m.topology ?? config.topology,
                    serverCount: m.serverCount ?? config.server_count ?? null,
                    deviceCount: m.deviceCount ?? config.device_count ?? null,
                    experimentName: m.experimentName || config.experiment_name || config.experiment,
                    campaignName: m.campaignName || config.campaign_name,
                    batchId: m.batchId || config.batch_id || config.batchId,
                };
            });

            setActiveExpIds(activeIds);
            setActiveExperiments(activeList);

            if (setRunning) {
                const anyActive = activeIds.length > 0;
                setRunning(anyActive);
            }
        } catch {
            setActiveExpIds([]);
            setActiveExperiments([]);
        } finally {
            setLoading(false);
        }
    }, [fetchMetadata, setRunning]);

    useEffect(() => {
        expIdsRef.current = expIds;
        if (expIds.length > 0) {
            setActiveExpIds(expIds);
        }
    }, [expIds]);

    useEffect(() => {
        let mounted = true;

        const start = async () => {
            setLoading(true);
            const { ids: initialIds, summaries } = await getInitialIds();
            if (!mounted) return;

            expIdsRef.current = initialIds;
            setActiveExpIds(initialIds);

            // Seed the metadata cache with whatever the active-status response already gave us so
            // the first paint shows target/topology badges immediately, without waiting for per-job fetches.
            if (Object.keys(summaries).length > 0) {
                const seeded: Record<string, any> = {};
                for (const [id, s] of Object.entries(summaries)) {
                    seeded[id] = {
                        id,
                        status: s.status,
                        created_at: s.createdAt,
                        started_at: s.startedAt,
                        targetName: s.targetName,
                        remoteJobId: s.remoteJobId,
                        config: {
                            pricing_model: s.pricingModel,
                            topology: s.topology,
                            server_count: s.serverCount,
                            device_count: s.deviceCount,
                            target_name: s.targetName,
                            container_runtime: s.containerRuntime,
                            remote_scheduler: s.remoteScheduler,
                            execution_mode: s.executionMode,
                            experiment_name: s.experimentName,
                            campaign_name: s.campaignName,
                            batch_id: s.batchId,
                        },
                    };
                }
                metadataMapRef.current = { ...metadataMapRef.current, ...seeded };
                setMetadataMap(prev => ({ ...prev, ...seeded }));
            }

            await fetchAllMetrics(initialIds);

            if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
            pollIntervalRef.current = window.setInterval(() => {
                void fetchAllMetrics();
            }, 4000);
        };

        void start();

        return () => {
            mounted = false;
            if (pollIntervalRef.current) {
                clearInterval(pollIntervalRef.current);
                pollIntervalRef.current = null;
            }
        };
    }, [fetchAllMetrics, getInitialIds]);

    const handleCancel = async (id: string) => {
        try {
            await axios.post(`${BACKEND_URL}/api/queue/${id}/stop`);
            await fetchAllMetrics();
        } catch {
            // ignore
        }
    };

    // Build unique values for the filter dropdowns from current data
    const filterOptions = useMemo(() => {
        const targets = new Set<string>();
        const pricing = new Set<string>();
        const topologies = new Set<string>();
        for (const exp of activeExperiments) {
            if (exp.targetName) targets.add(exp.targetName);
            if (exp.pricingModel && exp.pricingModel !== 'N/A') pricing.add(exp.pricingModel);
            if (exp.topology) topologies.add(String(exp.topology));
        }
        return {
            targets: Array.from(targets).sort(),
            pricing: Array.from(pricing).sort(),
            topologies: Array.from(topologies).sort(),
        };
    }, [activeExperiments]);

    const filteredExperiments = useMemo(() => {
        const searchTerm = filters.search.trim().toLowerCase();
        return activeExperiments.filter((exp) => {
            if (filters.target !== 'all' && exp.targetName !== filters.target) return false;
            if (filters.status !== 'all' && exp.status.toLowerCase() !== filters.status) return false;
            if (filters.pricing !== 'all' && exp.pricingModel !== filters.pricing) return false;
            if (filters.topology !== 'all' && String(exp.topology || '') !== filters.topology) return false;
            if (searchTerm) {
                const hay = [
                    exp.id,
                    exp.pricingModel,
                    exp.targetName,
                    exp.remoteJobId,
                    exp.experimentName,
                    exp.campaignName,
                    exp.batchId,
                ]
                    .filter(Boolean)
                    .join(' ')
                    .toLowerCase();
                if (!hay.includes(searchTerm)) return false;
            }
            return true;
        });
    }, [activeExperiments, filters]);

    const totalCount = activeExperiments.length;
    const filteredCount = filteredExperiments.length;
    const filtersDirty = filters !== DEFAULT_FILTERS && (
        filters.target !== 'all' || filters.status !== 'all' || filters.pricing !== 'all' ||
        filters.topology !== 'all' || filters.search.trim().length > 0
    );

    const setFilter = <K extends keyof FilterState>(key: K, value: FilterState[K]) => {
        setFilters(prev => ({ ...prev, [key]: value }));
    };

    return (
        <div className="space-y-6 max-w-7xl mx-auto pb-20 px-4">
            <div className="flex flex-col md:flex-row md:items-end justify-between gap-6">
                <div>
                    <h1 className="text-3xl font-semibold text-[var(--ink)] tracking-tight flex items-center gap-3">
                        <Activity className="w-8 h-8 text-[var(--accent)]" />
                        Active Simulations
                    </h1>
                    <p className="text-sm text-[var(--ink2)] mt-1 max-w-2xl">
                        Live monitoring view for currently running or queued sessions with essential runtime metrics.
                    </p>
                </div>
                <div className="text-[11px] font-mono text-[#6b6862] dark:text-[#a3a3a3]" data-testid="active-count">
                    {filtersDirty
                        ? `${filteredCount} / ${totalCount} active session${totalCount === 1 ? '' : 's'}`
                        : `${totalCount} active session${totalCount === 1 ? '' : 's'}`}
                </div>
            </div>

            {/* Filter bar */}
            <div className="premium-card !p-3">
                <div className="flex flex-wrap items-center gap-3">
                    <div className="relative flex-1 min-w-[180px]">
                        <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-[#b0ada8]" />
                        <input
                            type="text"
                            value={filters.search}
                            onChange={(e) => setFilter('search', e.target.value)}
                            placeholder="Search id, target, experiment..."
                            aria-label="Search active simulations"
                            className="w-full pl-8 pr-3 py-1.5 text-[11px] rounded-md bg-[var(--surface2)] border border-[var(--line)] text-[var(--ink)] placeholder:text-[#b0ada8] focus:outline-none focus:border-[var(--accent-line)]"
                        />
                    </div>

                    <select
                        aria-label="Filter by backend target"
                        value={filters.target}
                        onChange={(e) => setFilter('target', e.target.value)}
                        className="text-[11px] py-1.5 px-2 rounded-md bg-[var(--surface2)] border border-[var(--line)] text-[var(--ink)] focus:outline-none focus:border-[var(--accent-line)]"
                    >
                        <option value="all">All Targets</option>
                        {filterOptions.targets.map(t => (
                            <option key={t} value={t}>{t}</option>
                        ))}
                    </select>

                    <select
                        aria-label="Filter by status"
                        value={filters.status}
                        onChange={(e) => setFilter('status', e.target.value)}
                        className="text-[11px] py-1.5 px-2 rounded-md bg-[var(--surface2)] border border-[var(--line)] text-[var(--ink)] focus:outline-none focus:border-[var(--accent-line)]"
                    >
                        <option value="all">All Statuses</option>
                        <option value="running">Running</option>
                        <option value="queued">Queued</option>
                    </select>

                    <select
                        aria-label="Filter by pricing model"
                        value={filters.pricing}
                        onChange={(e) => setFilter('pricing', e.target.value)}
                        className="text-[11px] py-1.5 px-2 rounded-md bg-[var(--surface2)] border border-[var(--line)] text-[var(--ink)] focus:outline-none focus:border-[var(--accent-line)]"
                    >
                        <option value="all">All Pricing</option>
                        {filterOptions.pricing.map(p => (
                            <option key={p} value={p}>{p}</option>
                        ))}
                    </select>

                    <select
                        aria-label="Filter by topology"
                        value={filters.topology}
                        onChange={(e) => setFilter('topology', e.target.value)}
                        className="text-[11px] py-1.5 px-2 rounded-md bg-[var(--surface2)] border border-[var(--line)] text-[var(--ink)] focus:outline-none focus:border-[var(--accent-line)]"
                    >
                        <option value="all">All Topologies</option>
                        {filterOptions.topologies.map(t => (
                            <option key={t} value={t}>{topologyLabel(t)}</option>
                        ))}
                    </select>

                    {filtersDirty && (
                        <button
                            type="button"
                            onClick={() => setFilters(DEFAULT_FILTERS)}
                            className="inline-flex items-center gap-1 text-[11px] py-1.5 px-2 rounded-md text-[#6b6862] dark:text-[#a3a3a3] hover:text-[var(--accent-strong)] hover:bg-[var(--accent-soft)] transition-colors"
                            aria-label="Clear filters"
                        >
                            <X className="w-3 h-3" />
                            Clear
                        </button>
                    )}
                </div>
            </div>

            {loading ? (
                <div className="premium-card flex items-center justify-center py-16 gap-3">
                    <Loader2 className="w-5 h-5 animate-spin text-[var(--accent-strong)]" />
                    <span className="text-sm text-[#6b6862] dark:text-[#a3a3a3]">Loading active simulations...</span>
                </div>
            ) : activeExperiments.length === 0 ? (
                <div className="premium-card border-dashed flex flex-col items-center justify-center py-14">
                    <div className="text-[#b0ada8] text-sm italic font-medium">No active simulations</div>
                </div>
            ) : filteredExperiments.length === 0 ? (
                <div className="premium-card border-dashed flex flex-col items-center justify-center py-14" data-testid="no-matches">
                    <div className="text-[#b0ada8] text-sm italic font-medium">
                        No simulations match the current filters
                    </div>
                    <button
                        type="button"
                        onClick={() => setFilters(DEFAULT_FILTERS)}
                        className="mt-2 inline-flex items-center gap-1 text-[11px] text-[var(--accent-strong)] hover:underline"
                        data-testid="reset-filters"
                    >
                        Reset filters
                    </button>
                </div>
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
                    {filteredExperiments.map((exp) => (
                        <div
                            key={exp.id}
                            onClick={() => navigate(`/simulations/${exp.id}`)}
                            className="premium-card !p-4 cursor-pointer hover:border-[var(--accent-line)] transition-all"
                            data-testid={`sim-card-${exp.id}`}
                        >
                            <div className="flex items-center justify-between mb-3">
                                <div className="flex items-center gap-2">
                                    {exp.status.toLowerCase() === 'running' ? (
                                        <div className="w-2 h-2 rounded-full bg-[var(--accent-strong)] animate-pulse" />
                                    ) : (
                                        <Clock className="w-3.5 h-3.5 text-[#b0ada8]" />
                                    )}
                                    <span className="font-mono text-[12px] font-bold text-[#1a1917] dark:text-[#f5f5f5]">
                                        {exp.id.substring(0, 12)}
                                    </span>
                                </div>
                                {(exp.status.toLowerCase() === 'queued' || exp.status.toLowerCase() === 'running') && (
                                    <button
                                        onClick={(e) => { e.stopPropagation(); handleCancel(exp.id); }}
                                        className="p-1 rounded-md text-[#b0ada8] hover:text-red-500 hover:bg-red-500/10 transition-all"
                                        title="Stop simulation"
                                    >
                                        <XCircle className="w-4 h-4" />
                                    </button>
                                )}
                            </div>

                            <div className="flex items-center gap-2 mb-3 flex-wrap">
                                <span className={`px-2 py-0.5 rounded-md text-[9px] font-black uppercase tracking-widest border ${statusBadgeClass(exp.status)}`}>
                                    {exp.status}
                                </span>
                                <span
                                    className={`px-2 py-0.5 rounded-md text-[9px] font-black uppercase tracking-widest border ${targetBadgeClass(exp.targetName || '')}`}
                                    title={exp.targetName || 'Local'}
                                >
                                    {shortTargetLabel(exp.targetName)}
                                </span>
                                <span className="soft-chip inline-flex items-center gap-1">
                                    <Tag className="w-3 h-3" />
                                    {exp.pricingModel}
                                </span>
                                {exp.topology && (
                                    <span className="px-2 py-0.5 rounded-md bg-[#fafaf9] dark:bg-[#111] text-[#6b6862] dark:text-[#a3a3a3] text-[9px] font-black uppercase tracking-widest border border-[#e8e6e3] dark:border-[#222]">
                                        {topologyLabel(exp.topology)}
                                    </span>
                                )}
                                {exp.executionMode && (
                                    <span className="px-2 py-0.5 rounded-md bg-[#fafaf9] dark:bg-[#111] text-[#6b6862] dark:text-[#a3a3a3] text-[9px] font-black uppercase tracking-widest border border-[#e8e6e3] dark:border-[#222]">
                                        {String(exp.executionMode)}
                                    </span>
                                )}
                                {exp.remoteJobId && (
                                    <span
                                        className="px-2 py-0.5 rounded-md bg-purple-500/10 text-purple-700 dark:text-purple-300 text-[9px] font-black uppercase tracking-widest border border-purple-500/30"
                                        title={`SLURM job ${exp.remoteJobId}`}
                                    >
                                        SLURM #{exp.remoteJobId}
                                    </span>
                                )}
                            </div>

                            <div className="grid grid-cols-2 gap-3 mb-3">
                                <div className="bg-[#fafaf9] dark:bg-[#141414] border border-[#e8e6e3] dark:border-[#222] rounded-lg p-2.5">
                                    <div className="text-[9px] uppercase tracking-widest text-[#b0ada8] font-bold mb-1">Fulfillment</div>
                                    <div className="text-sm font-black text-[#1a1917] dark:text-[#f5f5f5]">{exp.metrics.successRate.toFixed(1)}%</div>
                                </div>
                                <div className="bg-[#fafaf9] dark:bg-[#141414] border border-[#e8e6e3] dark:border-[#222] rounded-lg p-2.5">
                                    <div className="text-[9px] uppercase tracking-widest text-[#b0ada8] font-bold mb-1">Avg Latency</div>
                                    <div className="text-sm font-black text-[#1a1917] dark:text-[#f5f5f5]">{exp.metrics.avgExecutionDelay.toFixed(3)}s</div>
                                </div>
                                <div className="bg-[#fafaf9] dark:bg-[#141414] border border-[#e8e6e3] dark:border-[#222] rounded-lg p-2.5">
                                    <div className="text-[9px] uppercase tracking-widest text-[#b0ada8] font-bold mb-1">Energy</div>
                                    <div className="text-sm font-black text-[#1a1917] dark:text-[#f5f5f5]">{exp.metrics.energyConsumption.toFixed(1)} Wh</div>
                                </div>
                                <div className="bg-[#fafaf9] dark:bg-[#141414] border border-[#e8e6e3] dark:border-[#222] rounded-lg p-2.5">
                                    <div className="text-[9px] uppercase tracking-widest text-[#b0ada8] font-bold mb-1">Runtime</div>
                                    <div className="text-sm font-black text-[#1a1917] dark:text-[#f5f5f5]" data-testid={`runtime-${exp.id}`}>
                                        {elapsedFrom(exp.startedAt, nowTick)}
                                    </div>
                                </div>
                            </div>

                            <div className="flex items-center justify-between text-[10px] text-[#6b6862] dark:text-[#a3a3a3]">
                                <div className="flex items-center gap-1.5">
                                    <Server className="w-3 h-3 opacity-60" />
                                    {exp.serverCount != null ? `${exp.serverCount} nodes` : 'Nodes --'}
                                </div>
                                <div className="flex items-center gap-1.5">
                                    <Smartphone className="w-3 h-3 opacity-60" />
                                    {exp.deviceCount != null ? `${exp.deviceCount} devices` : 'Devices --'}
                                </div>
                            </div>

                            <div className="mt-2 flex items-center justify-between text-[10px] text-[#b0ada8]">
                                <div className="inline-flex items-center gap-1.5">
                                    <Timer className="w-3 h-3" />
                                    {formatDate(exp.createdAt)}
                                </div>
                                <ExternalLink className="w-3.5 h-3.5 text-[var(--accent)]" />
                            </div>
                        </div>
                    ))}
                </div>
            )}
        </div>
    );
}
