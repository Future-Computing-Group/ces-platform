import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { ChevronRight, Download, FileUp, BarChart3, Menu, SlidersHorizontal, Server, AlertTriangle, Moon, Sun } from 'lucide-react';
import { BACKEND_URL } from '../../config';
import type { Theme } from '../../lib/theme';

interface TopbarProps {
    breadcrumb: string[];
    theme: Theme;
    onToggleTheme: () => void;
    nodeInfo?: string;
    onExport?: () => void;
    onImport?: () => void;
    onResults?: () => void;
    onToggleSidebar?: () => void;
    onToggleControlPanel?: () => void;
    sidebarOpen?: boolean;
    controlPanelOpen?: boolean;
}

interface RuntimeStatus {
    backend?: {
        name?: string;
        instance_id?: string;
        hostname?: string;
        started_at?: string;
    };
    runtime?: {
        redis?: string;
        workers?: number;
        docker?: string;
        mode?: string;
        engine?: string;
        engine_status?: string;
        image_present?: boolean | null;
        default_image?: string;
    };
    remote_targets?: Array<{
        target?: string;
        runtime?: string;
        status?: string;
        prepared_at?: string;
    }>;
}

const RuntimeStatusPill: React.FC = () => {
    const [status, setStatus] = useState<RuntimeStatus | null>(null);
    const [reachable, setReachable] = useState(false);

    useEffect(() => {
        let cancelled = false;

        const load = async () => {
            try {
                const resp = await axios.get(`${BACKEND_URL}/api/runtime/status`);
                const data = resp.data as RuntimeStatus;

                if (!cancelled) {
                    setStatus(data);
                    setReachable(true);
                }
            } catch {
                if (!cancelled) {
                    setReachable(false);
                }
            }
        };

        load();
        const interval = window.setInterval(load, 15000);
        return () => {
            cancelled = true;
            window.clearInterval(interval);
        };
    }, []);

    const runtime = status?.runtime;
    const backend = status?.backend;
    const readyTargets = status?.remote_targets || [];
    const healthy = reachable && runtime?.redis === 'healthy' && runtime?.engine_status === 'healthy';
    const tone = !reachable ? 'border-red-400/40 text-red-500 bg-red-500/10' : healthy ? 'border-emerald-500/30 text-emerald-600 bg-emerald-500/10' : 'border-amber-500/35 text-amber-600 bg-amber-500/10';
    const title = reachable
        ? [
            `Backend: ${backend?.name || 'CES Backend'}`,
            `Instance: ${backend?.instance_id || 'unknown'}`,
            `Host: ${backend?.hostname || 'unknown'}`,
            `Redis: ${runtime?.redis || 'unknown'}`,
            `Execution engine: ${runtime?.engine || runtime?.mode || 'unknown'} (${runtime?.engine_status || 'unknown'})`,
            `Image: ${runtime?.default_image || 'unknown'}${runtime?.image_present === true ? ' (present)' : runtime?.image_present === false ? ' (missing)' : ''}`,
            `Remote ready targets: ${readyTargets.length}`,
            `Workers: ${runtime?.workers ?? 0}`,
        ].join('\n')
        : 'CES backend is not reachable';

    return (
        <div
            className={`hidden lg:flex items-center gap-1.5 px-2 py-1 border rounded-md text-[10px] ${tone}`}
            title={title}
            aria-label="CES runtime status"
        >
            {reachable ? <Server className="w-3.5 h-3.5" /> : <AlertTriangle className="w-3.5 h-3.5" />}
            <span className="max-w-[150px] truncate">{backend?.hostname || 'backend offline'}</span>
            <span className="text-[var(--ink4)]">·</span>
            <span>{runtime?.workers ?? 0} workers</span>
        </div>
    );
};

