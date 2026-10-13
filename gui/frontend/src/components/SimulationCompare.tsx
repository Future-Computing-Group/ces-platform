import { useEffect, useState } from 'react';
import { useSearchParams, Link } from 'react-router-dom';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip as RechartsTooltip, ResponsiveContainer, Legend } from 'recharts';
import { ArrowLeft, CheckCircle2, BarChart3, TrendingUp } from 'lucide-react';
import axios from 'axios';
import { BACKEND_URL } from '../config';

interface ExperimentSummary {
  id: string;
  topology: string;
  serverCount: number;
  pricingModel: string;
  status: string;
  duration?: number;
}

interface TimeSeriesPoint {
  time: number;
  totalTasks: number;
  failedTasks: number;
  successfulTasks: number;
  successRate: number;
  offloadedTasks: number;
  avgDelay?: number;
  energy?: number;
}

interface ComparisonData {
  experiment: ExperimentSummary;
  timeseries: TimeSeriesPoint[];
  profit: { time: number; profit: number }[];
  metrics?: {
    totalTasks: number;
    tasksSuccessful: number;
    successRate: number;
    avgExecutionDelay: number;
    energyConsumption: number;
  };
}

const COLORS = [
  '#23408f', // University of Oulu blue
  '#00aeef', // University of Oulu cyan
  '#6f91ff', // Blue tint for multi-run contrast
  '#7f8a9b', // Cool neutral
  '#d8e8ff', // Pale blue
  '#bcbdc0', // Oulu gray
  '#67686a', // Oulu dark gray
  '#9db6ff', // Soft blue
];

