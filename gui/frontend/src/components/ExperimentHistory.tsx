import { useState, useEffect, useMemo, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { BACKEND_URL } from '../config';
import {
    History,
    Search,
    ChevronRight,
    Clock,
    CheckCircle2,
    XCircle,
    Loader2,
    Calendar,
    Layers,
    Server,
    Tag,
    RefreshCcw,
    X,
} from 'lucide-react';

interface Experiment {
    id: string;
    topology: string;
    serverCount: number;
    pricingModel: string;
    heterogeneous: boolean;
    status: string;
    startTime?: string;
    duration?: number;
    deviceCount?: number;
    maxProfit?: number | null;
    maxMarginalProfit?: number | null;
    avgUtility?: number | null;
    maxActiveUes?: number | null;
    dataPoints?: number;
    finalNetProfit?: number | null;
    successRate?: number | null;
    startedAt?: string;
    completedAt?: string;
    loadPattern?: string;
    batchId?: string;
    experimentName?: string;
    campaignName?: string;
    seed?: number;
    executionMode?: string;
    targetHost?: string;
    containerRuntime?: string;
    remoteScheduler?: string;
    remoteJobId?: string;
    backendTarget?: {
        id?: string;
        name?: string;
        mode?: string;
        accessMethod?: string;
        containerRuntime?: string;
        remoteScheduler?: string;
        slurmJobId?: string;
        host?: string;
        user?: string;
        bastionHost?: string;
        remoteDir?: string;
    };
}

function timeAgo(dateStr?: string): string {
    if (!dateStr) return '--';
    try {
        const diff = Date.now() - new Date(dateStr).getTime();
        const mins = Math.floor(diff / 60000);
        if (mins < 1) return 'Just now';
        if (mins < 60) return `${mins}m ago`;
        const hrs = Math.floor(mins / 60);
        if (hrs < 24) return `${hrs}h ago`;
        const days = Math.floor(hrs / 24);
        if (days === 1) return 'Yesterday';
        return `${days}d ago`;
    } catch { return '--'; }
}

function formatDate(dateStr?: string): string {
    if (!dateStr) return '--';
    try {
        return new Date(dateStr).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    } catch { return dateStr; }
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

function topologyLabel(code?: string): string {
    if (!code) return 'Topology N/A';
    const c = String(code).trim().toUpperCase();
    if (c === 'C') return 'Centralized';
    if (c === 'H') return 'Hybrid';
    if (c === 'D') return 'Decentralized';
    return c;
}

export default function ExperimentHistory() {
    const navigate = useNavigate();
    const [experiments, setExperiments] = useState<Experiment[]>([]);
    const [loading, setLoading] = useState(true);
    const [filters, setFilters] = useState<FilterState>(DEFAULT_FILTERS);
    const hasActiveExperimentsRef = useRef(false);
    const historyRequestInFlightRef = useRef(false);

    useEffect(() => {
        hasActiveExperimentsRef.current = experiments.some(e => e.status === 'running' || e.status === 'queued');
    }, [experiments]);

    const fetchHistory = async (opts?: { silent?: boolean; force?: boolean }) => {
        if (historyRequestInFlightRef.current && !opts?.force) return;
        try {
            historyRequestInFlightRef.current = true;
            if (!opts?.silent) setLoading(true);
            const resp = await axios.get(`${BACKEND_URL}/api/experiments/history`);
            if (resp.data.status === 'success') {
                setExperiments(resp.data.data);
            }
        } catch (e) {
            console.error("Failed to fetch history", e);
        } finally {
            historyRequestInFlightRef.current = false;
            if (!opts?.silent) setLoading(false);
        }
    };

    useEffect(() => {
        fetchHistory();
        // Auto-refresh every 10 seconds when there are running/queued experiments
        const interval = setInterval(() => {
            if (hasActiveExperimentsRef.current) {
                fetchHistory({ silent: true });
            }
        }, 10000);
        return () => clearInterval(interval);
    }, []);

    // Build unique values for the filter dropdowns from current data
    const filterOptions = useMemo(() => {
        const targets = new Set<string>();
        const pricing = new Set<string>();
        const topologies = new Set<string>();
        for (const exp of experiments) {
            const targetName = exp.backendTarget?.name || exp.targetHost || 'Local Machine';
            targets.add(targetName);
            if (exp.pricingModel && exp.pricingModel !== 'N/A') {
                pricing.add(exp.pricingModel);
            }
            if (exp.topology) {
                topologies.add(String(exp.topology));
            }
        }
        return {
            targets: Array.from(targets).sort(),
            pricing: Array.from(pricing).sort(),
            topologies: Array.from(topologies).sort(),
        };
    }, [experiments]);

    const filteredExperiments = useMemo(() => {
        const searchTerm = filters.search.trim().toLowerCase();
        return experiments.filter((exp) => {
            const targetName = exp.backendTarget?.name || exp.targetHost || 'Local Machine';
            if (filters.target !== 'all' && targetName !== filters.target) return false;
            if (filters.status !== 'all' && exp.status.toLowerCase() !== filters.status) return false;
            if (filters.pricing !== 'all' && exp.pricingModel !== filters.pricing) return false;
            if (filters.topology !== 'all' && String(exp.topology || '') !== filters.topology) return false;
            if (searchTerm) {
                const hay = [
                    exp.id,
                    exp.experimentName,
                    exp.campaignName,
                    exp.pricingModel,
                    targetName,
                    exp.backendTarget?.host,
                    exp.remoteJobId,
                    exp.topology,
                    exp.loadPattern,
                    exp.batchId,
                ]
                    .filter(Boolean)
                    .join(' ')
                    .toLowerCase();
                if (!hay.includes(searchTerm)) return false;
            }
            return true;
        });
    }, [experiments, filters]);

    const getStatusIcon = (status: string) => {
        switch (status.toLowerCase()) {
            case 'completed': return <CheckCircle2 className="w-3.5 h-3.5 text-[var(--accent)]" />;
            case 'failed': return <XCircle className="w-3.5 h-3.5 text-[var(--red)]" />;
            case 'running': return <Loader2 className="w-3.5 h-3.5 text-[var(--accent-strong)] animate-spin" />;
            case 'cancelled':
            case 'canceled':
                return <XCircle className="w-3.5 h-3.5 text-[var(--ink4)]" />;
            default: return <Clock className="w-3.5 h-3.5 text-[var(--accent)]" />;
        }
    };

    const statusColor = (s: string) => {
        switch (s.toLowerCase()) {
            case 'completed': return 'bg-[var(--accent-soft)] text-[var(--accent)] border-[var(--accent-line)]';
            case 'running': return 'bg-[var(--blue-bg)] text-[var(--accent-strong)] border-[var(--blue-line)]';
            case 'failed': return 'bg-[var(--red-bg)] text-[var(--red)] border-[color-mix(in_srgb,var(--red)_35%,transparent)]';
            case 'cancelled':
            case 'canceled':
                return 'bg-[var(--surface2)] text-[var(--ink4)] border-[var(--line)]';
            default: return 'bg-[var(--accent-soft)] text-[var(--accent)] border-[var(--accent-line)]';
        }
    };

    if (loading) {
        return (
            <div className="flex-1 flex items-center justify-center p-8">
                <div className="flex flex-col items-center gap-4">
                    <div className="w-10 h-10 rounded-full border-2 border-[var(--accent-line)] border-t-[var(--accent-strong)] animate-spin" />
                    <p className="text-[var(--ink2)] text-sm font-bold uppercase tracking-widest">Accessing Archives...</p>
                </div>
            </div>
        );
    }

    const totalCount = experiments.length;
    const filteredCount = filteredExperiments.length;
    const filtersDirty = filters !== DEFAULT_FILTERS && (
        filters.target !== 'all' || filters.status !== 'all' || filters.pricing !== 'all' ||
        filters.topology !== 'all' || filters.search.trim().length > 0
    );

    const setFilter = <K extends keyof FilterState>(key: K, value: FilterState[K]) => {
        setFilters(prev => ({ ...prev, [key]: value }));
    };

    return (
        <div className="space-y-6 max-w-[1680px] mx-auto pb-20 px-3">
            {/* Header */}
            <div className="flex flex-col md:flex-row md:items-end justify-between gap-6">
                <div>
                    <h1 className="text-3xl font-semibold text-[var(--ink)] tracking-tight flex items-center gap-3">
                        <History className="w-8 h-8 text-[var(--accent)]" />
                        Experiment history
                    </h1>
                    <p className="text-sm text-[var(--ink2)] mt-1 max-w-2xl">
                        Review completed, queued, and failed simulation runs. Filter quickly, group long campaigns, and select comparable runs without leaving the archive.
                    </p>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                    <div className="text-[11px] font-mono text-[var(--ink3)] mr-4 self-center" data-testid="history-count">
                        {filtersDirty
                            ? `${filteredCount} / ${totalCount} run${totalCount === 1 ? '' : 's'}`
                            : `${totalCount} run${totalCount === 1 ? '' : 's'}`}
                    </div>
                    <button
                        onClick={() => fetchHistory({ force: true })}
                        className="p-2.5 rounded-xl btn-level-3"
                        title="Reload Records"
                    >
                        <RefreshCcw className="w-4 h-4" />
                    </button>
                </div>
            </div>

            {/* Filter bar */}
            <div className="premium-card !p-3">
                <div className="flex flex-wrap items-center gap-3">
                    <div className="relative flex-1 min-w-[180px]">
                        <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-[var(--ink4)]" />
                        <input
                            type="text"
                            value={filters.search}
                            onChange={(e) => setFilter('search', e.target.value)}
                            placeholder="Search name, campaign, ID, or target..."
                            aria-label="Search experiment history"
                            className="w-full pl-8 pr-3 py-1.5 text-[11px] rounded-md bg-[var(--surface2)] border border-[var(--line)] text-[var(--ink)] placeholder:text-[var(--ink4)] focus:outline-none focus:border-[var(--accent-line)]"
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
                        <option value="completed">Completed</option>
                        <option value="failed">Failed</option>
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
                            className="inline-flex items-center gap-1 text-[11px] py-1.5 px-2 rounded-md text-[var(--ink3)] hover:text-[var(--accent-strong)] hover:bg-[var(--accent-soft)] transition-colors"
                            aria-label="Clear filters"
                        >
                            <X className="w-3 h-3" />
                            Clear
                        </button>
                    )}


                </div>
            </div>

            {/* Main Table */}
            <div className="space-y-6">
                {experiments.length === 0 ? (
                    <div className="premium-card !p-0 overflow-hidden border-[var(--line)]">
                        <div className="px-6 py-32 text-center">
                            <div className="flex flex-col items-center gap-4">
                                <History className="w-12 h-12 text-[var(--ink4)]" />
                                <p className="text-[var(--ink3)] text-sm font-medium italic">No simulation archives found</p>
                            </div>
                        </div>
                    </div>
                ) : filteredExperiments.length === 0 ? (
                    <div className="premium-card border-dashed flex flex-col items-center justify-center py-14" data-testid="no-matches">
                        <div className="text-[var(--ink4)] text-sm italic font-medium">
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
                    <div className="premium-card !p-0 overflow-hidden border-[var(--line)]">
                        <div className="overflow-x-auto">
                            <table className="w-full text-left">
                                <thead>
                                    <tr className="bg-[var(--surface2)] text-[10px] text-[var(--ink3)] uppercase tracking-widest border-b border-[var(--line)]">
                                        <th className="px-6 py-5 font-black border-0">Experiment</th>
                                        <th className="px-6 py-5 font-black border-0">Configuration</th>
                                        <th className="px-6 py-5 font-black border-0">Outcome</th>
                                        <th className="px-6 py-5 font-black border-0">Status</th>
                                        <th className="px-6 py-5 border-0 text-right pr-10" />
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-[var(--line)]">
                                    {filteredExperiments.map((exp) => {
                                        return (
                                            <tr
                                                key={exp.id}
                                                className="group transition-all cursor-pointer hover:bg-[var(--surface2)] focus-visible:bg-[var(--surface2)]"
                                                onClick={() => navigate(`/simulations/${exp.id}`)}
                                                onKeyDown={(event) => {
                                                    if (event.key === 'Enter' || event.key === ' ') {
                                                        event.preventDefault();
                                                        navigate(`/simulations/${exp.id}`);
                                                    }
                                                }}
                                                tabIndex={0}
                                                aria-label={`Open ${exp.experimentName || exp.id}`}
                                            >
                                                <td className="px-6 py-6">
                                                    <div className="flex flex-col gap-1.5">
                                                        <span className="text-[13px] font-semibold text-[var(--ink)] tracking-tight">
                                                            {exp.experimentName || exp.id}
                                                        </span>
                                                        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[10px] text-[var(--ink3)] font-medium">
                                                            {exp.experimentName && (
                                                                <span className="font-mono" title={exp.id}>{exp.id}</span>
                                                            )}
                                                            <span className="inline-flex items-center gap-1" title={formatDate(exp.startTime)}>
                                                                <Calendar className="w-3 h-3 opacity-50" />
                                                                {timeAgo(exp.startTime)}
                                                            </span>
                                                        </div>
                                                        {exp.campaignName && (
                                                            <span className="history-campaign" title={`Campaign: ${exp.campaignName}`}>
                                                                Campaign · {exp.campaignName}
                                                            </span>
                                                        )}
                                                    </div>
                                                </td>

                                                <td className="px-6 py-6">
                                                    <div className="flex flex-wrap gap-2">
                                                        <span className="pill-secondary inline-flex items-center gap-1.5">
                                                            <Layers className="w-3 h-3 opacity-50" /> {exp.topology === 'C' ? 'Central' : exp.topology === 'H' ? 'Hybrid' : 'Decentr'}
                                                        </span>
                                                        <span className="soft-chip inline-flex items-center gap-1.5">
                                                            <Server className="w-3 h-3 opacity-50" /> {exp.serverCount} NODES
                                                        </span>
                                                        <span className="soft-chip inline-flex items-center gap-1.5">
                                                            <Tag className="w-3 h-3 opacity-50" /> {exp.pricingModel}
                                                        </span>
                                                        {exp.seed !== undefined && (
                                                            <span className="pill-secondary inline-flex items-center gap-1.5">
                                                                S{exp.seed}
                                                            </span>
                                                        )}
                                                        {exp.executionMode && (
                                                            <span className="soft-chip inline-flex items-center gap-1.5">
                                                                {exp.executionMode}
                                                            </span>
                                                        )}
                                                        {exp.remoteScheduler === 'slurm' && (
                                                            <span className="pill-secondary inline-flex items-center gap-1.5">
                                                                Slurm{exp.remoteJobId ? ` ${exp.remoteJobId}` : ''}
                                                            </span>
                                                        )}
                                                        {exp.remoteScheduler !== 'slurm' && exp.containerRuntime && (
                                                            <span className="pill-secondary inline-flex items-center gap-1.5">
                                                                {exp.containerRuntime}
                                                            </span>
                                                        )}
                                                    </div>
                                                </td>

                                                <td className="px-6 py-6">
                                                    {(exp.dataPoints && exp.dataPoints > 0) ? (
                                                        <div className="flex flex-col gap-2">
                                                            <div className="flex items-center gap-2">
                                                                <span className="text-[10px] font-bold text-[var(--ink3)] uppercase tracking-tighter w-20 opacity-60">Net Profit</span>
                                                                <span className={`text-xs font-black ${(exp.finalNetProfit ?? 0) >= 0 ? 'text-[var(--accent)]' : 'text-[var(--red)]'}`}>
                                                                    ${(exp.finalNetProfit ?? exp.maxProfit ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                                                                </span>
                                                            </div>
                                                            <div className="flex items-center gap-2">
                                                                <span className="text-[10px] font-bold text-[var(--ink3)] uppercase tracking-tighter w-20 opacity-60">Success Rate</span>
                                                                <span className="text-xs font-black text-[var(--accent)]">
                                                                    {exp.successRate != null ? `${exp.successRate.toFixed(1)}%` : '--'}
                                                                </span>
                                                            </div>
                                                        </div>
                                                    ) : (
                                                        <div className="text-[10px] text-[var(--ink3)] italic font-medium opacity-60">
                                                            {exp.status === 'running' ? 'Telemetry pending...' : 'N/A'}
                                                        </div>
                                                    )}
                                                </td>

                                                <td className="px-6 py-6" title={exp.status === 'queued' ? 'Waiting for resources or worker' : ''}>
                                                    <div className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[9px] font-black uppercase tracking-widest border ${statusColor(exp.status)}`}>
                                                        {getStatusIcon(exp.status)}
                                                        {exp.status.toUpperCase()}
                                                    </div>
                                                </td>

                                                <td className="px-6 py-6 text-right pr-10">
                                                    <ChevronRight className="w-5 h-5 text-[var(--ink3)] group-hover:text-[var(--accent-strong)] group-hover:translate-x-1 transition-all" />
                                                </td>
                                            </tr>
                                        );
                                    })}
                                </tbody>
                            </table>
                        </div>
                    </div>
                )}
            </div>
        </div>
    );
}