const Topbar: React.FC<TopbarProps> = ({
    breadcrumb,
    theme,
    onToggleTheme,
    nodeInfo,
    onExport,
    onImport,
    onResults,
    onToggleSidebar,
    onToggleControlPanel,
    sidebarOpen = false,
    controlPanelOpen = false,
}) => {
    const darkMode = theme === 'dark';
    return (
        <header className="app-topbar h-12 border-b flex items-center px-3 md:px-4 justify-between shrink-0 z-20">
            <div className="flex items-center gap-2">
                {/* Mobile hamburger menu */}
                {onToggleSidebar && (
                    <button
                        onClick={onToggleSidebar}
                        className="h-7 w-7 flex items-center justify-center rounded-md text-[var(--ink2)] hover:bg-[var(--surface2)] transition-colors"
                        aria-label="Toggle navigation"
                        aria-expanded={sidebarOpen}
                        aria-controls="primary-navigation"
                    >
                        <Menu className="w-4 h-4" />
                    </button>
                )}
                <nav className="flex items-center gap-1.5 text-[11px] text-[var(--ink3)]" aria-label="Breadcrumb">
                    {breadcrumb.map((item, i) => (
                        <React.Fragment key={i}>
                            <span className={i === breadcrumb.length - 1 ? "text-[var(--ink)] font-medium" : ""}>{item}</span>
                            {i < breadcrumb.length - 1 && <ChevronRight className="w-3 h-3 text-[var(--ink4)]" />}
                        </React.Fragment>
                    ))}
                </nav>
            </div>

            <div className="flex items-center gap-2">
                <button
                    onClick={onToggleTheme}
                    className="h-7 px-2 border border-[var(--line)] rounded-md text-[var(--ink2)] hover:bg-[var(--surface2)] transition-colors flex items-center gap-1.5"
                    title={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
                    aria-label={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
                >
                    {darkMode ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
                    <span className="hidden md:inline text-[10px] font-semibold">
                        {darkMode ? 'Light' : 'Dark'}
                    </span>
                </button>
                <RuntimeStatusPill />
                {nodeInfo && (
                    <div className="flex items-center gap-1.5 px-2.5 py-1 bg-[var(--accent-soft)] border border-[var(--accent-line)] rounded-full text-[11px] text-[var(--accent)]">
                        <div className="w-1.5 h-1.5 rounded-full bg-[var(--accent)] animate-pulse" />
                        {nodeInfo}
                    </div>
                )}
                <div className="hidden xl:flex items-center gap-2 text-[10px] text-[var(--ink3)]">
                    <span className="h-1.5 w-1.5 rounded-full bg-[var(--accent-strong)]" />
                    University of Oulu · Center for Applied Computing · Future Computing Group
                </div>
                <div className="flex items-center gap-1.5 ml-2">
                    {onExport && (
                        <button
                            onClick={onExport}
                            className="h-7 w-7 border border-[var(--line)] rounded-md text-[var(--ink2)] hover:bg-[var(--surface2)] transition-colors flex items-center justify-center"
                            title="Export configuration"
                            aria-label="Export portable scenario configuration"
                        >
                            <Download className="w-3.5 h-3.5" />
                        </button>
                    )}
                    {onImport && (
                        <button
                            onClick={onImport}
                            className="h-7 w-7 border border-[var(--line)] rounded-md text-[var(--ink2)] hover:bg-[var(--surface2)] transition-colors flex items-center justify-center"
                            title="Import configuration"
                            aria-label="Import portable scenario configuration"
                        >
                            <FileUp className="w-3.5 h-3.5" />
                        </button>
                    )}
                    {onResults && (
                        <button
                            onClick={onResults}
                            className="h-7 px-3 bg-[var(--accent-deep)] text-white rounded-md text-[11px] font-semibold hover:opacity-90 transition-opacity flex items-center gap-1.5"
                        >
                            <BarChart3 className="w-3.5 h-3.5" />
                            Results
                        </button>
                    )}
                    {/* Mobile control panel toggle */}
                    {onToggleControlPanel && (
                        <button
                            onClick={onToggleControlPanel}
                            className="h-7 w-7 flex items-center justify-center rounded-md text-[var(--ink2)] hover:bg-[var(--surface2)] transition-colors"
                            aria-label="Toggle run settings"
                            aria-expanded={controlPanelOpen}
                            aria-controls="run-controls"
                        >
                            <SlidersHorizontal className="w-4 h-4" />
                        </button>
                    )}
                </div>
            </div>
        </header>
    );
};

export default Topbar;
