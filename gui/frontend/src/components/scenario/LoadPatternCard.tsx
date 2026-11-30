import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { SharedConfig } from '../../App';

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

type Point = { time: string; val: number };

export const LOAD_PATTERN_OPTIONS: Array<{ value: string; label: string }> = [
    { value: 'steady', label: 'Steady (constant)' },
    { value: 'ramp_up', label: 'Ramp up' },
    { value: 'ramp_down', label: 'Ramp down' },
    { value: 'burst', label: 'Temporal bursts' },
    { value: 'sustained_overload', label: 'Sustained overload' },
    { value: 'sawtooth', label: 'Sawtooth' },
    { value: 'peak_hours', label: 'Peak hours' },
    { value: 'random', label: 'Stochastic' },
];

/** Relative load multiplier over the run, used only for the preview chart. */
export function getPatternPreviewData(pattern: string): Point[] {
    switch (pattern) {
        case 'ramp_up':
            return [{ time: '0%', val: 0.25 }, { time: '25%', val: 0.5 }, { time: '50%', val: 0.75 }, { time: '100%', val: 1.0 }];
        case 'ramp_down':
            return [{ time: '0%', val: 1.0 }, { time: '25%', val: 0.75 }, { time: '50%', val: 0.5 }, { time: '100%', val: 0.25 }];
        case 'burst':
            return [
                { time: '0%', val: 1.0 }, { time: '20%', val: 1.0 }, { time: '21%', val: 3.0 }, { time: '40%', val: 3.0 },
                { time: '41%', val: 1.0 }, { time: '60%', val: 1.0 }, { time: '61%', val: 3.0 }, { time: '80%', val: 3.0 },
                { time: '81%', val: 1.0 }, { time: '100%', val: 1.0 },
            ];
        case 'sustained_overload':
            return [
                { time: '0%', val: 1.0 }, { time: '10%', val: 1.0 }, { time: '11%', val: 3.0 },
                { time: '90%', val: 3.0 }, { time: '91%', val: 1.0 }, { time: '100%', val: 1.0 },
            ];
        case 'sawtooth':
            return [
                { time: '0%', val: 0.5 }, { time: '12.5%', val: 1.5 }, { time: '25%', val: 0.5 }, { time: '37.5%', val: 1.5 },
                { time: '50%', val: 0.5 }, { time: '62.5%', val: 1.5 }, { time: '75%', val: 0.5 }, { time: '100%', val: 1.5 },
            ];
        case 'peak_hours':
            return [
                { time: '0%', val: 0.3 }, { time: '15%', val: 1.5 }, { time: '30%', val: 0.8 }, { time: '45%', val: 0.6 },
                { time: '60%', val: 1.2 }, { time: '75%', val: 1.8 }, { time: '90%', val: 0.5 }, { time: '100%', val: 0.3 },
            ];
        case 'random':
            return [
                { time: '0%', val: 0.7 }, { time: '15%', val: 1.3 }, { time: '30%', val: 0.9 }, { time: '45%', val: 1.5 },
                { time: '60%', val: 0.5 }, { time: '75%', val: 1.2 }, { time: '90%', val: 0.8 }, { time: '100%', val: 1.4 },
            ];
        default:
            return [{ time: '0%', val: 1.0 }, { time: '100%', val: 1.0 }];
    }
}

const LoadPatternCard = ({ sharedConfig, setSharedConfig }: Props) => (
    <section className="premium-card" aria-labelledby="load-pattern-heading">
        <h2 id="load-pattern-heading" className="card-title">Load pattern</h2>
        <p className="card-subtitle">How the arrival rate changes over the run, relative to the base load.</p>
        <div className="mt-4 flex flex-col gap-3">
            <label htmlFor="scenario-load-pattern" className="sr-only">Load pattern</label>
            <select
                id="scenario-load-pattern"
                value={sharedConfig.loadPattern}
                onChange={(e) => setSharedConfig(prev => ({ ...prev, loadPattern: e.target.value }))}
                className="field-input"
            >
                {LOAD_PATTERN_OPTIONS.map(option => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                ))}
            </select>
            <div className="h-36 w-full bg-[var(--bg3)] rounded-[var(--radius)] border border-[var(--line)] p-2">
                <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={getPatternPreviewData(sharedConfig.loadPattern)}>
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} />
                        <XAxis dataKey="time" hide />
                        <YAxis hide domain={[0, 3.5]} />
                        <Tooltip
                            contentStyle={{ backgroundColor: 'var(--surface)', border: '1px solid var(--line)', borderRadius: '8px', fontSize: '12px', color: 'var(--ink)' }}
                            labelStyle={{ display: 'none' }}
                            formatter={(value) => [`${(Number(value) * 100).toFixed(0)}% of base load`, 'Load']}
                        />
                        <Area
                            type="monotone"
                            dataKey="val"
                            stroke="var(--accent-deep)"
                            fill="var(--accent-deep)"
                            fillOpacity={0.18}
                            strokeWidth={2}
                        />
                    </AreaChart>
                </ResponsiveContainer>
            </div>
        </div>
    </section>
);

export default LoadPatternCard;
