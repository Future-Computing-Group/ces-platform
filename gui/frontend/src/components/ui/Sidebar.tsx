import { NavLink } from 'react-router-dom';
import {
    Activity,
    FlaskConical,
    History,
    LineChart,
    PlayCircle,
    Route,
    Server,
    type LucideIcon,
} from 'lucide-react';

interface SidebarProps {
    activeCount: number;
    onNavigate?: () => void;
}

interface NavigationItem {
    label: string;
    path: string;
    icon: LucideIcon;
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
                { label: 'Scenario', path: '/scenario', icon: Route },
                { label: 'Compute targets', path: '/config/compute', icon: Server },
            ],
        },
        {
            label: 'RUN',
            items: [
                { label: 'Scientific workflows', path: '/workflows', icon: FlaskConical },
                { label: 'Active runs', path: '/results/charts', icon: PlayCircle, badge: activeCount },
                { label: 'Run history', path: '/results/history', icon: History },
            ],
        },
        {
            label: 'ANALYZE',
            items: [
                { label: 'Evaluation', path: '/results/evaluation', icon: LineChart },
                { label: 'Compare runs', path: '/compare', icon: Activity },
            ],
        },
    ];

    return (
        <aside
            className="app-sidebar w-full md:w-[var(--nav-w)] border-r flex flex-col h-full shrink-0 z-20"
            aria-label="Application navigation"
        >
            <nav id="primary-navigation" className="flex-1 overflow-y-auto px-3 py-5 no-scrollbar" aria-label="Primary">
                {groups.map((group, idx) => (
                    <section key={group.label} className="mb-6 last:mb-0" aria-labelledby={`nav-group-${idx}`}>
                        <h2 id={`nav-group-${idx}`} className="section-label px-3 mb-2">
                            {group.label}
                        </h2>
                        <div className="flex flex-col gap-0.5">
                            {group.items.map((item) => (
                                <NavLink
                                    key={item.path}
                                    to={item.path}
                                    end={item.end}
                                    onClick={onNavigate}
                                    className={({ isActive }) => `flex items-center gap-2.5 min-h-[44px] px-3 rounded-[var(--radius)] text-[14px] transition-colors ${isActive ? 'nav-link-active' : 'nav-link-idle'}`}
                                >
                                    <item.icon className="w-[18px] h-[18px] shrink-0" aria-hidden="true" />
                                    <span className="truncate">{item.label}</span>
                                    {item.badge !== undefined && item.badge > 0 && (
                                        <span className="nav-badge" aria-label={`${item.badge} active`}>{item.badge}</span>
                                    )}
                                </NavLink>
                            ))}
                        </div>
                    </section>
                ))}
            </nav>
            <div className="px-6 py-4 border-t border-[var(--line)] text-[12px] leading-5 text-[var(--ink4)]">
                <div className="font-semibold text-[var(--ink3)]">Future Computing Group</div>
                <div>University of Oulu</div>
            </div>
        </aside>
    );
};

export default Sidebar;
