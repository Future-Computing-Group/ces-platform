import type { SharedConfig } from '../../App';

interface Props {
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
}

export default function StrategyConfig({ sharedConfig, setSharedConfig }: Props) {
    const updateConfig = (key: keyof SharedConfig, value: any) => {
        setSharedConfig(prev => ({ ...prev, [key]: value }));
    };

    return (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-8">
            {/* Link Strategy */}
            <div className="space-y-4">
                <div className="section-label">Link Strategy</div>
                <div className="field-panel p-4 flex flex-wrap items-center gap-2">
                    {[
                        { id: 'tree', label: 'Spanning Tree' },
                        { id: 'mesh', label: 'Distance Mesh' }
                    ].map((opt) => (
                        <button
                            key={opt.id}
                            type="button"
                            onClick={() => updateConfig('linkStrategy', opt.id)}
                            className={`choice-button ${sharedConfig.linkStrategy === opt.id ? 'choice-button-active' : ''}`}
                        >
                            {opt.label}
                        </button>
                    ))}
                </div>
                <p className="text-[10px] text-[var(--ink3)] italic">Determines the network connectivity pattern between Access Points.</p>
            </div>

            {/* Placement Strategy */}
            <div className="space-y-4">
                <div className="section-label">Server Placement Strategy</div>
                <div className="field-panel p-4 flex flex-wrap items-center gap-2">
                    {[
                        { id: 'degree', label: 'Degree-based' },
                        { id: 'random', label: 'Random' }
                    ].map((opt) => (
                        <button
                            key={opt.id}
                            type="button"
                            onClick={() => updateConfig('placementStrategy', opt.id)}
                            className={`choice-button ${sharedConfig.placementStrategy === opt.id ? 'choice-button-active' : ''}`}
                        >
                            {opt.label}
                        </button>
                    ))}
                </div>
                <p className="text-[10px] text-[var(--ink3)] italic">Determines how Edge Servers are distributed across available Access Points.</p>
            </div>
        </div>
    );
}
