import { useCallback, useEffect, useState } from 'react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip as RechartsTooltip, Legend, ResponsiveContainer, LineChart, Line, AreaChart, Area } from 'recharts';
import { Activity, CheckCircle2, RefreshCw, BarChart3, TrendingUp } from 'lucide-react';
import axios from 'axios';
import { BACKEND_URL } from '../config';

interface ExperimentMetrics {
    id: string;
    topology: string;
    serverCount: number;
    pricingModel: string;
    heterogeneous: boolean;
    successRate?: number;
    avgDelay?: number;
    energyConsumption?: number;
    finalProfit?: number;
}

interface ProfitPoint {
    time: number;
    profit: number;
}

interface TimeSeriesPoint {
    time: number;
    totalTasks: number;
    failedTasks: number;
    successfulTasks: number;
    successRate: number;
    offloadedTasks: number;
}

export default function EvaluationResults() {
    const [activeTab, setActiveTab] = useState('comparative');
    const [experiments, setExperiments] = useState<ExperimentMetrics[]>([]);
    const [selectedExpId, setSelectedExpId] = useState<string | null>(null);
    const [timeseriesData, setTimeseriesData] = useState<TimeSeriesPoint[]>([]);
    const [profitData, setProfitData] = useState<ProfitPoint[]>([]);
    const [loading, setLoading] = useState(true);
    const [, setError] = useState<string | null>(null);

    const fetchExperimentProfit = useCallback(async (expId: string): Promise<number> => {
        try {
            const resp = await axios.get(`${BACKEND_URL}/api/queue/${expId}/profit`);
            if (resp.data.status === 'success' && resp.data.data?.length > 0) {
                const lastPoint = resp.data.data[resp.data.data.length - 1];
                return lastPoint.profit || 0;
            }
        } catch (e) {
            console.error(`Failed to fetch profit for ${expId}`, e);
        }
        return 0;
    }, []);

    const fetchCompletedExperiments = useCallback(async () => {
        try {
            setLoading(true);
            setError(null);
            const resp = await axios.get(`${BACKEND_URL}/api/experiments/completed`);
            if (resp.data.status === 'success') {
                const experimentsData = resp.data.data;
                const profitPromises = experimentsData.map((exp: ExperimentMetrics) =>
                    fetchExperimentProfit(exp.id)
                );
                const profits = await Promise.all(profitPromises);
                const enrichedExperiments = experimentsData.map((exp: ExperimentMetrics, idx: number) => ({
                    ...exp,
                    finalProfit: profits[idx]
                }));
                setExperiments(enrichedExperiments);
                setSelectedExpId(prev => prev ?? (enrichedExperiments[0]?.id || null));
            }
        } catch (e) {
            console.error("Failed to fetch completed experiments", e);
            setError("Failed to load experiment data. Make sure the backend is running.");
        } finally {
            setLoading(false);
        }
    }, [fetchExperimentProfit]);

    const fetchTimeseriesData = async (expId: string) => {
        try {
            const resp = await axios.get(`${BACKEND_URL}/api/queue/${expId}/timeseries`);
            if (resp.data.status === 'success') {
                setTimeseriesData(resp.data.data);
            }
        } catch (e) {
            console.error("Failed to fetch timeseries data", e);
        }
    };

    const fetchProfitTimeseries = async (expId: string) => {
        try {
            const resp = await axios.get(`${BACKEND_URL}/api/queue/${expId}/profit`);
            if (resp.data.status === 'success') {
                setProfitData(resp.data.data || []);
            } else {
                setProfitData([]);
            }
        } catch (e) {
            console.error("Failed to fetch profit timeseries", e);
            setProfitData([]);
        }
    };

    useEffect(() => {
        fetchCompletedExperiments();
    }, [fetchCompletedExperiments]);

    useEffect(() => {
        if (selectedExpId) {
            fetchTimeseriesData(selectedExpId);
            fetchProfitTimeseries(selectedExpId);
        }
    }, [selectedExpId]);

    const comparisonData = experiments.map(exp => ({
        name: `${exp.topology}-${exp.serverCount} (${exp.pricingModel})`,
        successRate: exp.successRate || 0,
        delay: (exp.avgDelay || 0) * 1000,
        energy: exp.energyConsumption || 0,
        profit: exp.finalProfit || 0,
    }));

    const bestSuccessRate = experiments.length > 0
        ? Math.max(...experiments.map(e => e.successRate || 0))
        : 0;
    const bestSuccessExp = experiments.find(e => e.successRate === bestSuccessRate);

    const lowestDelay = experiments.length > 0
        ? Math.min(...experiments.filter(e => e.avgDelay !== undefined && e.avgDelay > 0).map(e => e.avgDelay || Infinity))
        : 0;
    const lowestDelayExp = experiments.find(e => e.avgDelay === lowestDelay);

    const highestProfit = experiments.length > 0
        ? Math.max(...experiments.map(e => e.finalProfit || 0))
        : 0;
    const highestProfitExp = experiments.find(e => e.finalProfit === highestProfit);

    if (loading) {
        return (
            <div className="flex-1 flex items-center justify-center p-8">
                <div className="flex flex-col items-center gap-4">
                    <div className="w-10 h-10 rounded-full border-2 border-[var(--accent-line)] border-t-[var(--accent-strong)] animate-spin" />
                    <p className="text-[var(--ink2)] text-sm font-bold uppercase tracking-widest">Compiling Analytics...</p>
                </div>
            </div>
        );
    }

    return (
        <div className="space-y-8 max-w-7xl mx-auto pb-20 px-4">
            {/* Header */}
            <div className="flex flex-col md:flex-row md:items-end justify-between gap-6">
                <div>
                    <h1 className="text-3xl font-semibold text-[var(--ink)] tracking-tight flex items-center gap-3">
                        <BarChart3 className="w-8 h-8 text-[var(--accent)]" />
                        Evaluation Intelligence
                    </h1>
                    <p className="text-sm text-[var(--ink2)] mt-1 max-w-xl">
                        Deep analysis of multi-agent dynamics, resource utilization, and economic ROI across deployment scenarios.
                    </p>
                </div>
                <div className="field-panel flex items-center gap-3 p-1 rounded-xl shadow-inner group w-full sm:w-auto">
                    <button
                        onClick={() => setActiveTab('comparative')}
                        className={`choice-button flex-1 sm:flex-none px-4 sm:px-6 py-2 rounded-lg uppercase tracking-widest text-xs ${activeTab === 'comparative' ? 'choice-button-active' : ''}`}
                    >
                        Comparison
                    </button>
                    <button
                        onClick={() => setActiveTab('timeseries')}
                        className={`choice-button flex-1 sm:flex-none px-4 sm:px-6 py-2 rounded-lg uppercase tracking-widest text-xs ${activeTab === 'timeseries' ? 'choice-button-active' : ''}`}
                    >
                        Dynamics
                    </button>
                </div>
            </div>

            {/* Stats Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                <div className="premium-card !p-5 relative overflow-hidden group">
                    <div className="absolute -top-2 -right-2 p-4 opacity-[0.03] group-hover:scale-110 transition-transform"><CheckCircle2 className="w-20 h-20" /></div>
                    <p className="text-[var(--ink3)] text-[10px] font-black uppercase tracking-widest mb-1 opacity-60">Peak Reliability</p>
                    <p className="text-3xl font-black text-[var(--accent)] tracking-tighter">{bestSuccessRate.toFixed(1)}%</p>
                    <div className="mt-4 text-[10px] font-bold text-[var(--ink2)] truncate">
                        {bestSuccessExp ? `${bestSuccessExp.topology} | ${bestSuccessExp.pricingModel}` : 'Awaiting Data'}
                    </div>
                </div>
                <div className="premium-card !p-5 relative overflow-hidden group">
                    <div className="absolute -top-2 -right-2 p-4 opacity-[0.03] group-hover:scale-110 transition-transform"><Activity className="w-20 h-20" /></div>
                    <p className="text-[var(--ink3)] text-[10px] font-black uppercase tracking-widest mb-1 opacity-60">Latency Floor</p>
                    <p className="text-3xl font-black text-[var(--accent-strong)] tracking-tighter">
                        {lowestDelay > 0 && lowestDelay < Infinity ? `${(lowestDelay * 1000).toFixed(1)}ms` : 'N/A'}
                    </p>
                    <div className="mt-4 text-[10px] font-bold text-[var(--ink2)] truncate">
                        {lowestDelayExp ? `${lowestDelayExp.topology} | ${lowestDelayExp.serverCount} NODES` : 'Awaiting Data'}
                    </div>
                </div>
                <div className="premium-card !p-5 relative overflow-hidden group">
                    <div className="absolute -top-2 -right-2 p-4 opacity-[0.03] group-hover:scale-110 transition-transform"><TrendingUp className="w-20 h-20" /></div>
                    <p className="text-[var(--ink3)] text-[10px] font-black uppercase tracking-widest mb-1 opacity-60">Max Net ROI</p>
                    <p className="text-3xl font-black text-[var(--accent)] tracking-tighter">
                        ${highestProfit > 0 ? highestProfit.toLocaleString(undefined, { maximumFractionDigits: 0 }) : '0'}
                    </p>
                    <div className="mt-4 text-[10px] font-bold text-[var(--ink2)] truncate">
                        {highestProfitExp ? `${highestProfitExp.pricingModel} STRATEGY` : 'Awaiting Data'}
                    </div>
                </div>
                <div className="premium-card !p-5 relative overflow-hidden group">
                    <div className="absolute -top-2 -right-2 p-4 opacity-[0.03] group-hover:scale-110 transition-transform"><RefreshCw className="w-20 h-20" /></div>
                    <p className="text-[var(--ink3)] text-[10px] font-black uppercase tracking-widest mb-1 opacity-60">Batch Size</p>
                    <p className="text-3xl font-black text-[var(--accent)] tracking-tighter">{experiments.length}</p>
                    <div className="mt-4 text-[10px] font-bold text-[var(--ink2)]">
                        Total evaluations compiled
                    </div>
                </div>
            </div>

            {activeTab === 'comparative' ? (
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
                    <div className="premium-card lg:col-span-1 min-h-[450px] flex flex-col">
                        <h3 className="text-xs font-bold text-[var(--ink3)] uppercase tracking-widest mb-6">Success vs Latency Trade-off</h3>
                        <div className="flex-1 w-full mt-2">
                            <ResponsiveContainer width="100%" height="100%">
                                <BarChart data={comparisonData}>
                                    <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} opacity={0.5} />
                                    <XAxis dataKey="name" hide />
                                    <YAxis yAxisId="left" stroke="var(--chart-1)" fontSize={10} axisLine={false} tickLine={false} />
                                    <YAxis yAxisId="right" orientation="right" stroke="var(--chart-5)" fontSize={10} axisLine={false} tickLine={false} />
                                    <RechartsTooltip
                                        contentStyle={{ backgroundColor: 'var(--surface)', border: '1px solid var(--line)', color: 'var(--ink)', borderRadius: '12px', fontSize: '11px' }}
                                    />
                                    <Legend iconType="circle" wrapperStyle={{ fontSize: '10px', paddingTop: '10px' }} />
                                    <Bar yAxisId="left" dataKey="successRate" name="Success %" fill="var(--chart-1)" radius={[4, 4, 0, 0]} />
                                    <Bar yAxisId="right" dataKey="delay" name="Delay (ms)" fill="var(--chart-5)" radius={[4, 4, 0, 0]} />
                                </BarChart>
                            </ResponsiveContainer>
                        </div>
                    </div>

                    <div className="premium-card lg:col-span-1 min-h-[450px] flex flex-col">
                        <h3 className="text-xs font-bold text-[var(--ink3)] uppercase tracking-widest mb-6">Energy Consumption Profile</h3>
                        <div className="flex-1 w-full mt-2">
                            <ResponsiveContainer width="100%" height="100%">
                                <BarChart data={comparisonData}>
                                    <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} opacity={0.5} />
                                    <XAxis dataKey="name" hide />
                                    <YAxis stroke="var(--chart-6)" fontSize={10} axisLine={false} tickLine={false} />
                                    <RechartsTooltip
                                        contentStyle={{ backgroundColor: 'var(--surface)', border: '1px solid var(--line)', color: 'var(--ink)', borderRadius: '12px', fontSize: '11px' }}
                                    />
                                    <Bar dataKey="energy" name="Energy (Wh)" fill="var(--chart-6)" radius={[4, 4, 0, 0]} />
                                </BarChart>
                            </ResponsiveContainer>
                        </div>
                    </div>

                    <div className="premium-card col-span-full min-h-[450px] flex flex-col">
                        <h3 className="text-xs font-bold text-[var(--ink3)] uppercase tracking-widest mb-6">Cumulative Net Profit Distribution</h3>
                        <div className="flex-1 w-full mt-2">
                            <ResponsiveContainer width="100%" height="100%">
                                    <AreaChart data={comparisonData}>
                                    <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} opacity={0.5} />
                                    <XAxis dataKey="name" stroke="var(--ink3)" fontSize={9} axisLine={false} tickLine={false} />
                                    <YAxis stroke="var(--chart-1)" fontSize={10} axisLine={false} tickLine={false} />
                                    <RechartsTooltip
                                        contentStyle={{ backgroundColor: 'var(--surface)', border: '1px solid var(--line)', color: 'var(--ink)', borderRadius: '12px', fontSize: '11px' }}
                                    />
                                    <Area type="monotone" dataKey="profit" name="Profit ($)" stroke="var(--chart-1)" strokeWidth={3} fillOpacity={0.18} fill="var(--chart-1)" />
                                </AreaChart>
                            </ResponsiveContainer>
                        </div>
                    </div>
                </div>
            ) : (
                <div className="space-y-8">
                    <div className="premium-card !p-4 flex flex-col md:flex-row items-center justify-between gap-4">
                        <div className="flex items-center gap-3">
                            <div className="w-8 h-8 rounded-full bg-[var(--accent-soft)] flex items-center justify-center text-[var(--accent-strong)]">
                                <Activity className="w-4 h-4" />
                            </div>
                            <div>
                                <span className="text-[10px] font-black text-[var(--ink3)] uppercase tracking-widest">Selected Session</span>
                                <p className="text-sm font-bold text-[var(--ink)] mt-0.5">Time-Series Comparative Drilldown</p>
                            </div>
                        </div>
                        <select
                            value={selectedExpId || ''}
                            onChange={(e) => setSelectedExpId(e.target.value)}
                            className="field-input text-xs font-bold min-w-[300px]"
                        >
                            {experiments.map(exp => (
                                <option key={exp.id} value={exp.id}>
                                    {exp.topology}-{exp.serverCount} | {exp.pricingModel} Agent
                                </option>
                            ))}
                        </select>
                    </div>

                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
                        <div className="premium-card min-h-[400px] flex flex-col">
                            <h3 className="text-xs font-bold text-[var(--ink3)] uppercase tracking-widest mb-6">Stability Profile (Success Rate)</h3>
                            <div className="flex-1 w-full">
                                <ResponsiveContainer width="100%" height="100%">
                                    <AreaChart data={timeseriesData}>
                                        <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} opacity={0.5} />
                                        <XAxis dataKey="time" hide />
                                        <YAxis domain={[0, 100]} stroke="var(--chart-1)" fontSize={10} axisLine={false} tickLine={false} />
                                        <RechartsTooltip contentStyle={{ backgroundColor: 'var(--surface)', border: '1px solid var(--line)', color: 'var(--ink)', borderRadius: '12px', fontSize: '11px' }} />
                                        <Area type="monotone" dataKey="successRate" name="Success %" stroke="var(--chart-1)" strokeWidth={3} fill="var(--chart-1)" fillOpacity={0.18} />
                                    </AreaChart>
                                </ResponsiveContainer>
                            </div>
                        </div>

                        <div className="premium-card min-h-[400px] flex flex-col">
                            <h3 className="text-xs font-bold text-[var(--ink3)] uppercase tracking-widest mb-6">Task Load Evolution</h3>
                            <div className="flex-1 w-full">
                                <ResponsiveContainer width="100%" height="100%">
                                    <LineChart data={timeseriesData}>
                                        <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} opacity={0.5} />
                                        <XAxis dataKey="time" hide />
                                        <YAxis stroke="var(--ink3)" fontSize={10} axisLine={false} tickLine={false} />
                                        <RechartsTooltip contentStyle={{ backgroundColor: 'var(--surface)', border: '1px solid var(--line)', color: 'var(--ink)', borderRadius: '12px', fontSize: '11px' }} />
                                        <Legend iconType="circle" wrapperStyle={{ fontSize: '10px' }} />
                                        <Line type="monotone" dataKey="totalTasks" name="Load" stroke="var(--chart-2)" strokeWidth={3} dot={false} />
                                        <Line type="monotone" dataKey="successfulTasks" name="Pass" stroke="var(--chart-1)" strokeWidth={2} dot={false} />
                                        <Line type="monotone" dataKey="failedTasks" name="Fail" stroke="var(--chart-6)" strokeWidth={2} strokeDasharray="4 4" dot={false} />
                                    </LineChart>
                                </ResponsiveContainer>
                            </div>
                        </div>

                        <div className="premium-card col-span-full min-h-[400px] flex flex-col">
                            <h3 className="text-xs font-bold text-[var(--ink3)] uppercase tracking-widest mb-6">Cumulative Net Profit Evolution</h3>
                            <div className="flex-1 w-full mt-4">
                                <ResponsiveContainer width="100%" height="100%">
                                    <AreaChart data={profitData}>
                                        <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} opacity={0.5} />
                                        <XAxis 
                                            dataKey="time" 
                                            stroke="var(--ink3)" 
                                            fontSize={10} 
                                            tickLine={false}
                                            label={{ value: 'Simulation Time (min)', position: 'bottom', offset: 0, fontSize: 10 }}
                                        />
                                        <YAxis 
                                            stroke="var(--chart-1)"
                                            fontSize={10} 
                                            axisLine={false} 
                                            tickLine={false}
                                            label={{ value: 'Profit ($)', angle: -90, position: 'insideLeft', fontSize: 10 }}
                                        />
                                        <RechartsTooltip contentStyle={{ backgroundColor: 'var(--surface)', border: '1px solid var(--line)', color: 'var(--ink)', borderRadius: '12px', fontSize: '11px' }} />
                                        <Area type="monotone" dataKey="profit" name="Net Profit ($)" stroke="var(--chart-1)" strokeWidth={4} fill="var(--chart-1)" fillOpacity={0.18} />
                                    </AreaChart>
                                </ResponsiveContainer>
                            </div>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
