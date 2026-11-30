import { useState } from 'react';
import axios from 'axios';
import { BACKEND_URL } from '../config';
import { Settings, Cpu, Zap, Binary, CheckCircle2, AlertCircle } from 'lucide-react';

const ScenarioBuilder = () => {
    const [topology, setTopology] = useState('H');
    const [serverCount, setServerCount] = useState(100);
    const [heterogeneous, setHeterogeneous] = useState(true);
    const [seed, setSeed] = useState(42);
    const [loading, setLoading] = useState(false);
    const [result, setResult] = useState('');
    const [error, setError] = useState<string | null>(null);

    const generateConfig = async () => {
        setLoading(true);
        setResult('');
        setError(null);
        try {
            const resp = await axios.post(`${BACKEND_URL}/api/config/generate`, {
                topology,
                server_count: serverCount,
                heterogeneous,
                seed
            });
            setResult('Configuration generated successfully:\n\n' + resp.data.xml.substring(0, 1000) + '...\n(truncated)');
        } catch (err) {
            setError('Failed to generate configuration. Please check backend connection.');
            console.error(err);
        } finally {
            setLoading(false);
        }
    };

    const inputClasses = "field-input w-full px-4 py-3 rounded-xl text-sm";
    const labelClasses = "text-[var(--ink2)] text-[11px] mb-2 block uppercase tracking-tight font-bold";

    return (
        <div className="space-y-8 max-w-5xl mx-auto pb-20">
            <div className="flex flex-col md:flex-row md:items-end justify-between gap-6">
                <div>
                    <h1 className="text-3xl font-semibold text-[var(--ink)] tracking-tight">Scenario Builder</h1>
                    <p className="text-sm text-[var(--ink2)] mt-1 max-w-xl">
                        Configure network topology, server density, and resource distribution for your simulation environment.
                    </p>
                </div>
                <button
                    onClick={generateConfig}
                    disabled={loading}
                    className="btn-level-1 px-6 py-3 rounded-xl font-bold flex items-center justify-center gap-2 group min-w-[200px]"
                >
                    {loading ? (
                        <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    ) : (
                        <Zap className="w-4 h-4 fill-current group-hover:scale-110 transition-transform" />
                    )}
                    {loading ? 'Generating...' : 'Generate Simulation'}
                </button>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
                {/* Network Topology Section */}
                <div className="premium-card relative">
                    <div className="flex items-center gap-3 mb-6 pb-2 border-b border-[var(--line)]">
                        <div className="w-8 h-8 rounded-lg bg-[var(--accent-soft)] flex items-center justify-center text-[var(--accent-strong)]">
                            <Settings className="w-4 h-4" />
                        </div>
                        <h3 className="text-sm font-bold text-[var(--ink)] uppercase tracking-widest">
                            Network Topology
                        </h3>
                    </div>

                    <div className="space-y-8">
                        <div>
                            <label className={labelClasses}>Control Architecture</label>
                            <div className="grid grid-cols-3 gap-3">
                                {[
                                    { id: 'C', label: 'Centralized' },
                                    { id: 'H', label: 'Hybrid' },
                                    { id: 'D', label: 'Decentralized' }
                                ].map(t => (
                                    <button
                                        key={t.id}
                                        onClick={() => setTopology(t.id)}
                                        className={`choice-button py-3 rounded-xl ${topology === t.id ? 'choice-button-active' : ''}`}
                                    >
                                        {t.label}
                                    </button>
                                ))}
                            </div>
                        </div>

                        <div>
                            <label className={labelClasses}>Deployment Density</label>
                            <div className="grid grid-cols-2 gap-4">
                                {[
                                    { id: 20, label: 'Standard', desc: '20 Edge Servers', sub: 'Sparse grid' },
                                    { id: 100, label: 'High Density', desc: '100 Edge Servers', sub: 'Compact grid' }
                                ].map(s => (
                                    <button
                                        key={s.id}
                                        onClick={() => setServerCount(s.id)}
                                        className={`p-4 rounded-xl text-left transition-all border ${serverCount === s.id
                                            ? 'bg-[var(--accent-soft)] border-[var(--accent-strong)] shadow-sm'
                                            : 'bg-[var(--surface)] border-[var(--line)] hover:border-[var(--accent-line)]'
                                            }`}
                                    >
                                        <div className="text-sm font-bold text-[var(--ink)]">{s.label}</div>
                                        <div className="text-[11px] text-[var(--ink2)] mt-1 font-medium">{s.desc}</div>
                                        <div className="text-[10px] text-[var(--ink3)] mt-0.5 opacity-80 italic">{s.sub}</div>
                                    </button>
                                ))}
                            </div>
                        </div>
                    </div>
                </div>

                {/* Resource Configuration Section */}
                <div className="premium-card relative">
                    <div className="flex items-center gap-3 mb-6 pb-2 border-b border-[var(--line)]">
                        <div className="w-8 h-8 rounded-lg bg-[var(--accent-soft)] flex items-center justify-center text-[var(--accent-strong)]">
                            <Cpu className="w-4 h-4" />
                        </div>
                        <h3 className="text-sm font-bold text-[var(--ink)] uppercase tracking-widest">
                            Resources
                        </h3>
                    </div>

                    <div className="space-y-8">
                        <div>
                            <label className={labelClasses}>Compute Diversity</label>
                            <div className="flex items-center justify-between p-4 rounded-xl bg-[var(--surface)] border border-[var(--line)] group hover:border-[var(--accent-line)] transition-all">
                                <div className="flex-1">
                                    <div className="text-sm font-bold text-[var(--ink)]">Heterogeneous Capacity</div>
                                    <div className="text-[11px] text-[var(--ink2)] mt-0.5 font-medium leading-relaxed">
                                        Differentiate MIPS and Core tiers across the cluster nodes.
                                    </div>
                                </div>
                                <label className="relative inline-flex items-center cursor-pointer ml-4">
                                    <input type="checkbox" className="sr-only peer" checked={heterogeneous} onChange={(e) => setHeterogeneous(e.target.checked)} />
                                    <div className="w-10 h-5 bg-[var(--surface2)] rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-[var(--accent-strong)] shadow-inner"></div>
                                </label>
                            </div>
                        </div>

                        <div className="grid grid-cols-2 gap-6">
                            <div>
                                <label className={labelClasses}>Simulation Seed</label>
                                <div className="relative group">
                                    <div className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--ink3)] group-focus-within:text-[var(--accent-strong)] transition-colors">
                                        <Binary className="w-3.5 h-3.5" />
                                    </div>
                                    <input
                                        type="number"
                                        value={seed}
                                        onChange={(e) => setSeed(parseInt(e.target.value) || 0)}
                                        className={`${inputClasses} pl-9 font-mono`}
                                        placeholder="42"
                                    />
                                </div>
                            </div>
                            <div className="flex flex-col justify-end">
                                <p className="text-[10px] text-[var(--ink3)] leading-tight italic decoration-dotted underline underline-offset-4">
                                    Using a consistent seed ensures reproducible results during policy evaluation sessions.
                                </p>
                            </div>
                        </div>

                        <div className="pt-2">
                            <div className="flex justify-between items-center mb-4">
                                <label className={labelClasses}>Device Intensity</label>
                                <span className="soft-chip font-mono">1,240 UEs</span>
                            </div>
                            <input type="range" className="range-input w-full h-1.5 bg-[var(--surface2)] rounded-lg appearance-none cursor-pointer" min="100" max="4000" defaultValue="1240" />
                            <div className="flex justify-between text-[10px] text-[var(--ink3)] mt-2 font-bold uppercase tracking-tighter">
                                <span>Sparse</span>
                                <span>Saturation</span>
                            </div>
                        </div>
                    </div>
                </div>
            </div>

            {error && (
                <div className="flex items-center gap-3 p-4 bg-[var(--red-bg)] border border-[color-mix(in_srgb,var(--red)_35%,transparent)] rounded-xl text-[var(--red)]">
                    <AlertCircle className="w-5 h-5 flex-shrink-0" />
                    <div className="text-sm font-medium">{error}</div>
                </div>
            )}

            {result && (
                <div className="premium-card !bg-black !border-[var(--line)] overflow-hidden">
                    <div className="flex items-center justify-between mb-4 pb-2 border-b border-[var(--line)]">
                        <div className="flex items-center gap-2">
                            <CheckCircle2 className="w-4 h-4 text-[var(--accent)]" />
                            <h4 className="text-[11px] font-bold text-[var(--ink4)] tracking-widest uppercase">System Output</h4>
                        </div>
                        <div className="text-[10px] font-mono text-neutral-600">config_v3.xml</div>
                    </div>
                    <div className="max-h-[300px] overflow-y-auto no-scrollbar">
                        <pre className="text-xs text-[var(--accent)] whitespace-pre-wrap font-mono p-2">
                            {result}
                        </pre>
                    </div>
                </div>
            )}
        </div>
    );
};

export default ScenarioBuilder;