export default function SimulationCompare() {
  const [searchParams] = useSearchParams();
  const [loading, setLoading] = useState(true);
  const [comparisonData, setComparisonData] = useState<ComparisonData[]>([]);

  useEffect(() => {
    const expIds = searchParams.get('ids')?.split(',').filter(Boolean) || [];
    if (expIds.length === 0) return;

    const fetchAll = async () => {
      setLoading(true);
      const results: ComparisonData[] = [];

      for (const id of expIds) {
        try {
          const [expResp, tsResp, profitResp, metricsResp] = await Promise.all([
            axios.get(`${BACKEND_URL}/api/queue/${id}`).catch(() => null),
            axios.get(`${BACKEND_URL}/api/queue/${id}/timeseries`).catch(() => null),
            axios.get(`${BACKEND_URL}/api/queue/${id}/profit`).catch(() => null),
            axios.get(`${BACKEND_URL}/api/queue/${id}/metrics`).catch(() => null),
          ]);

          const config = expResp?.data?.config || {};
          results.push({
            experiment: {
              id,
              topology: config.topology || 'Unknown',
              serverCount: config.server_count || 0,
              pricingModel: config.pricing_model || 'Unknown',
              status: expResp?.data?.status || 'unknown',
              duration: config.duration,
            },
            timeseries: tsResp?.data?.data || [],
            profit: profitResp?.data?.data || [],
            metrics: metricsResp?.data?.data,
          });
        } catch (e) {
          console.error(`Failed to fetch data for ${id}`, e);
        }
      }

      setComparisonData(results);
      setLoading(false);
    };

    fetchAll();
  }, [searchParams]);

  if (loading) {
    return (
      <div className="flex-1 flex items-center justify-center p-8">
        <div className="flex flex-col items-center gap-4">
          <div className="w-10 h-10 rounded-full border-2 border-[var(--accent-line)] border-t-[var(--accent-strong)] animate-spin" />
          <p className="text-[var(--ink2)] text-sm font-bold uppercase tracking-widest">Cross-referencing Results...</p>
        </div>
      </div>
    );
  }

  if (comparisonData.length === 0) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center p-8 text-center">
        <div className="w-16 h-16 bg-[var(--surface2)] rounded-full flex items-center justify-center mb-4 border border-[var(--line)]">
          <BarChart3 className="w-8 h-8 text-[var(--ink3)]" />
        </div>
        <p className="text-[var(--ink2)] text-sm font-bold uppercase tracking-widest mb-4">No benchmark targets selected</p>
        <Link to="/results/history" className="btn-level-1 px-6 py-2 text-[10px] font-black uppercase tracking-widest rounded-lg">
          Select Experiments
        </Link>
      </div>
    );
  }

  const timePoints = new Set<number>();
  comparisonData.forEach(d => d.timeseries.forEach(t => timePoints.add(t.time)));
  const sortedTimes = Array.from(timePoints).sort((a, b) => a - b);

  const successRateData = sortedTimes.map(time => {
    const point: Record<string, any> = { time };
    comparisonData.forEach((d, idx) => {
      const ts = d.timeseries.find(t => t.time === time);
      if (ts) {
        point[`exp_${idx}`] = ts.successRate;
      }
    });
    return point;
  });

  const allProfitTimes = new Set<number>();
  comparisonData.forEach(d => d.profit.forEach(p => allProfitTimes.add(p.time)));
  const sortedProfitTimes = Array.from(allProfitTimes).sort((a, b) => a - b);

  const profitData = sortedProfitTimes.map(time => {
    const point: Record<string, any> = { time };
    comparisonData.forEach((d, idx) => {
      const p = d.profit.find(pt => pt.time === time);
      if (p) {
        point[`exp_${idx}`] = p.profit;
      }
    });
    return point;
  });

  const getLabel = (d: ComparisonData) => {
    const topo = d.experiment.topology === 'C' ? 'Central' : d.experiment.topology === 'H' ? 'Hybrid' : 'Edge';
    return `${d.experiment.pricingModel} (${topo})`;
  };

  return (
    <div className="space-y-8 max-w-7xl mx-auto pb-20 px-4">
      {/* Header */}
      <div className="flex items-start justify-between">
        <div>
          <Link to="/results/history" className="inline-flex items-center gap-2 text-[var(--ink3)] hover:text-[var(--ink2)] text-[10px] font-bold uppercase tracking-widest mb-4 transition-all group">
            <ArrowLeft className="w-3.5 h-3.5 group-hover:-translate-x-1 transition-transform" />
            Deployment Registry
          </Link>
          <h1 className="text-3xl font-semibold text-[var(--ink)] tracking-tighter flex items-center gap-3">
            <TrendingUp className="w-8 h-8 text-[var(--accent-strong)]" />
            Comparative Benchmark
          </h1>
          <p className="text-sm text-[var(--ink2)] mt-1">
            Statistical cross-analysis of {comparisonData.length} discrete deployment agents.
          </p>
        </div>
      </div>

      {/* Comparison Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {comparisonData.map((d, idx) => {
          const topoLabel = d.experiment.topology === 'C' ? 'Centralized' : d.experiment.topology === 'H' ? 'Hybrid' : 'Edge-Only';
          return (
            <div
              key={d.experiment.id}
              className="premium-card relative overflow-hidden group border-t-2"
              style={{ borderTopColor: COLORS[idx % COLORS.length] }}
            >
              <div className="flex items-center justify-between mb-4">
                <span className="text-[10px] font-mono font-bold text-[var(--ink3)] opacity-60">{d.experiment.id.substring(0, 8)}</span>
                <div className="w-2 h-2 rounded-full" style={{ backgroundColor: COLORS[idx % COLORS.length] }} />
              </div>
              <h4 className="text-xs font-black text-[var(--ink)] uppercase tracking-widest mb-3 truncate">{getLabel(d)}</h4>
              <div className="flex flex-wrap gap-1.5">
                <span className="pill-secondary">
                  {d.experiment.serverCount} Servers
                </span>
                <span className="pill-secondary">
                  {topoLabel}
                </span>
              </div>
              {d.metrics && (
                <div className="mt-6 pt-4 border-t border-[var(--line)] grid grid-cols-2 gap-4">
                  <div>
                    <p className="text-[9px] font-bold text-[var(--ink3)] uppercase tracking-widest mb-1">Success</p>
                    <p className="text-sm font-black text-[var(--accent)]">{d.metrics.successRate.toFixed(1)}%</p>
                  </div>
                  <div>
                    <p className="text-[9px] font-bold text-[var(--ink3)] uppercase tracking-widest mb-1">Profit</p>
                    <p className="text-sm font-black text-[var(--accent)]">
                      ${d.profit.length > 0 ? d.profit[d.profit.length - 1].profit.toLocaleString(undefined, { maximumFractionDigits: 0 }) : '0'}
                    </p>
                  </div>
                </div>
              )}
              <Link to={`/simulations/${d.experiment.id}`} className="absolute inset-0 z-10 opacity-0"></Link>
            </div>
          )
        })}
      </div>

      {/* Main Comparative Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
        <div className="premium-card flex flex-col min-h-[450px]">
          <div className="flex items-center gap-3 mb-6 pb-2 border-b border-[var(--line)]">
            <div className="w-8 h-8 rounded-lg bg-[var(--accent-soft)] flex items-center justify-center text-[var(--accent)]">
              <CheckCircle2 className="w-4 h-4" />
            </div>
            <h3 className="text-sm font-bold text-[var(--ink)] uppercase tracking-widest">
              Reliability Variance
            </h3>
          </div>
          <div className="flex-1 w-full mt-4">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={successRateData}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} opacity={0.5} />
                <XAxis dataKey="time" hide />
                <YAxis domain={[0, 100]} stroke="var(--ink3)" fontSize={10} axisLine={false} tickLine={false} />
                <RechartsTooltip contentStyle={{ backgroundColor: 'var(--surface)', border: '1px solid var(--line)', color: 'var(--ink)', borderRadius: '12px', fontSize: '11px' }} />
                <Legend iconType="circle" wrapperStyle={{ fontSize: '10px', paddingTop: '10px' }} />
                {comparisonData.map((_, idx) => (
                  <Line
                    key={idx}
                    type="monotone"
                    dataKey={`exp_${idx}`}
                    name={getLabel(comparisonData[idx])}
                    stroke={COLORS[idx % COLORS.length]}
                    strokeWidth={3}
                    dot={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="premium-card flex flex-col min-h-[450px]">
          <div className="flex items-center gap-3 mb-6 pb-2 border-b border-[var(--line)]">
            <div className="w-8 h-8 rounded-lg bg-[var(--accent-soft)] flex items-center justify-center text-[var(--accent-strong)]">
              <TrendingUp className="w-4 h-4" />
            </div>
            <h3 className="text-sm font-bold text-[var(--ink)] uppercase tracking-widest">
              ROI Accumulation
            </h3>
          </div>
          <div className="flex-1 w-full mt-4">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={profitData}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} opacity={0.5} />
                <XAxis dataKey="time" hide />
                <YAxis stroke="var(--ink3)" fontSize={10} axisLine={false} tickLine={false} />
                <RechartsTooltip contentStyle={{ backgroundColor: 'var(--surface)', border: '1px solid var(--line)', color: 'var(--ink)', borderRadius: '12px', fontSize: '11px' }} />
                <Legend iconType="circle" wrapperStyle={{ fontSize: '10px', paddingTop: '10px' }} />
                {comparisonData.map((_, idx) => (
                  <Line
                    key={idx}
                    type="monotone"
                    dataKey={`exp_${idx}`}
                    name={getLabel(comparisonData[idx])}
                    stroke={COLORS[idx % COLORS.length]}
                    strokeWidth={3}
                    dot={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Benchmark Data Grid */}
      <div className="premium-card !p-0 overflow-hidden">
        <div className="p-4 bg-[var(--surface2)] border-b border-[var(--line)] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <BarChart3 className="w-4 h-4 text-[var(--accent-strong)]" />
            <span className="text-[10px] font-black text-[var(--ink)] uppercase tracking-widest">Comparative Matrix</span>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[11px] border-collapse">
            <thead>
              <tr className="bg-[var(--surface)] border-b border-[var(--line)]">
                <th className="px-6 py-4 font-bold text-[var(--ink3)] uppercase tracking-widest">Agent Strategy</th>
                <th className="px-6 py-4 font-bold text-[var(--ink3)] uppercase tracking-widest text-right">Job Pulse</th>
                <th className="px-6 py-4 font-bold text-[var(--ink3)] uppercase tracking-widest text-right">Reliability</th>
                <th className="px-6 py-4 font-bold text-[var(--ink3)] uppercase tracking-widest text-right">Lat. Floor</th>
                <th className="px-6 py-4 font-bold text-[var(--ink3)] uppercase tracking-widest text-right">Energy (Wh)</th>
                <th className="px-6 py-4 font-bold text-[var(--ink3)] uppercase tracking-widest text-right">Final ROI</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--line)]">
              {comparisonData.map((d, idx) => (
                <tr key={d.experiment.id} className="hover:bg-[var(--surface2)] transition-colors bg-[var(--surface)]">
                  <td className="px-6 py-4">
                    <div className="flex items-center gap-3">
                      <div className="w-2 h-2 rounded-full" style={{ backgroundColor: COLORS[idx % COLORS.length] }} />
                      <span className="font-bold text-[var(--ink)]">{getLabel(d)}</span>
                    </div>
                  </td>
                  <td className="px-6 py-4 text-right font-medium text-[var(--ink2)]">
                    {d.metrics?.totalTasks?.toLocaleString() || '--'}
                  </td>
                  <td className="px-6 py-4 text-right">
                    <span className="font-black text-[var(--accent)]">
                      {d.metrics?.successRate?.toFixed(1) || '--'}%
                    </span>
                  </td>
                  <td className="px-6 py-4 text-right font-medium text-[var(--ink2)]">
                    {d.metrics?.avgExecutionDelay?.toFixed(3) || '--'}s
                  </td>
                  <td className="px-6 py-4 text-right font-medium text-[var(--ink2)]">
                    {d.metrics?.energyConsumption?.toFixed(1) || '--'}
                  </td>
                  <td className="px-6 py-4 text-right">
                    <span className="font-black text-[var(--accent)]">
                      {d.profit.length > 0 ? `$${d.profit[d.profit.length - 1].profit.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : '--'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
