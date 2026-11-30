import { useEffect, useMemo, useRef, useState, useLayoutEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { XAxis, YAxis, CartesianGrid, Tooltip as RechartsTooltip, ResponsiveContainer, AreaChart, Area } from 'recharts';
import { ArrowLeft, CheckCircle2, XCircle, Loader2, Clock, Layers, Server, Tag, Timer, Smartphone, Square, ChevronDown, ChevronRight, Activity, TrendingUp, Terminal, Copy, Check, Download, ArrowDown, RotateCcw, CloudOff, WifiOff } from 'lucide-react';
import axios from 'axios';
import { BACKEND_URL } from '../config';

interface MetricPoint {
  sim_time: number;
  edge_profit: number | null;
  marginal_profit: number | null;
  cumulative_net_profit: number | null;
  user_utility: number | null;
  active_ues: number | null;
}

interface FailureDiagnosis {
  code: string;
  cause: string;
  suggested_fix: string;
  stage: string;
  certainty: 'confirmed' | 'possible' | 'unknown';
  evidence: string[];
}

interface FailureOverview {
  failure: FailureDiagnosis;
  collected_at?: string;
  capture?: { remote_logs?: string; collection_errors?: string[] };
}

interface StreamFrame {
  type: 'log' | 'metrics' | 'state';
  message?: string;
  sim_time?: number;
  edge_profit?: number;
  marginal_profit?: number;
  cumulative_net_profit?: number;
  user_utility?: number;
  active_ues?: number;
  // Full metrics fields from Java METRICS line
  tasks_sent?: number;
  tasks_failed?: number;
  offloaded_tasks?: number;
  executed_count?: number;
  execution_delay?: number;
  waiting_time?: number;
  energy_wh?: number;
  energy_cloud_wh?: number;
  energy_edge_wh?: number;
  energy_mist_wh?: number;
  avg_cpu_usage?: number;
  avg_cpu_usage_edge?: number;
  tasks_cloud?: number;
  tasks_cloud_ok?: number;
  tasks_edge?: number;
  tasks_edge_ok?: number;
  tasks_mist?: number;
  tasks_mist_ok?: number;
  network_usage?: number;
  total_network_traffic_mb?: number;
  avg_bandwidth_mbps?: number;
  progress?: number;
  status?: string;
  failure?: FailureDiagnosis;
}

interface SummaryMetrics {
  totalTasks: number;
  tasksSuccessful: number;
  tasksFailedDelay: number;
  tasksFailed: number;
  avgExecutionDelay: number;
  avgWaitingTime: number;
  totalWaitingTime: number;
  totalExecutionDelay: number;
  energyConsumption: number;
  edgeEnergyConsumption: number;
  avgEnergyPerNode: number;
  successRate: number;
  totalProfit?: number;
  marginalProfit?: number;
  cumulativeNetProfit?: number;
  userUtility?: number;
  activeUes?: number;
  avgCpuUsage: number;
  avgCpuUsageEdge: number;
  networkUsage: number;
  totalNetworkTraffic: number;
  avgBandwidth: number;
  orchestration: string;
  algorithm: string;
  edgeDeviceCount: number;
}

interface ExperimentMeta {
  id: string;
  status: string;
  config: Record<string, any>;
  created_at?: string;
  started_at?: string;
  completed_at?: string;
  container_log_file?: string;
  artifacts_dir?: string;
  queue_job_status?: string | null;
  queue_position?: number | null;
  active_workers?: number;
}

function normalizeStatus(raw?: string | null): string {
  const normalized = String(raw || '').trim().toUpperCase();
  if (!normalized || normalized === 'UNKNOWN' || normalized === 'UNDEFINED' || normalized === 'NULL') {
    return 'QUEUED';
  }
  return normalized;
}

function formatDate(dateStr?: string): string {
  if (!dateStr) return '--';
  try {
    const d = new Date(dateStr);
    return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  } catch { return dateStr; }
}

function statusColor(s: string): string {
  switch (s.toLowerCase()) {
    case 'completed': return 'bg-[var(--accent-soft)] text-[var(--accent)] border-[var(--accent-line)]';
    case 'running': return 'bg-[var(--blue-bg)] text-[var(--accent-strong)] border-[var(--blue-line)]';
    case 'failed': return 'bg-[var(--red-bg)] text-[var(--red)] border-[color-mix(in_srgb,var(--red)_35%,transparent)]';
    case 'cancelled': return 'bg-[var(--surface2)] text-[var(--ink4)] border-[var(--line)]';
    case 'aborted': return 'bg-[var(--surface2)] text-[var(--ink4)] border-[var(--line)]';
    default: return 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border-[var(--accent-line)]';
  }
}

function formatCurrency(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return '--';
  return value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** Derive full SummaryMetrics from a raw WS metrics frame. */
function summaryFromFrame(f: StreamFrame, prev: SummaryMetrics | null): SummaryMetrics {
  const totalTasks = f.tasks_sent ?? prev?.totalTasks ?? 0;
  const tasksFailed = f.tasks_failed ?? prev?.tasksFailedDelay ?? 0;
  const tasksSuccessful = Math.max(0, totalTasks - tasksFailed);
  const successRate = totalTasks > 0 ? (tasksSuccessful / totalTasks) * 100 : 0;
  const totalExecDelay = f.execution_delay ?? prev?.totalExecutionDelay ?? 0;
  const totalWait = f.waiting_time ?? prev?.totalWaitingTime ?? 0;
  const avgExecDelay = tasksSuccessful > 0 ? totalExecDelay / tasksSuccessful : 0;
  const avgWait = tasksSuccessful > 0 ? totalWait / tasksSuccessful : 0;
  return {
    totalTasks,
    tasksSuccessful,
    tasksFailedDelay: tasksFailed,
    tasksFailed,
    avgExecutionDelay: avgExecDelay,
    avgWaitingTime: avgWait,
    totalWaitingTime: totalWait,
    totalExecutionDelay: totalExecDelay,
    energyConsumption: f.energy_wh ?? prev?.energyConsumption ?? 0,
    edgeEnergyConsumption: f.energy_edge_wh ?? prev?.edgeEnergyConsumption ?? 0,
    avgEnergyPerNode: 0,
    successRate,
    totalProfit: f.cumulative_net_profit ?? f.edge_profit ?? prev?.totalProfit,
    marginalProfit: f.marginal_profit ?? prev?.marginalProfit,
    cumulativeNetProfit: f.cumulative_net_profit ?? f.edge_profit ?? prev?.cumulativeNetProfit,
    userUtility: f.user_utility ?? prev?.userUtility,
    activeUes: f.active_ues ?? prev?.activeUes,
    avgCpuUsage: f.avg_cpu_usage ?? prev?.avgCpuUsage ?? 0,
    avgCpuUsageEdge: f.avg_cpu_usage_edge ?? prev?.avgCpuUsageEdge ?? 0,
    networkUsage: f.network_usage ?? prev?.networkUsage ?? 0,
    totalNetworkTraffic: f.total_network_traffic_mb ?? prev?.totalNetworkTraffic ?? 0,
    avgBandwidth: f.avg_bandwidth_mbps ?? prev?.avgBandwidth ?? 0,
    orchestration: prev?.orchestration ?? '',
    algorithm: prev?.algorithm ?? '',
    edgeDeviceCount: prev?.edgeDeviceCount ?? 0,
  };
}

function upsertMetricPoint(prev: MetricPoint[], point: MetricPoint): MetricPoint[] {
  const next = [...prev];
  const idx = next.findIndex(p => p.sim_time === point.sim_time);
  if (idx >= 0) {
    next[idx] = point;
  } else {
    next.push(point);
  }
  next.sort((a, b) => a.sim_time - b.sim_time);
  return next.slice(-2000);
}

function formatDuration(start?: string, end?: string): string {
  if (!start) return '--';
  const startTime = new Date(start).getTime();
  const endTime = end ? new Date(end).getTime() : Date.now();
  const diff = Math.max(0, endTime - startTime);

  const h = Math.floor(diff / 3600000);
  const m = Math.floor((diff % 3600000) / 60000);
  const s = Math.floor((diff % 60000) / 1000);

  if (h > 0) return `${h}h ${m}m ${s}s`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function StatusIcon({ status }: { status: string }) {
  switch (status.toLowerCase()) {
    case 'completed': return <CheckCircle2 className="w-3.5 h-3.5 text-[var(--accent)]" />;
    case 'running': return <Loader2 className="w-3.5 h-3.5 text-[var(--accent-strong)] animate-spin" />;
    case 'failed': return <XCircle className="w-3.5 h-3.5 text-[var(--red)]" />;
    default: return <Clock className="w-3.5 h-3.5 text-[var(--accent-strong)]" />;
  }
}

export default function SimulationDetail() {
  const { id } = useParams<{ id: string }>();
  const [metrics, setMetrics] = useState<MetricPoint[]>([]);
  const [logs, setLogs] = useState<string[]>([]);
  const [status, setStatus] = useState<string>('QUEUED');
  const [meta, setMeta] = useState<ExperimentMeta | null>(null);
  const [summary, setSummary] = useState<SummaryMetrics | null>(null);
  const [profitData, setProfitData] = useState<{ time: number; profit: number }[]>([]);
  const [loading, setLoading] = useState(true);
  const [stopping, setStopping] = useState(false);
  const [elapsedTime, setElapsedTime] = useState<string>('--');
  const [showSecondaryMetrics, setShowSecondaryMetrics] = useState(true);
  const [copied, setCopied] = useState(false);
  const [isAtBottom, setIsAtBottom] = useState(true);
  const [downloadingZip, setDownloadingZip] = useState(false);
  const [downloadingConfig, setDownloadingConfig] = useState(false);
  const [downloadingDiagnostics, setDownloadingDiagnostics] = useState(false);
  const [diagnosticsError, setDiagnosticsError] = useState<string | null>(null);
  const [failureOverview, setFailureOverview] = useState<FailureOverview | null>(null);
  const [failureCollectionError, setFailureCollectionError] = useState(false);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [containerLogPath, setContainerLogPath] = useState<string>('');
  const [artifactsDir, setArtifactsDir] = useState<string>('');
  const [wsConnState, setWsConnState] = useState<'connecting' | 'open' | 'reconnecting' | 'closed'>('connecting');
  const [reconnectAttempt, setReconnectAttempt] = useState<number>(0);
  const [hasReceivedFrame, setHasReceivedFrame] = useState<boolean>(false);
  const [noTelemetryNotice, setNoTelemetryNotice] = useState<boolean>(false);
  const wsRef = useRef<WebSocket | null>(null);
  const statusRef = useRef<string>('QUEUED');
  const logsEndRef = useRef<HTMLDivElement | null>(null);
  const logsContainerRef = useRef<HTMLDivElement | null>(null);
  // Track scroll intent with ref to avoid re-render loops
  const isAtBottomRef = useRef(true);
  const hasReceivedFrameRef = useRef<boolean>(false);
  const reconnectAttemptRef = useRef<number>(0);
  const reconnectTimerRef = useRef<number | null>(null);
  const noTelemetryTimerRef = useRef<number | null>(null);

  // Detect whether this job runs on a remote cluster (Puhti/Mahti/etc.) rather than locally.
  // Remote/detached jobs never stream logs or METRICS through Redis, so the GUI must show a
  // graceful "no live telemetry" notice instead of empty panels.
  const remoteInfo = useMemo(() => {
    const cfg = meta?.config || {};
    const bt = (cfg.backend_target && typeof cfg.backend_target === 'object') ? cfg.backend_target : {};
    const targetName: string = String(cfg.target_name ?? bt.name ?? bt.targetName ?? '').trim();
    const targetHost: string = String(cfg.target_host ?? bt.targetHost ?? bt.host ?? '').trim();
    const runtime: string = String(cfg.container_runtime ?? bt.containerRuntime ?? '').trim().toLowerCase();
    const scheduler: string = String(cfg.remote_scheduler ?? bt.remoteScheduler ?? '').trim().toLowerCase();
    const containerId = String((meta as any)?.container_id ?? '').trim();
    const remoteJobId = containerId.startsWith('slurm:') ? containerId.slice('slurm:'.length).trim() : '';
    const lowerTarget = targetName.toLowerCase();
    const looksRemote = Boolean(
      (targetName && lowerTarget !== 'local machine' && lowerTarget !== 'local' && lowerTarget !== 'n/a') ||
      targetHost ||
      runtime === 'apptainer' ||
      scheduler === 'slurm' ||
      remoteJobId
    );
    return {
      isRemote: looksRemote,
      targetName: targetName || (looksRemote ? 'Remote Cluster' : 'Local Machine'),
      targetHost,
      runtime,
      scheduler,
      remoteJobId,
    };
  }, [meta]);

  const scrollToBottom = () => {
    if (logsEndRef.current) {
      logsEndRef.current.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
    setIsAtBottom(true);
    isAtBottomRef.current = true;
  };

  const handleScroll = () => {
    if (!logsContainerRef.current) return;
    const { scrollTop, scrollHeight, clientHeight } = logsContainerRef.current;
    // Threshold (50px): detect if user is near the bottom to enable sticky scroll
    const atBottom = scrollHeight - scrollTop - clientHeight < 50;
    setIsAtBottom(atBottom);
    isAtBottomRef.current = atBottom;
  };

  // Auto-scroll only when new logs arrive AND user is at bottom
  // Using useLayoutEffect for synchronous scroll snapping before repaint
  useLayoutEffect(() => {
    if (isAtBottomRef.current && logsContainerRef.current) {
      logsContainerRef.current.scrollTop = logsContainerRef.current.scrollHeight;
    }
  }, [logs]); // Trigger on logs change

  useEffect(() => {
    statusRef.current = status;
  }, [status]);

  useEffect(() => {
    setFailureOverview(null);
    setFailureCollectionError(false);
  }, [id]);

  useEffect(() => {
    if (!id || status !== 'FAILED') return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let attempts = 0;
    const fetchFailure = async () => {
      attempts += 1;
      try {
        const response = await axios.get(`${BACKEND_URL}/api/queue/${id}/failure-diagnostics`);
        if (cancelled) return;
        if (response.data?.status === 'ready' && response.data.data?.failure) {
          setFailureOverview(response.data.data as FailureOverview);
          setFailureCollectionError(false);
          return;
        }
      } catch {
        if (cancelled) return;
      }
      if (attempts < 5) timer = setTimeout(() => void fetchFailure(), 5000);
      else setFailureCollectionError(true);
    };
    void fetchFailure();
    return () => { cancelled = true; if (timer) clearTimeout(timer); };
  }, [id, status, reloadNonce]);

  const handleDownload = async () => {
    if (!id || downloadingZip) return;
    setDownloadingZip(true);
    try {
      const response = await axios.get(`${BACKEND_URL}/api/queue/${id}/download`, {
        responseType: 'blob',
      });

      // Get checksum from header and log it
      const checksum = response.headers['x-checksum-sha256'];
      if (checksum) {
        setLogs(prev => [...prev, `Download complete. SHA256: ${checksum}`]);
      }

      // Create download link
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `eisim_simulation_${id}.zip`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (e: any) {
      const errorMsg = e.response?.data?.detail || 'Failed to download results';
      setLogs(prev => [...prev, `Download error: ${errorMsg}`]);
    } finally {
      setDownloadingZip(false);
    }
  };

  const handleDownloadConfig = async () => {
    if (!id || downloadingConfig) return;
    setDownloadingConfig(true);
    try {
      const response = await axios.get(`${BACKEND_URL}/api/queue/${id}/config`, {
        responseType: 'blob',
      });
      const checksum = response.headers['x-checksum-sha256'];
      if (checksum) {
        setLogs(prev => [...prev, `Config downloaded. SHA256: ${checksum}`]);
      }
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `eisim_config_${id}.json`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (e: any) {
      const errorMsg = e.response?.data?.detail || 'Failed to download config';
      setLogs(prev => [...prev, `Config download error: ${errorMsg}`]);
    } finally {
      setDownloadingConfig(false);
    }
  };

  const handleDownloadDiagnostics = async () => {
    if (!id || downloadingDiagnostics) return;
    setDownloadingDiagnostics(true);
    setDiagnosticsError(null);
    try {
      const response = await axios.get(`${BACKEND_URL}/api/queue/${id}/diagnostics`, {
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([response.data], { type: 'application/json' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = `ces-diagnostics-${id}.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch {
      setDiagnosticsError('Diagnostic download failed. Check the backend connection and retry.');
    } finally {
      setDownloadingDiagnostics(false);
    }
  };

  const copyLogs = () => {
    const text = logs.join('\n');
    navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleRefresh = () => {
    if (refreshing) return;
    setRefreshing(true);
    setReloadNonce(v => v + 1);
  };

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    // Reset per-connection state so manual refresh re-evaluates telemetry availability.
    hasReceivedFrameRef.current = false;
    reconnectAttemptRef.current = 0;
    setHasReceivedFrame(false);
    setReconnectAttempt(0);
    setNoTelemetryNotice(false);

    const fetchAll = async () => {
      setLoading(true);
      try {
        // Single consolidated endpoint for initial hydration
        const resp = await axios.get(`${BACKEND_URL}/api/queue/${id}/snapshot`).catch(() => null);
        if (cancelled || !resp?.data) return;

        const snap = resp.data;

        // Meta
        if (snap.meta) {
          setMeta(snap.meta as ExperimentMeta);
          setStatus(normalizeStatus(snap.meta.status));
          setContainerLogPath(String(snap.meta.container_log_file || ''));
          setArtifactsDir(String(snap.meta.artifacts_dir || ''));
        }

        // Logs
        if (snap.logs) setLogs(snap.logs);

        // Summary (KPI cards)
        if (snap.summary) setSummary(snap.summary as SummaryMetrics);

        // Objectives timeseries (chart data)
        if (snap.objectives?.length) {
          const mapped = snap.objectives.map((d: any) => ({
            sim_time: d.sim_time,
            edge_profit: d.edge_profit ?? null,
            marginal_profit: d.marginal_profit ?? null,
            cumulative_net_profit: d.cumulative_net_profit ?? null,
            user_utility: d.user_utility ?? null,
            active_ues: d.active_ues ?? null,
          }));
          mapped.sort((a: MetricPoint, b: MetricPoint) => a.sim_time - b.sim_time);
          setMetrics(mapped);
        }

        // Profit
        if (snap.profit?.length) {
          setProfitData(snap.profit);
          const lastP = snap.profit[snap.profit.length - 1]?.profit;
          if (lastP != null) {
            setSummary(prev => prev ? { ...prev, totalProfit: lastP } : null);
          }
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    fetchAll();

    const wsUrl = BACKEND_URL.replace(/^http/, 'ws').replace(/\/$/, '') + `/ws/simulations/${id}`;
    const MAX_RECONNECT_ATTEMPTS = 3;
    const NO_TELEMETRY_TIMEOUT_MS = 5000;

    const refreshFinalSnapshots = async () => {
      try {
        const resp = await axios.get(`${BACKEND_URL}/api/queue/${id}/snapshot`).catch(() => null);
        if (cancelled || !resp?.data) return;
        const snap = resp.data;
        if (snap.summary) setSummary(snap.summary as SummaryMetrics);
        if (snap.profit?.length) {
          setProfitData(snap.profit);
          const lastP = snap.profit[snap.profit.length - 1]?.profit;
          if (lastP != null) setSummary(prev => prev ? { ...prev, totalProfit: lastP } : prev);
        }
        if (snap.objectives?.length) {
          const mapped = snap.objectives.map((d: any) => ({
            sim_time: d.sim_time,
            edge_profit: d.edge_profit ?? null,
            marginal_profit: d.marginal_profit ?? null,
            cumulative_net_profit: d.cumulative_net_profit ?? null,
            user_utility: d.user_utility ?? null,
            active_ues: d.active_ues ?? null,
          }));
          mapped.sort((a: MetricPoint, b: MetricPoint) => a.sim_time - b.sim_time);
          setMetrics(mapped);
        }
      } catch { /* best-effort */ }
    };

    const armNoTelemetryTimer = () => {
      if (noTelemetryTimerRef.current) {
        clearTimeout(noTelemetryTimerRef.current);
      }
      noTelemetryTimerRef.current = window.setTimeout(() => {
        if (!cancelled && !hasReceivedFrameRef.current) {
          setNoTelemetryNotice(true);
        }
      }, NO_TELEMETRY_TIMEOUT_MS);
    };

    const handleFrame = (event: MessageEvent) => {
      let frame: StreamFrame;
      try {
        frame = JSON.parse(event.data);
      } catch {
        return;
      }
      if (!hasReceivedFrameRef.current) {
        hasReceivedFrameRef.current = true;
        setHasReceivedFrame(true);
        setNoTelemetryNotice(false);
        if (noTelemetryTimerRef.current) {
          clearTimeout(noTelemetryTimerRef.current);
          noTelemetryTimerRef.current = null;
        }
      }
      if (frame.type === 'metrics' && frame.sim_time !== undefined) {
        setMetrics(prev => upsertMetricPoint(prev, {
          sim_time: frame.sim_time!,
          edge_profit: frame.edge_profit ?? null,
          marginal_profit: frame.marginal_profit ?? null,
          cumulative_net_profit: frame.cumulative_net_profit ?? null,
          user_utility: frame.user_utility ?? null,
          active_ues: frame.active_ues ?? null,
        }));
        if (frame.tasks_sent !== undefined || frame.energy_wh !== undefined) {
          setSummary(prev => summaryFromFrame(frame, prev));
        }
      } else if (frame.type === 'log' && frame.message) {
        setLogs(prev => [...prev, frame.message!]);
      } else if (frame.type === 'state' && frame.status) {
        const nextStatus = normalizeStatus(frame.status);
        setStatus(nextStatus);
        if (frame.failure) setFailureOverview({ failure: frame.failure });
        const st = nextStatus.toLowerCase();
        if (st === 'completed' || st === 'failed' || st === 'cancelled') {
          void refreshFinalSnapshots();
        }
      }
    };

    const connect = () => {
      if (cancelled) return;
      setWsConnState(reconnectAttemptRef.current > 0 ? 'reconnecting' : 'connecting');
      armNoTelemetryTimer();

      let ws: WebSocket;
      try {
        ws = new WebSocket(wsUrl);
      } catch {
        scheduleReconnect();
        return;
      }
      wsRef.current = ws;

      ws.onopen = () => {
        if (cancelled) return;
        setWsConnState('open');
        reconnectAttemptRef.current = 0;
        setReconnectAttempt(0);
      };
      ws.onmessage = handleFrame;
      ws.onerror = () => {
        // ws.onclose is called right after; let reconnect logic run there.
      };
      ws.onclose = () => {
        if (cancelled) return;
        const st = statusRef.current;
        const stillLive = st === 'RUNNING' || st === 'QUEUED';
        if (stillLive && reconnectAttemptRef.current < MAX_RECONNECT_ATTEMPTS) {
          scheduleReconnect();
        } else {
          setWsConnState('closed');
          if (stillLive) setStatus('DISCONNECTED');
        }
      };
    };

    const scheduleReconnect = () => {
      reconnectAttemptRef.current += 1;
      setReconnectAttempt(reconnectAttemptRef.current);
      setWsConnState('reconnecting');
      const backoffMs = Math.min(8000, 500 * Math.pow(2, reconnectAttemptRef.current));
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = window.setTimeout(() => {
        if (!cancelled) connect();
      }, backoffMs);
    };

    connect();

    return () => {
      cancelled = true;
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      if (noTelemetryTimerRef.current) {
        clearTimeout(noTelemetryTimerRef.current);
        noTelemetryTimerRef.current = null;
      }
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) wsRef.current.close();
    };
  }, [id, reloadNonce]);

  // Periodic meta poll for remote/detached jobs that don't stream telemetry.
  // Keeps status fresh (running → completed/failed) so the UI exits the "running" state
  // without requiring the user to manually refresh.
  useEffect(() => {
    if (!id) return;
    const st = status.toLowerCase();
    const isLive = st === 'running' || st === 'queued';
    if (!isLive) return;
    // Only poll for remote jobs or when we've concluded no telemetry is flowing.
    if (!remoteInfo.isRemote && !noTelemetryNotice) return;

    let cancelled = false;
    const pollMeta = async () => {
      try {
        const resp = await axios.get(`${BACKEND_URL}/api/queue/${id}`).catch(() => null);
        if (cancelled || !resp?.data) return;
        setMeta(resp.data as ExperimentMeta);
        const nextStatus = normalizeStatus(resp.data.status);
        setStatus(nextStatus);
      } catch { /* best-effort */ }
    };
    const handle = window.setInterval(pollMeta, 10000);
    return () => {
      cancelled = true;
      clearInterval(handle);
    };
  }, [id, status, remoteInfo.isRemote, noTelemetryNotice]);

  useEffect(() => {
    if (!loading) setRefreshing(false);
  }, [loading]);

  // Terminal-state fallback: re-fetch snapshot once on completion to ensure final data
  useEffect(() => {
    if (!id) return;
    const st = status.toLowerCase();
    const terminal = st === 'completed' || st === 'failed' || st === 'cancelled' || st === 'aborted';
    if (!terminal || summary) return;

    let cancelled = false;
    const fetchFinal = async () => {
      try {
        const resp = await axios.get(`${BACKEND_URL}/api/queue/${id}/snapshot`).catch(() => null);
        if (cancelled || !resp?.data) return;
        if (resp.data.summary) setSummary(resp.data.summary as SummaryMetrics);
        if (resp.data.profit?.length) setProfitData(resp.data.profit);
      } catch { /* best-effort */ }
    };
    void fetchFinal();
    return () => { cancelled = true; };
  }, [id, status, summary]);

  useEffect(() => {
    if (!meta?.started_at || status.toLowerCase() !== 'running') {
      if (meta?.started_at) {
        setElapsedTime(formatDuration(meta.started_at, meta.completed_at));
      }
      return;
    }

    const interval = setInterval(() => {
      setElapsedTime(formatDuration(meta.started_at));
    }, 1000);

    return () => clearInterval(interval);
  }, [meta?.started_at, meta?.completed_at, status]);

  const profitSeries = metrics
    .filter(m => m.cumulative_net_profit != null || m.edge_profit != null || m.marginal_profit != null)
    .map(m => ({
    time: m.sim_time,
    profit: m.cumulative_net_profit ?? m.edge_profit ?? m.marginal_profit ?? 0
  }));
  const chartProfitSeries = profitSeries.length > 0 ? profitSeries : profitData;
  
  const config = meta?.config || {};

  const totalProfitValue =
    summary?.totalProfit
    ?? summary?.cumulativeNetProfit
    ?? (chartProfitSeries.length > 0 ? chartProfitSeries[chartProfitSeries.length - 1].profit : 0);

  const kpiCards = [
    {
      label: 'Cumulative Net Profit',
      value: totalProfitValue != null ? `$${formatCurrency(totalProfitValue)}` : '--',
      sub: 'Total Economic Gain',
      color: totalProfitValue >= 0 ? 'text-[var(--accent)]' : 'text-[var(--red)]'
    },
    {
      label: 'Job Success',
      value: summary ? `${(summary.successRate ?? 0).toFixed(1)}%` : '--',
      sub: `${(summary?.tasksSuccessful ?? 0).toLocaleString()} / ${(summary?.totalTasks ?? 0).toLocaleString()}`,
      color: 'text-[var(--accent)]'
    },
    {
      label: 'Avg Latency',
      value: summary ? `${(summary.avgExecutionDelay ?? 0).toFixed(3)}s` : '--',
      sub: 'Per Task',
      color: 'text-[var(--ink)]'
    },
    {
      label: 'Energy Cons.',
      value: summary ? `${(summary.energyConsumption ?? 0).toFixed(2)} Wh` : '--',
      sub: 'Infrastructure Total',
      color: 'text-[var(--ink)]'
    },
    {
      label: 'Avg CPU Usage',
      value: summary ? `${(summary.avgCpuUsage ?? 0).toFixed(2)}%` : '--',
      sub: 'Average CPU usage (%)',
      color: 'text-[var(--ink)]'
    },
  ];

  const handleStopCurrentSimulation = async () => {
    if (!id || stopping) return;
    setStopping(true);
    try {
      const resp = await axios.post(`${BACKEND_URL}/api/queue/${id}/stop`);
      if (resp.data?.status === 'success') {
        setStatus('CANCELLED');
        setLogs(prev => [...prev, 'Simulation stopped by user.']);
        if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.close();
        }
      }
    } catch {
      setLogs(prev => [...prev, 'Failed to stop simulation.']);
    } finally {
      setStopping(false);
    }
  };

  const labelClasses = "text-[var(--ink2)] text-[10px] mb-2 block uppercase tracking-widest font-bold";

  if (loading) {
    return (
      <div className="flex-1 flex items-center justify-center p-8">
        <div className="flex flex-col items-center gap-4">
          <div className="w-10 h-10 rounded-full border-2 border-[var(--accent-line)] border-t-[var(--accent-strong)] animate-spin" />
          <p className="text-[var(--ink2)] text-sm font-bold uppercase tracking-widest">Hydrating Session Data...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-[1680px] mx-auto pb-20 px-3">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-start justify-between gap-6">
        <div>
          <Link to="/results/history" className="inline-flex items-center gap-2 text-[var(--ink3)] hover:text-[var(--accent-strong)] text-[10px] font-bold uppercase tracking-widest mb-4 transition-all group">
            <ArrowLeft className="w-3.5 h-3.5 group-hover:-translate-x-1 transition-transform" />
            Deployment Registry
          </Link>
          <div className="flex items-center gap-4">
            <h1 className="text-3xl font-semibold text-[var(--ink)] tracking-tighter">
              Session <span className="font-mono text-[var(--accent)]">{id?.substring(0, 12)}</span>
            </h1>
            <div className={`px-3 py-1 rounded-full text-[10px] font-black uppercase tracking-widest border flex items-center gap-2 ${statusColor(status)}`}>
              <StatusIcon status={status} />
              {status}
            </div>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-x-8 gap-y-2">
            <div className="text-[var(--ink3)] text-xs font-medium">
              Initialized: <span className="text-[var(--ink)] font-bold ml-1">{formatDate(meta?.created_at)}</span>
            </div>
            {meta?.started_at && (
              <div className="flex items-center gap-2 text-[var(--accent)] text-xs font-bold">
                <Timer className="w-3.5 h-3.5" />
                <span className="uppercase tracking-widest text-[10px] opacity-60">Runtime:</span>
                {elapsedTime}
              </div>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <button
            onClick={handleRefresh}
            disabled={refreshing}
            className="flex items-center gap-2 px-4 py-3 btn-level-2 text-[11px] font-black uppercase tracking-widest rounded-xl transition-all"
          >
            {refreshing ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <RotateCcw className="w-4 h-4" />
            )}
            {refreshing ? 'Refreshing...' : 'Refresh'}
          </button>
          {status.toLowerCase() === 'completed' && (
            <>
            <button
              onClick={handleDownload}
              disabled={downloadingZip}
              className="flex items-center gap-2 px-6 py-3 btn-level-1 text-[11px] font-black uppercase tracking-widest rounded-xl transition-all"
            >
              {downloadingZip ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Download className="w-4 h-4" />
              )}
              {downloadingZip ? 'Downloading...' : 'Download Results'}
            </button>
            <button
              onClick={handleDownloadConfig}
              disabled={downloadingConfig}
              className="flex items-center gap-2 px-4 py-3 btn-level-2 text-[11px] font-black uppercase tracking-widest rounded-xl transition-all"
            >
              {downloadingConfig ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <ArrowDown className="w-4 h-4" />
              )}
              {downloadingConfig ? 'Downloading...' : 'Download Config'}
            </button>
            </>
          )}
          {(status.toLowerCase() === 'running' || status.toLowerCase() === 'queued') && (
            <button
              onClick={handleStopCurrentSimulation}
              disabled={stopping}
              className="flex items-center gap-2 px-6 py-3 btn-level-3-destructive text-[11px] font-black uppercase tracking-widest rounded-xl transition-all"
            >
              <Square className="w-4 h-4 fill-current" />
              {stopping ? 'Stopping...' : 'Abort Session'}
            </button>
          )}
        </div>
      </div>

      {status === 'FAILED' && (
        <section aria-label="Run failure diagnosis" className="premium-card border border-[color-mix(in_srgb,var(--red)_35%,transparent)] p-5 space-y-3">
          <h2 className="text-base font-semibold text-[var(--ink)]">Run failed</h2>
          {failureOverview ? (
            <>
              <p className="text-sm text-[var(--ink)]">{failureOverview.failure.cause}</p>
              <p className="text-sm text-[var(--ink2)]"><strong>Suggested fix: </strong>{failureOverview.failure.suggested_fix}</p>
              <p className="text-xs text-[var(--ink3)]">
                {failureOverview.failure.certainty === 'confirmed' ? 'Identified from runtime evidence' : failureOverview.failure.certainty === 'possible' ? 'Possible cause; verification needed' : 'Cause not identified from available evidence'}
                {failureOverview.collected_at && ` · Captured ${formatDate(failureOverview.collected_at)}`}
              </p>
              <details className="text-sm text-[var(--ink2)]">
                <summary className="cursor-pointer">Failure evidence</summary>
                <pre className="mt-2 whitespace-pre-wrap break-words text-xs font-mono">{failureOverview.failure.evidence.join('\n') || 'No runtime failure details were available.'}</pre>
              </details>
              {failureOverview.capture?.remote_logs?.startsWith('unavailable') && <p className="text-xs text-[var(--ink3)]">Remote log collection was unavailable. This diagnosis uses the evidence already captured by the backend.</p>}
            </>
          ) : (
            <p role="status" className="text-sm text-[var(--ink2)]">{failureCollectionError ? 'Automatic diagnostics are temporarily unavailable. Use Refresh to retry; the run remains failed.' : 'Collecting failure diagnostics automatically…'}</p>
          )}
        </section>
      )}

      {/* Configuration Matrix */}
      <div className="flex flex-wrap gap-2">
        {config.topology && (
          <span className="pill-secondary inline-flex items-center gap-1.5 shadow-sm">
            <Layers className="w-3 h-3 opacity-70 text-[var(--accent)]" /> {config.topology === 'C' ? 'Centralized' : config.topology === 'H' ? 'Hybrid' : 'Decentralized'}
          </span>
        )}
        {config.server_count && (
          <span className="pill-secondary inline-flex items-center gap-1.5 shadow-sm">
            <Server className="w-3 h-3 opacity-70 text-[var(--accent)]" /> {config.server_count} NODES
          </span>
        )}
        {config.pricing_model && (
          <span className="soft-chip flex items-center gap-1.5 shadow-sm">
            <Tag className="w-3 h-3 opacity-40" /> {config.pricing_model}
          </span>
        )}
        {config.device_count && (
          <span className="pill-secondary inline-flex items-center gap-1.5 shadow-sm">
            <Smartphone className="w-3 h-3 opacity-70 text-[var(--accent)]" /> {config.device_count} UEs
          </span>
        )}
        {config.load_pattern && (
          <span className="soft-chip flex items-center gap-1.5 shadow-sm">
            <Activity className="w-3 h-3 opacity-40" /> {config.load_pattern.replace('_', ' ')}
          </span>
        )}
        {remoteInfo.isRemote && (
          <span
            className="px-2 py-0.5 rounded-md text-[10px] font-black uppercase tracking-widest border bg-purple-500/10 text-purple-700 dark:text-purple-300 border-purple-500/30 inline-flex items-center gap-1.5"
            title={remoteInfo.targetHost ? `Remote: ${remoteInfo.targetHost}` : remoteInfo.targetName}
            data-testid="remote-target-badge"
          >
            <Server className="w-3 h-3" />
            {remoteInfo.targetName.toUpperCase()}
          </span>
        )}
      </div>

      {/* Connection / telemetry notices */}
      {(() => {
        const live = status.toLowerCase() === 'running' || status.toLowerCase() === 'queued';
        if (wsConnState === 'reconnecting' && live) {
          return (
            <div
              data-testid="ws-reconnecting"
              className="premium-card !p-3 border-[color-mix(in_srgb,var(--warning)_40%,transparent)] bg-[var(--warning-bg)] flex items-center gap-3"
            >
              <Loader2 className="w-4 h-4 animate-spin text-[var(--warning-ink)]" />
              <div className="text-xs text-[var(--warning-ink)]">
                <span className="font-bold">Reconnecting telemetry stream…</span>{' '}
                attempt {reconnectAttempt} of 3
              </div>
            </div>
          );
        }
        if (wsConnState === 'closed' && live) {
          return (
            <div
              data-testid="ws-disconnected"
              className="premium-card !p-3 border-[color-mix(in_srgb,var(--red)_35%,transparent)] bg-[var(--red-bg)] flex items-center gap-3"
            >
              <WifiOff className="w-4 h-4 text-[var(--red)]" />
              <div className="text-xs text-[var(--red)] font-medium">
                Telemetry stream disconnected. Use Refresh to retry, or check the backend.
              </div>
            </div>
          );
        }
        if (live && remoteInfo.isRemote && noTelemetryNotice && !hasReceivedFrame) {
          return (
            <div
              data-testid="remote-no-telemetry"
              className="premium-card !p-4 border-purple-500/30 bg-purple-500/5 flex items-start gap-3"
            >
              <CloudOff className="w-5 h-5 text-purple-600 dark:text-purple-300 mt-0.5" />
              <div className="text-xs leading-relaxed">
                <div className="font-bold text-purple-800 dark:text-purple-200">
                  Remote Cluster — Live Telemetry Not Available
                </div>
                <div className="text-[var(--ink2)] mt-1">
                  This job is running on{' '}
                  <span className="font-mono font-bold">{remoteInfo.targetName}</span>
                  {remoteInfo.scheduler ? ` via ${remoteInfo.scheduler.toUpperCase()}` : ''} in detached mode.
                  Results will appear here once the job completes and is synced back.
                  Status is polled every 10s.
                </div>
              </div>
            </div>
          );
        }
        return null;
      })()}

      {/* KPI HUD */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-4">
        {kpiCards.map(card => (
          <div key={card.label} className="premium-card !p-5 relative overflow-hidden group">
            <div className="absolute -bottom-1 -right-1 p-2 opacity-[0.02] group-hover:scale-125 transition-transform"><Activity className="w-12 h-12" /></div>
            <p className="text-[var(--ink3)] text-[10px] font-black uppercase tracking-widest mb-1 opacity-75">{card.label}</p>
            <p className={`text-2xl font-black ${card.color || 'text-[var(--ink)]'} tracking-tighter`}>{card.value}</p>
            {card.sub && <p className="text-[10px] text-[var(--ink3)] mt-1 font-bold italic opacity-75 truncate">{card.sub}</p>}
          </div>
        ))}
      </div>

      {/* Secondary Metrics Collapse */}
      {summary && (
        <div className="premium-card !p-0 overflow-hidden">
          <button
            onClick={() => setShowSecondaryMetrics(!showSecondaryMetrics)}
            className="w-full flex items-center justify-between p-4 hover:bg-[var(--surface2)] transition-all bg-[var(--surface2)]"
          >
            <div className="flex items-center gap-3">
              <div className="w-6 h-6 rounded bg-[var(--bg)] flex items-center justify-center">
                {showSecondaryMetrics ? <ChevronDown className="w-3.5 h-3.5 text-[var(--ink2)]" /> : <ChevronRight className="w-3.5 h-3.5 text-[var(--ink2)]" />}
              </div>
              <span className="text-xs font-black text-[var(--ink)] uppercase tracking-widest">Extended Resource Telemetry</span>
            </div>
            <div className="text-[10px] font-bold text-[var(--ink3)] uppercase tracking-widest opacity-60">
              {showSecondaryMetrics ? 'Hide Details' : 'Show Details'}
            </div>
          </button>

          {showSecondaryMetrics && (
            <div className="p-6 border-t border-[var(--line)] grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-6 bg-[var(--surface)]">
              {/* CPU */}
              <div>
                <label className={labelClasses}>Average CPU usage (%)</label>
                <p className="text-xl font-black text-[var(--ink)]">{(summary.avgCpuUsage || 0).toFixed(1)}%</p>
              </div>
              <div>
                <label className={labelClasses}>Average CPU usage (Edge) (%)</label>
                <p className="text-xl font-black text-[var(--accent)]">{(summary.avgCpuUsageEdge || 0).toFixed(1)}%</p>
              </div>
              {/* Network */}
              <div>
                <label className={labelClasses}>Total network traffic (MBytes)</label>
                <p className="text-xl font-black text-[var(--ink)]">{(summary.totalNetworkTraffic || 0).toFixed(1)} <span className="text-[10px] opacity-40">MB</span></p>
              </div>
              <div>
                <label className={labelClasses}>Average bandwidth per task (Mbps)</label>
                <p className="text-xl font-black text-[var(--accent)]">{(summary.avgBandwidth || 0).toFixed(2)} <span className="text-[10px] opacity-40">Mbps</span></p>
              </div>
              {/* Tasks */}
              <div>
                <label className={labelClasses}>Tasks failed (delay)</label>
                <p className="text-xl font-black text-[var(--red)]">{(summary.tasksFailedDelay || 0).toLocaleString()}</p>
              </div>
              <div>
                <label className={labelClasses}>Average waiting time (s)</label>
                <p className="text-xl font-black text-[var(--ink)]">{(summary.avgWaitingTime || 0).toFixed(3)}s</p>
              </div>
              <div>
                <label className={labelClasses}>Total tasks execution delay (s)</label>
                <p className="text-xl font-black text-[var(--ink)]">{(summary.totalExecutionDelay || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })} <span className="text-[10px] opacity-40">s</span></p>
              </div>
              <div>
                <label className={labelClasses}>Total tasks waiting time (s)</label>
                <p className="text-xl font-black text-[var(--ink)]">{(summary.totalWaitingTime || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })} <span className="text-[10px] opacity-40">s</span></p>
              </div>
              <div>
                <label className={labelClasses}>Task not executed (No resources available or long waiting time)</label>
                <p className="text-xl font-black text-[var(--red)]">{(summary.tasksFailed || 0).toLocaleString()}</p>
              </div>
              <div>
                <label className={labelClasses}>Edge energy consumption (Wh)</label>
                <p className="text-xl font-black text-[var(--ink)]">{(summary.edgeEnergyConsumption || 0).toFixed(2)} <span className="text-[10px] opacity-40">Wh</span></p>
              </div>
              <div>
                <label className={labelClasses}>Average energy consumption (Wh/Computing node)</label>
                <p className="text-xl font-black text-[var(--ink)]">{(summary.avgEnergyPerNode || 0).toFixed(3)} <span className="text-[10px] opacity-40">Wh</span></p>
              </div>
              <div>
                <label className={labelClasses}>Network usage (s)</label>
                <p className="text-xl font-black text-[var(--ink)]">{(summary.networkUsage || 0).toFixed(2)} <span className="text-[10px] opacity-40">s</span></p>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Main Charts Row */}
      <div className="grid grid-cols-1 gap-8">
        <div className="premium-card flex flex-col min-h-[500px]">
          <div className="flex items-center gap-3 mb-6 pb-2 border-b border-[var(--line)]">
            <div className="w-8 h-8 rounded-lg bg-[var(--accent-soft)] flex items-center justify-center text-[var(--accent)]">
              <TrendingUp className="w-4 h-4" />
            </div>
            <h3 className="text-sm font-bold text-[var(--ink)] uppercase tracking-widest">
              Cumulative Net Profit
            </h3>
          </div>
          <div className="flex-1 w-full mt-4">
            {chartProfitSeries.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={chartProfitSeries} margin={{ top: 10, right: 30, left: 20, bottom: 30 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--line)" vertical={false} opacity={0.5} />
                  <XAxis 
                    dataKey="time" 
                    stroke="var(--ink3)"
                    fontSize={10} 
                    tickLine={false}
                    label={{ value: 'Simulation Time (s)', position: 'bottom', offset: 10, fontSize: 10, fill: 'var(--ink3)' }}
                  />
                  <YAxis 
                    stroke="var(--ink3)"
                    fontSize={10} 
                    axisLine={false} 
                    tickLine={false}
                    tickFormatter={(v: number) => `$${formatCurrency(v)}`}
                    label={{ value: 'Net Profit ($)', angle: -90, position: 'insideLeft', fontSize: 10, fill: 'var(--ink3)' }}
                  />
                  <RechartsTooltip 
                    formatter={(value: any) => [`$${formatCurrency(Number(value))}`, 'Net Profit']}
                    labelFormatter={(label: any) => `Time: ${Number(label).toLocaleString()} s`}
                    contentStyle={{ borderRadius: '12px', fontSize: '11px', backgroundColor: 'var(--surface)', border: '1px solid var(--line)', color: 'var(--ink)' }}
                  />
                  <Area type="monotone" dataKey="profit" name="Net Profit ($)" stroke="var(--chart-1)" strokeWidth={3} fill="var(--chart-1)" fillOpacity={0.2} animationDuration={500} />
                </AreaChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full flex items-center justify-center text-[var(--ink3)] text-xs italic" data-testid="profit-empty">
                {remoteInfo.isRemote && (status.toLowerCase() === 'running' || status.toLowerCase() === 'queued')
                  ? `Awaiting results from ${remoteInfo.targetName}…`
                  : 'Awaiting economic telemetry…'}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Logs Console */}
      <div className="premium-card !bg-[var(--bg)] !border-[var(--line)] min-h-[500px] flex flex-col p-0 overflow-hidden shadow-2xl">
        <div className="p-4 border-b border-[var(--line)] flex items-center justify-between bg-[var(--surface2)]">
          <div className="flex items-center gap-2">
            <Terminal className="w-4 h-4 text-[var(--accent)]" />
            <span className="text-[11px] font-bold text-[var(--ink3)] uppercase tracking-widest">Subsystem Telemetry Stream</span>
          </div>
          <div className="flex items-center gap-4">
            <button type="button" onClick={handleDownloadDiagnostics} disabled={downloadingDiagnostics}
              className="flex items-center gap-2 px-3 py-1.5 border border-[var(--line)] rounded text-[10px] text-[var(--ink2)] disabled:opacity-50"
              title="Download logs, runtime health, configuration and quota evidence">
              <Download className="w-3.5 h-3.5" />
              {downloadingDiagnostics ? 'Collecting diagnostics…' : 'Download diagnostics'}
            </button>
            <button
              onClick={copyLogs}
              className={`flex items-center gap-2 px-3 py-1.5 rounded transition-all duration-200 uppercase tracking-widest text-[10px] font-bold border ${copied
                ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border-[var(--accent-line)] shadow-[0_0_10px_rgba(0,174,239,0.18)]'
                : 'bg-[var(--surface3)] hover:bg-[var(--line2)] text-[var(--accent-strong)]/80 hover:text-[var(--accent-strong)] border-[var(--accent-line)]'
                }`}
              title="Copy to clipboard"
            >
              {copied ? (
                <>
                  <Check className="w-3.5 h-3.5" />
                  <span>Copied</span>
                </>
              ) : (
                <Copy className="w-3.5 h-3.5" />
              )}
            </button>
            <div className="text-[10px] font-mono text-[var(--ink4)]">{logs.length} EVENTS</div>
          </div>
        </div>
        {diagnosticsError && <p role="alert" className="px-4 py-2 text-sm text-[var(--red)]">{diagnosticsError}</p>}
        {containerLogPath && (
          <div className="px-4 py-2 border-b border-[var(--line)] bg-[var(--surface)] text-[10px] font-mono text-[var(--ink3)] break-all">
            host log: {containerLogPath}
          </div>
        )}
        {artifactsDir && (
          <div className="px-4 py-2 border-b border-[var(--line)] bg-[var(--surface)] text-[10px] font-mono text-[var(--ink3)] break-all">
            host artifacts: {artifactsDir}
          </div>
        )}
        <div
          ref={logsContainerRef}
          onScroll={handleScroll}
          className="flex-1 p-6 font-mono text-[12px] text-[var(--accent-strong)] overflow-y-auto logs-scrollbar relative"
        >
          <div className="flex flex-col space-y-1">
            {logs.length === 0 ? (
              status.toLowerCase() === 'queued' ? (
                <div className="text-[var(--ink4)] italic flex items-start gap-2" data-testid="logs-queued-empty">
                  <Clock className="w-3 h-3 mt-0.5" />
                  <span>
                    Waiting for an available simulation worker
                    {meta?.queue_position ? ` (queue position ${meta.queue_position})` : ''}.
                    {' '}The simulator has not started; runtime logs will appear after execution begins.
                    {meta?.active_workers === 0 ? ' No active worker is currently available.' : ''}
                  </span>
                </div>
              ) : remoteInfo.isRemote && noTelemetryNotice ? (
                <div className="text-[var(--ink4)] italic flex items-start gap-2" data-testid="logs-remote-empty">
                  <CloudOff className="w-3 h-3 mt-0.5" />
                  <span>
                    Logs are not streamed for detached jobs on{' '}
                    <span className="font-bold">{remoteInfo.targetName}</span>
                    {remoteInfo.remoteJobId ? ` (SLURM #${remoteInfo.remoteJobId})` : ''}.
                    Inspect SLURM output on the cluster, or wait for the result sync.
                  </span>
                </div>
              ) : (
                <div className="text-[var(--ink4)] italic flex items-center gap-2">
                  <Loader2 className="w-3 h-3 animate-spin" />
                  Initializing communication bridge...
                </div>
              )
            ) : (
              <>
                {logs.map((log, i) => (
                  <div key={i} className="hover:bg-[var(--accent-soft)] transition-colors border-l border-[var(--accent-line)] pl-3 py-0.5 leading-relaxed break-all">
                    <span className="opacity-30 mr-3 pointer-events-none select-none tabular-nums">{(i + 1).toString().padStart(4, '0')}</span>
                    {log}
                  </div>
                ))}
                <div ref={logsEndRef} className="h-1" />
              </>
            )}
          </div>
          {!isAtBottom && logs.length > 0 && (
            <button
              onClick={scrollToBottom}
              className="fixed bottom-8 right-8 flex items-center gap-2 px-4 py-2 btn-level-3 text-[10px] font-semibold rounded-lg transition-all z-50"
            >
              <ArrowDown className="w-3.5 h-3.5" />
              Scroll to Bottom
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
