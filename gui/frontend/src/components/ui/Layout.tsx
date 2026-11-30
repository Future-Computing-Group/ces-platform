import React, { useState, useCallback, useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import Topbar from './Topbar';
import Sidebar from './Sidebar';
import ControlPanel from './ControlPanel';
import type { SharedConfig, ActiveJob, UserNotice } from '../../App';
import { applyTheme, getInitialTheme, type Theme } from '../../lib/theme';
import type { EvidenceState } from '../../scenario/submission';

interface LayoutProps {
    children: React.ReactNode;
    sharedConfig: SharedConfig;
    setSharedConfig: React.Dispatch<React.SetStateAction<SharedConfig>>;
    activeCount: number;
    activeJob: ActiveJob | null;
    running: boolean;
    onStart: () => void;
    onStop: () => void;
    isSubmitting: boolean;
    evidenceState: EvidenceState;
    onVerify: () => Promise<unknown>;
    notice: UserNotice | null;
    onDismissNotice: () => void;
    onExport: () => void;
    onImport: () => void;
}

const ROUTE_LABELS: Record<string, string[]> = {
    '/scenario/infrastructure': ['Scenario', 'Infrastructure'],
    '/scenario/workload': ['Scenario', 'Workload'],
    '/scenario/placement': ['Scenario', 'Placement & SLOs'],
    '/scenario/economics': ['Scenario', 'Economics & carbon'],
    '/scenario/review': ['Scenario', 'Review & run'],
    '/config/compute': ['Compute targets'],
    '/workflows': ['Scientific workflows'],
    '/results/charts': ['Active runs'],
    '/results/history': ['Run history'],
    '/results/evaluation': ['Evaluation'],
    '/compare': ['Compare runs'],
};

/** Human-readable breadcrumb for the current route. */
export function breadcrumbFor(pathname: string): string[] {
    const path = pathname.replace(/\/+$/, '') || '/';
    if (ROUTE_LABELS[path]) return ROUTE_LABELS[path];
    if (path === '/' || path.startsWith('/scenario')) return ['Scenario'];
    const run = path.match(/^\/simulations\/([^/]+)/);
    if (run) return ['Runs', decodeURIComponent(run[1])];
    const segments = path.split('/').filter(Boolean);
    return segments.map(s => s.charAt(0).toUpperCase() + s.slice(1).replace(/-/g, ' '));
}

/** Returns true when viewport matches the given media query. */
function useMediaQuery(query: string): boolean {
    const [matches, setMatches] = useState(() => {
        if (typeof window === 'undefined') return false;
        return window.matchMedia(query).matches;
    });

    useEffect(() => {
        if (typeof window === 'undefined') return;
        const mql = window.matchMedia(query);
        const handler = (e: MediaQueryListEvent) => setMatches(e.matches);
        mql.addEventListener('change', handler);
        setMatches(mql.matches);
        return () => mql.removeEventListener('change', handler);
    }, [query]);

    return matches;
}

const Layout: React.FC<LayoutProps> = ({
    children,
    sharedConfig,
    setSharedConfig,
    activeCount,
    activeJob,
    running,
    onStart,
    onStop,
    isSubmitting,
    evidenceState,
    onVerify,
    notice,
    onDismissNotice,
    onExport,
    onImport,
}) => {
    const location = useLocation();
    const breadcrumb = breadcrumbFor(location.pathname);

    // Three persistent columns need enough room for scientific forms and the
    // topology canvas. At compact laptop/tablet widths, drawers preserve a
    // usable main workspace instead of squeezing it below 500 px.
    const isDesktop = useMediaQuery('(min-width: 1180px)');
    const [sidebarOpen, setSidebarOpen] = useState(false);
    const [controlPanelOpen, setControlPanelOpen] = useState(false);
    const [theme, setTheme] = useState<Theme>(() => getInitialTheme());
    const anyDrawerOpen = sidebarOpen || controlPanelOpen;

    // Close drawers on route change (mobile navigation)
    useEffect(() => {
        setSidebarOpen(false);
        setControlPanelOpen(false);
    }, [location.pathname]);

    useEffect(() => {
        applyTheme(theme);
    }, [theme]);

    useEffect(() => {
        if (!anyDrawerOpen) return;
        const closeOnEscape = (event: KeyboardEvent) => {
            if (event.key === 'Escape') {
                setSidebarOpen(false);
                setControlPanelOpen(false);
            }
        };
        window.addEventListener('keydown', closeOnEscape);
        return () => window.removeEventListener('keydown', closeOnEscape);
    }, [anyDrawerOpen]);

    const closeSidebar = useCallback(() => setSidebarOpen(false), []);
    const closeControlPanel = useCallback(() => setControlPanelOpen(false), []);
    const toggleTheme = useCallback(() => setTheme(prev => prev === 'dark' ? 'light' : 'dark'), []);

    return (
        <div className="app-shell flex flex-col h-screen w-screen overflow-hidden">
            <a href="#main-content" className="skip-link">Skip to main content</a>
            <Topbar
                breadcrumb={breadcrumb}
                theme={theme}
                onToggleTheme={toggleTheme}
                onToggleSidebar={!isDesktop ? () => { setSidebarOpen(v => !v); setControlPanelOpen(false); } : undefined}
                onToggleControlPanel={!isDesktop ? () => { setControlPanelOpen(v => !v); setSidebarOpen(false); } : undefined}
                sidebarOpen={sidebarOpen}
                controlPanelOpen={controlPanelOpen}
                onExport={onExport}
                onImport={onImport}
            />
            <div className="flex flex-1 overflow-hidden relative">
                {/* Mobile backdrop */}
                {!isDesktop && (
                    <button
                        type="button"
                        aria-label="Close open panel"
                        aria-hidden={!anyDrawerOpen}
                        tabIndex={anyDrawerOpen ? 0 : -1}
                        className={`mobile-backdrop ${anyDrawerOpen ? 'open' : ''}`}
                        onClick={() => { closeSidebar(); closeControlPanel(); }}
                    />
                )}

                {/* Sidebar */}
                {isDesktop ? (
                    <Sidebar activeCount={activeCount} />
                ) : (
                    <div
                        className={`mobile-drawer-left ${sidebarOpen ? 'open' : ''}`}
                        aria-hidden={!sidebarOpen}
                    >
                        <Sidebar activeCount={activeCount} onNavigate={closeSidebar} />
                    </div>
                )}

                {/* Main content */}
                <main id="main-content" tabIndex={-1} className="app-main flex-1 min-w-0 overflow-y-auto page-transition px-4 py-5 md:px-8 md:py-7">
                    {children}
                </main>

                {/* Control Panel */}
                {isDesktop ? (
                    <ControlPanel
                        sharedConfig={sharedConfig}
                        setSharedConfig={setSharedConfig}
                        activeCount={activeCount}
                        activeJob={activeJob}
                        running={running}
                        onStart={onStart}
                        onStop={onStop}
                        isSubmitting={isSubmitting}
                        evidenceState={evidenceState}
                        onVerify={onVerify}
                        notice={notice}
                        onDismissNotice={onDismissNotice}
                    />
                ) : (
                    <div
                        className={`mobile-drawer-right ${controlPanelOpen ? 'open' : ''}`}
                        aria-hidden={!controlPanelOpen}
                    >
                        <ControlPanel
                            sharedConfig={sharedConfig}
                            setSharedConfig={setSharedConfig}
                            activeCount={activeCount}
                            activeJob={activeJob}
                            running={running}
                            onStart={onStart}
                            onStop={onStop}
                            isSubmitting={isSubmitting}
                            evidenceState={evidenceState}
                            onVerify={onVerify}
                            notice={notice}
                            onDismissNotice={onDismissNotice}
                        />
                    </div>
                )}
            </div>
        </div>
    );
};

export default Layout;
