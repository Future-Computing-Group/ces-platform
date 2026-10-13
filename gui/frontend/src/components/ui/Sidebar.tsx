import { NavLink } from 'react-router-dom';
import {
    BarChart3,
    Layers,
    Smartphone,
    Tag,
    PlayCircle,
    History,
    Activity,
    LineChart,
    Zap,
    FlaskConical,
} from 'lucide-react';

interface SidebarProps {
    activeCount: number;
    onNavigate?: () => void;
}

interface NavigationItem {
    label: string;
    path: string;
    icon: typeof BarChart3;
    end?: boolean;
    badge?: number;
}

interface NavigationGroup {
    label: string;
    items: NavigationItem[];
}

const Sidebar = ({ activeCount, onNavigate }: SidebarProps) => {
    const groups: NavigationGroup[] = [
        {
            label: 'CONFIGURE',
            items: [
                { label: 'Scenario', path: '/scenario', icon: Layers, end: true },
                { label: 'Devices', path: '/config/devices', icon: Smartphone },
                { label: 'Pricing', path: '/config/pricing', icon: Tag },
                { label: 'Workloads', path: '/config/tasks', icon: BarChart3 },
                { label: 'Compute', path: '/config/compute', icon: Zap },
            ]
        },
        {
            label: 'RUN',
            items: [
                { label: 'Scientific Workflows', path: '/workflows', icon: FlaskConical },
                { label: 'Active Runs', path: '/results/charts', icon: PlayCircle, badge: activeCount },
                { label: 'Run History', path: '/results/history', icon: History },
            ]
        },
        {
            label: 'ANALYZE',
            items: [
                { label: 'Evaluation', path: '/results/evaluation', icon: LineChart },
                { label: 'Compare', path: '/compare', icon: Activity },
            ]
        }
    ];

    return (
        <aside className="app-sidebar w-full md:w-[216px] border-r flex flex-col h-full shrink-0 z-20" aria-label="Application navigation">
            <div className="px-3.5 py-4 border-b border-[var(--line)] flex flex-col gap-3 shrink-0">
                <div className="flex items-center gap-3">
                    <div className="oulu-mark w-8 h-8 flex items-center justify-center overflow-hidden shrink-0 rounded-md">
                        <img src="/ces.svg" alt="CES" className="w-full h-full object-contain" />
                    </div>
                    <div>
                        <div className="text-[15px] font-semibold text-[var(--ink)] leading-tight">CES</div>
                        <div className="text-[9px] text-[var(--ink3)] leading-tight">Continuum Ecosystem Simulator</div>
                    </div>
                </div>
            </div>

            <nav id="primary-navigation" className="flex-1 overflow-y-auto p-2 pt-3 no-scrollbar" aria-label="Primary">
                {groups.map((group, idx) => (
                    <section key={group.label} className="mb-5 last:mb-0" aria-labelledby={`nav-group-${idx}`}>
                        <h2 id={`nav-group-${idx}`} className="section-label px-3 mb-1.5">
                            {group.label}
                        </h2>
                        <div className="space-y-0.5">
                            {group.items.map((item) => (
                                <NavLink
                                    key={item.path}
                                    to={item.path}
                                    end={item.end}
                                    onClick={onNavigate}
                                    className={({ isActive }) => `
                    flex items-center gap-2.5 px-3 py-2.5 rounded-md text-[12.5px] transition-all relative
                    ${isActive ? 'nav-link-active' : 'nav-link-idle'}
                  `}
                                >
                                    {({ isActive }) => (
                                        <>
                                            <item.icon className={`w-3.5 h-3.5 ${isActive ? 'text-[var(--accent-strong)]' : 'opacity-55'}`} />
                                            <span>{item.label}</span>
                                            {item.badge !== undefined && item.badge > 0 && (
                                                <span className={`ml-auto text-[10px] font-medium px-1.5 py-0.2 rounded-full border ${isActive
                                                    ? 'bg-white/10 text-white border-white/20'
                                                    : 'bg-[var(--surface2)] text-[var(--ink3)] border-[var(--line)]'
                                                    }`}>
                                                    {item.badge}
                                                </span>
                                            )}
                                        </>
                                    )}
                                </NavLink>
                            ))}
                        </div>
                    </section>
                ))}
            </nav>
        </aside>
    );
};

export default Sidebar;
