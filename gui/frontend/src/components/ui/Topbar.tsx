import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import axios from 'axios';
import { Download, FileUp, Menu, Moon, SlidersHorizontal, Sun } from 'lucide-react';
import { BACKEND_URL } from '../../config';
import type { Theme } from '../../lib/theme';
import CesLogo from '../brand/CesLogo';

interface TopbarProps {
    breadcrumb: string[];
    theme: Theme;
    onToggleTheme: () => void;
    onExport?: () => void;
    onImport?: () => void;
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

export const RuntimeStatusPill: React.FC = () => {
    const [status, setStatus] = useState<RuntimeStatus | null>(null);
    const [reachable, setReachable] = useState(false);

    useEffect(() => {
        let cancelled = false;

        const load = async () => {
            try {
                const resp = await axios.get(`${BACKEND_URL}/api/runtime/status`);
                if (!cancelled) {
                    setStatus(resp.data as RuntimeStatus);
                    setReachable(true);
                }
            } catch {
                if (!cancelled) setReachable(false);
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
    const workers = runtime?.workers ?? 0;
    const healthy = reachable && runtime?.redis === 'healthy' && runtime?.engine_status === 'healthy';
    const state = !reachable ? 'offline' : healthy ? 'healthy' : 'degraded';
    const label = !reachable
        ? 'Backend offline'
        : healthy ? 'Backend connected' : 'Backend degraded';
    const title = reachable
        ? [
            `Backend: ${backend?.name || 'CES Backend'}`,
            `Instance: ${backend?.instance_id || 'unknown'}`,
            `Host: ${backend?.hostname || 'unknown'}`,
            `Redis: ${runtime?.redis || 'unknown'}`,
            `Execution engine: ${runtime?.engine || runtime?.mode || 'unknown'} (${runtime?.engine_status || 'unknown'})`,
            `Image: ${runtime?.default_image || 'unknown'}${runtime?.image_present === true ? ' (present)' : runtime?.image_present === false ? ' (missing)' : ''}`,
            `Remote ready targets: ${readyTargets.length}`,
            `Workers: ${workers}`,
        ].join('\n')
        : 'CES backend is not reachable';

    return (
        <div
            className={`status-pill status-pill-${state}`}
            title={title}
            aria-label="CES runtime status"
            data-state={state}
        >
            <span className="status-pill-dot" aria-hidden="true" />
            <span className="hidden sm:inline">{label}</span>
            {reachable && backend?.hostname && (
                <span className="hidden xl:inline max-w-[160px] truncate opacity-80">{backend.hostname}</span>
            )}
            <span aria-hidden="true" className="hidden sm:inline opacity-60">·</span>
            <span className="hidden sm:inline">{workers} {workers === 1 ? 'worker' : 'workers'}</span>
            <span className="sr-only sm:hidden">{label}, {workers} {workers === 1 ? 'worker' : 'workers'}</span>
        </div>
    );
};

const Topbar: React.FC<TopbarProps> = ({
    breadcrumb,
    theme,
    onToggleTheme,
    onExport,
    onImport,
    onToggleSidebar,
    onToggleControlPanel,
    sidebarOpen = false,
    controlPanelOpen = false,
}) => {
    const darkMode = theme === 'dark';
    return (
        <header className="app-topbar h-[var(--header-h)] border-b flex items-center gap-3 px-3 md:px-5 justify-between shrink-0 z-20">
            <div className="flex items-center gap-3 min-w-0">
                {onToggleSidebar && (
                    <button
                        type="button"
                        onClick={onToggleSidebar}
                        className="icon-button icon-button-ghost"
                        aria-label="Toggle navigation"
                        aria-expanded={sidebarOpen}
                        aria-controls="primary-navigation"
                    >
                        <Menu className="w-5 h-5" aria-hidden="true" />
                    </button>
                )}
                <Link to="/scenario" className="flex items-center min-h-[44px] no-underline" aria-label="CES home">
                    <CesLogo size={30} />
                </Link>
                <span className="hidden md:inline text-[var(--line2)]" aria-hidden="true">/</span>
                <nav className="hidden md:flex items-center gap-2 text-[14px] text-[var(--ink3)] min-w-0" aria-label="Breadcrumb">
                    {breadcrumb.map((item, i) => (
                        <React.Fragment key={`${item}-${i}`}>
                            <span
                                className={`truncate ${i === breadcrumb.length - 1 ? 'text-[var(--ink)] font-semibold' : ''}`}
                                aria-current={i === breadcrumb.length - 1 ? 'page' : undefined}
                            >
                                {item}
                            </span>
                            {i < breadcrumb.length - 1 && <span className="text-[var(--line2)]" aria-hidden="true">/</span>}
                        </React.Fragment>
                    ))}
                </nav>
            </div>

            <div className="flex items-center gap-2 shrink-0">
                <RuntimeStatusPill />
                <button
                    type="button"
                    onClick={onToggleTheme}
                    className="icon-button"
                    title={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
                    aria-label={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
                >
                    {darkMode ? <Sun className="w-[18px] h-[18px]" aria-hidden="true" /> : <Moon className="w-[18px] h-[18px]" aria-hidden="true" />}
                </button>
                {onImport && (
                    <button
                        type="button"
                        onClick={onImport}
                        className="icon-button hidden sm:inline-flex"
                        title="Import scenario"
                        aria-label="Import portable scenario configuration"
                    >
                        <FileUp className="w-[18px] h-[18px]" aria-hidden="true" />
                    </button>
                )}
                {onExport && (
                    <button
                        type="button"
                        onClick={onExport}
                        className="btn-level-2 inline-flex items-center gap-2 h-10 px-3 sm:px-4 rounded-[var(--radius)] text-[14px]"
                        title="Export scenario"
                        aria-label="Export portable scenario configuration"
                    >
                        <Download className="w-4 h-4" aria-hidden="true" />
                        <span className="hidden sm:inline">Export</span>
                    </button>
                )}
                {onToggleControlPanel && (
                    <button
                        type="button"
                        onClick={onToggleControlPanel}
                        className="icon-button"
                        aria-label="Toggle run settings"
                        aria-expanded={controlPanelOpen}
                        aria-controls="run-controls"
                    >
                        <SlidersHorizontal className="w-[18px] h-[18px]" aria-hidden="true" />
                    </button>
                )}
            </div>
        </header>
    );
};

export default Topbar;
