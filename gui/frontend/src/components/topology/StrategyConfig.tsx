import type { SharedConfig } from '../../App';

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

interface Option { id: string; label: string }

const LINK_OPTIONS: Option[] = [
    { id: 'tree', label: 'Spanning tree' },
    { id: 'mesh', label: 'Distance mesh' },
];

const PLACEMENT_OPTIONS: Option[] = [
    { id: 'degree', label: 'Degree-based' },
    { id: 'random', label: 'Random' },
];

function Segmented({ id, label, help, options, value, onChange }: {
    id: string;
    label: string;
    help: string;
    options: Option[];
    value: string;
    onChange: (value: string) => void;
}) {
    return (
        <div className="flex flex-col gap-2">
            <div id={id} className="text-[13px] font-semibold text-[var(--ink)]">{label}</div>
            <div role="group" aria-labelledby={id} className="segmented-control self-start">
                {options.map(opt => (
                    <button
                        key={opt.id}
                        type="button"
                        onClick={() => onChange(opt.id)}
                        aria-pressed={value === opt.id}
                        className={`segmented-item ${value === opt.id ? 'active' : ''}`}
                    >
                        {opt.label}
                    </button>
                ))}
            </div>
            <p className="text-[12px] text-[var(--ink4)] m-0">{help}</p>
        </div>
    );
}

export default function StrategyConfig({ sharedConfig, setSharedConfig }: Props) {
    return (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
            <Segmented
                id="link-strategy-label"
                label="Links between access points"
                help="How access points are connected."
                options={LINK_OPTIONS}
                value={sharedConfig.linkStrategy}
                onChange={linkStrategy => setSharedConfig(prev => ({ ...prev, linkStrategy }))}
            />
            <Segmented
                id="placement-strategy-label"
                label="Server placement"
                help="How Edge servers are assigned to access points."
                options={PLACEMENT_OPTIONS}
                value={sharedConfig.placementStrategy}
                onChange={placementStrategy => setSharedConfig(prev => ({ ...prev, placementStrategy }))}
            />
        </div>
    );
}
