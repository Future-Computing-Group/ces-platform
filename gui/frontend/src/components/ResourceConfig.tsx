import { useState, useEffect, useCallback, useRef } from 'react';
import { Cpu, HardDrive, MemoryStick, AlertTriangle, Info, ChevronDown, ChevronUp } from 'lucide-react';
import axios from 'axios';
import { BACKEND_URL } from '../config';

const MIN_MEMORY_MB = 8192;
const DEFAULT_MAX_MEMORY_MB = 65536;

export interface ResourceSpec {
  memory_mb: number;
  cpu_cores: number;
  storage_mb: number;
  tier?: string;
  confidence?: string;
  warnings?: string[];
}

export interface HostResources {
  total_memory_mb: number;
  available_memory_mb: number;
  total_cpu_cores: number;
  available_cpu_cores: number;
  total_storage_mb: number;
  available_storage_mb: number;
}

export interface ComputeTarget {
  id: string;
  name: string;
  mode: 'local' | 'remote';
  accessMethod: 'ssh';
  bastionHost: string;
  bastionPort: number;
  bastionUser: string;
  targetHost: string;
  targetUser: string;
  sshKeyPath: string;
  remoteDir: string;
  useSshConfigHost?: boolean;
  dockerImage?: string;
  useSudo?: boolean;
}

interface ResourceConfigProps {
  // Config parameters for estimation
  pricingModel: string;
  deviceCount: number;
  serverCount: number;
  topology: string;
  loadPattern: string;
  duration: number;
  iterations: number;
  // Resource configuration
  resourceMode: 'auto' | 'manual';
  resourceSpec: ResourceSpec | null;
  selectedTargetId: string;
  computeTargets: ComputeTarget[];
  onResourceModeChange: (mode: 'auto' | 'manual') => void;
  onResourceSpecChange: (spec: ResourceSpec) => void;
}

const TIER_LABELS: Record<string, string> = {
  minimal: 'Minimal',
  standard: 'Standard',
  training: 'Training',
  heavy: 'Heavy',
  custom: 'Custom',
};

const formatMemory = (mb: number): string => {
  if (mb >= 1024) {
    return `${(mb / 1024).toFixed(1)} GB`;
  }
  return `${mb} MB`;
};

const formatStorage = (mb: number): string => {
  if (mb >= 1024) {
    return `${(mb / 1024).toFixed(1)} GB`;
  }
  return `${mb} MB`;
};

const clampMemoryMb = (memoryMb: number, maxMemoryMb: number): number => {
  const safeMax = Math.max(MIN_MEMORY_MB, maxMemoryMb);
  return Math.min(Math.max(memoryMb, MIN_MEMORY_MB), safeMax);
};

// Debounce helper
function useDebounce<T>(value: T, delay: number): T {
  const [debouncedValue, setDebouncedValue] = useState<T>(value);

  useEffect(() => {
    const handler = setTimeout(() => {
      setDebouncedValue(value);
    }, delay);

    return () => {
      clearTimeout(handler);
    };
  }, [value, delay]);

  return debouncedValue;
}

const ResourceConfig: React.FC<ResourceConfigProps> = ({
  pricingModel,
  deviceCount,
  serverCount,
  topology,
  loadPattern,
  duration,
  iterations,
  resourceMode,
  resourceSpec,
  selectedTargetId,
  computeTargets,
  onResourceModeChange,
  onResourceSpecChange,
}) => {
  const [isExpanded, setIsExpanded] = useState(false);
  const [estimated, setEstimated] = useState<ResourceSpec | null>(null);
  const [hostResources, setHostResources] = useState<HostResources | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Use refs to prevent unnecessary re-renders and API calls
  const lastEstimateKeyRef = useRef<string>('');
  const isMountedRef = useRef(true);
  const onResourceSpecChangeRef = useRef(onResourceSpecChange);
  const resourceModeRef = useRef(resourceMode);

  // Update refs when props change
  useEffect(() => {
    onResourceSpecChangeRef.current = onResourceSpecChange;
  }, [onResourceSpecChange]);

  useEffect(() => {
    resourceModeRef.current = resourceMode;
  }, [resourceMode]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  // Create a stable key from config parameters for debouncing
  const configKey = `${pricingModel}-${deviceCount}-${serverCount}-${topology}-${loadPattern}-${duration}-${iterations}`;
  const debouncedConfigKey = useDebounce(configKey, 500);

  // Fetch estimated resources when debounced config changes
  useEffect(() => {
    // Skip if config key hasn't changed
    if (debouncedConfigKey === lastEstimateKeyRef.current) {
      return;
    }

    const fetchEstimate = async () => {
      setIsLoading(true);
      setError(null);

      try {
        const topologyCode = topology === 'Centralized' ? 'C' :
          topology === 'Hybrid' ? 'H' : topology === 'Distributed' ? 'D' : topology;

        const resp = await axios.post(`${BACKEND_URL}/api/resources/estimate`, {
          pricing_model: pricingModel,
          device_count: deviceCount,
          server_count: serverCount,
          topology: topologyCode,
          load_pattern: loadPattern,
          duration: duration,
          iterations: iterations,
        });

        if (!isMountedRef.current) return;

        if (resp.data.status === 'success') {
          const rawEst = resp.data.data.estimated;
          const est = {
            ...rawEst,
            memory_mb: clampMemoryMb(rawEst.memory_mb, DEFAULT_MAX_MEMORY_MB),
          };
          setEstimated(est);
          lastEstimateKeyRef.current = debouncedConfigKey;

          // Auto-update resource spec if in auto mode
          if (resourceModeRef.current === 'auto') {
            onResourceSpecChangeRef.current(est);
          }
        }
      } catch (err) {
        if (!isMountedRef.current) return;
        console.error('Failed to estimate resources:', err);
        setError('Failed to estimate resources');
      } finally {
        if (isMountedRef.current) {
          setIsLoading(false);
        }
      }
    };

    fetchEstimate();
  }, [debouncedConfigKey, pricingModel, deviceCount, serverCount, topology, loadPattern, duration, iterations]);

  // Fetch host resources (when expanded or target changes)
  const fetchHostResources = useCallback(async () => {
    if (!computeTargets || !selectedTargetId) return;

    try {
      const target = computeTargets.find(t => t.id === selectedTargetId) || computeTargets[0];
      const resp = await axios.post(`${BACKEND_URL}/api/resources/host`, target);

      if (resp.data.status === 'success') {
        setHostResources(resp.data.data.available);
      } else {
        console.error('Failed to fetch host resources:', resp.data.message);
      }
    } catch (err) {
      console.error('Failed to fetch host resources:', err);
    }
  }, [selectedTargetId, computeTargets]);

  useEffect(() => {
    if (isExpanded) {
      fetchHostResources();
    }
  }, [isExpanded, fetchHostResources]);

  const currentSpec = resourceSpec || estimated;

  // Calculate usage percentage relative to total
  const getUsagePercent = (): number => {
    if (!currentSpec || !hostResources || hostResources.total_memory_mb === 0) return 0;
    return Math.min(100, (currentSpec.memory_mb / hostResources.total_memory_mb) * 100);
  };

  const usagePercent = getUsagePercent();
  const usageColor = usagePercent > 90 ? 'bg-red-500' : usagePercent > 70 ? 'bg-[var(--accent)]' : 'bg-[var(--accent-strong)]';

  // Check if exceeds available memory on host
  const exceedsAvailable = currentSpec && hostResources && currentSpec.memory_mb > hostResources.available_memory_mb;

  // Handle manual spec changes
  const effectiveMemoryMax = Math.max(
    MIN_MEMORY_MB,
    hostResources?.total_memory_mb || DEFAULT_MAX_MEMORY_MB,
    currentSpec?.memory_mb || MIN_MEMORY_MB
  );

  const normalizedCurrentSpec = currentSpec
    ? {
      ...currentSpec,
      memory_mb: clampMemoryMb(currentSpec.memory_mb, effectiveMemoryMax),
    }
    : null;

  const handleManualChange = (field: keyof ResourceSpec, value: number) => {
    if (!resourceSpec) return;
    const nextValue = field === 'memory_mb'
      ? clampMemoryMb(value, effectiveMemoryMax)
      : value;
    const newSpec = { ...resourceSpec, [field]: nextValue };
    onResourceSpecChange(newSpec);
  };

  // Handle mode change
  const handleAutoMode = () => {
    onResourceModeChange('auto');
    if (estimated) {
      onResourceSpecChange({
        ...estimated,
        memory_mb: clampMemoryMb(estimated.memory_mb, DEFAULT_MAX_MEMORY_MB),
      });
    }
  };

  useEffect(() => {
    if (resourceMode !== 'manual' || !resourceSpec) return;
    const clampedMemory = clampMemoryMb(resourceSpec.memory_mb, effectiveMemoryMax);
    if (clampedMemory !== resourceSpec.memory_mb) {
      onResourceSpecChange({
        ...resourceSpec,
        memory_mb: clampedMemory,
      });
    }
  }, [resourceMode, resourceSpec, effectiveMemoryMax, onResourceSpecChange]);

  return (
    <div className="border-b border-[#e8e6e3] dark:border-[#222]">
      {/* Header - always visible */}
      <button
        onClick={() => setIsExpanded(!isExpanded)}
        className="w-full p-4 flex items-center justify-between hover:bg-[var(--surface2)] transition-colors"
      >
        <div className="flex items-center gap-2">
          <div className="text-[10px] font-semibold text-[#b0ada8] tracking-widest uppercase">
            RESOURCES
          </div>
          {currentSpec && (
            <span className="status-success text-[9px] px-1.5 py-0.5 rounded-full font-medium">
              {resourceMode === 'auto' ? 'Auto' : 'Manual'}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {normalizedCurrentSpec && (
            <span className="text-[11px] text-[#6b6862] dark:text-[#a3a3a3] font-mono">
              {formatMemory(normalizedCurrentSpec.memory_mb)} · {normalizedCurrentSpec.cpu_cores} cores
            </span>
          )}
          {isExpanded ? (
            <ChevronUp className="w-4 h-4 text-[#b0ada8]" />
          ) : (
            <ChevronDown className="w-4 h-4 text-[#b0ada8]" />
          )}
        </div>
      </button>

      {/* Expanded content */}
      {isExpanded && (
        <div className="px-4 pb-4 space-y-3">
          {/* Mode selector */}
          <div className="flex gap-1.5 p-1 bg-[var(--surface2)] rounded-lg">
            <button
              onClick={handleAutoMode}
              className={`choice-button flex-1 py-1.5 px-2 ${resourceMode === 'auto' ? 'choice-button-active' : ''}`}
            >
              Auto-estimate
            </button>
            <button
              onClick={() => onResourceModeChange('manual')}
              className={`choice-button flex-1 py-1.5 px-2 ${resourceMode === 'manual' ? 'choice-button-active' : ''}`}
            >
              Manual
            </button>
          </div>

          {/* Estimated resources info */}
          {estimated && resourceMode === 'auto' && (
            <div className="field-panel p-3 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] text-[#6b6862] dark:text-[#a3a3a3]">
                  Estimated for current config:
                </span>
                {estimated.tier && (
                  <span className="soft-chip">
                    {TIER_LABELS[estimated.tier] || estimated.tier}
                  </span>
                )}
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div className="flex items-center gap-1.5">
                  <MemoryStick className="w-3 h-3 text-[#b0ada8]" />
                  <span className="text-[10px] font-mono text-[#1a1917] dark:text-[#f5f5f5]">
                    {formatMemory(estimated.memory_mb)}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <Cpu className="w-3 h-3 text-[#b0ada8]" />
                  <span className="text-[10px] font-mono text-[#1a1917] dark:text-[#f5f5f5]">
                    {estimated.cpu_cores} cores
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <HardDrive className="w-3 h-3 text-[#b0ada8]" />
                  <span className="text-[10px] font-mono text-[#1a1917] dark:text-[#f5f5f5]">
                    {formatStorage(estimated.storage_mb)}
                  </span>
                </div>
              </div>
            </div>
          )}

          {/* Manual override sliders */}
          {resourceMode === 'manual' && normalizedCurrentSpec && (
            <div className="field-panel p-3 space-y-3">
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] text-[#6b6862] dark:text-[#a3a3a3] flex items-center gap-1.5">
                    <MemoryStick className="w-3 h-3" />
                    Memory
                  </span>
                  <span className="text-[10px] font-mono text-[#1a1917] dark:text-[#f5f5f5]">
                    {formatMemory(normalizedCurrentSpec.memory_mb)}
                  </span>
                </div>
                <input
                  type="range"
                  min={MIN_MEMORY_MB}
                  max={effectiveMemoryMax}
                  step={512}
                  value={normalizedCurrentSpec.memory_mb}
                  onChange={(e) => handleManualChange('memory_mb', parseInt(e.target.value))}
                  className="range-input w-full h-1.5 bg-[var(--surface2)] rounded-full appearance-none cursor-pointer"
                />
                <div className="flex justify-between text-[9px] text-[#b0ada8]">
                  <span>8 GB</span>
                  <span>{formatMemory(effectiveMemoryMax)}</span>
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] text-[#6b6862] dark:text-[#a3a3a3] flex items-center gap-1.5">
                    <Cpu className="w-3 h-3" />
                    CPU Cores
                  </span>
                  <span className="text-[10px] font-mono text-[#1a1917] dark:text-[#f5f5f5]">
                    {normalizedCurrentSpec.cpu_cores}
                  </span>
                </div>
                <input
                  type="range"
                  min={1}
                  max={hostResources?.total_cpu_cores || 16}
                  step={0.5}
                  value={normalizedCurrentSpec.cpu_cores}
                  onChange={(e) => handleManualChange('cpu_cores', parseFloat(e.target.value))}
                  className="range-input w-full h-1.5 bg-[var(--surface2)] rounded-full appearance-none cursor-pointer"
                />
                <div className="flex justify-between text-[9px] text-[#b0ada8]">
                  <span>1</span>
                  <span>{hostResources?.total_cpu_cores || 16}</span>
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] text-[#6b6862] dark:text-[#a3a3a3] flex items-center gap-1.5">
                    <HardDrive className="w-3 h-3" />
                    Storage
                  </span>
                  <span className="text-[10px] font-mono text-[#1a1917] dark:text-[#f5f5f5]">
                    {formatStorage(normalizedCurrentSpec.storage_mb)}
                  </span>
                </div>
                <input
                  type="range"
                  min={256}
                  max={20480}
                  step={256}
                  value={normalizedCurrentSpec.storage_mb}
                  onChange={(e) => handleManualChange('storage_mb', parseInt(e.target.value))}
                  className="range-input w-full h-1.5 bg-[var(--surface2)] rounded-full appearance-none cursor-pointer"
                />
                <div className="flex justify-between text-[9px] text-[#b0ada8]">
                  <span>256 MB</span>
                  <span>20 GB</span>
                </div>
              </div>
            </div>
          )}

          {/* Host resources info */}
          {hostResources && (
            <div className="space-y-2">
              <div className="flex items-center justify-between text-[10px]">
                <span className="text-[#6b6862] dark:text-[#a3a3a3]">
                  Host capacity:
                </span>
                <span className="text-[#1a1917] dark:text-[#f5f5f5] font-mono">
                  {formatMemory(hostResources.available_memory_mb)} free / {formatMemory(hostResources.total_memory_mb)} total
                </span>
              </div>
              <div className="h-1.5 bg-[#e8e6e3] dark:bg-[#222] rounded-full overflow-hidden">
                <div
                  className={`h-full ${usageColor} transition-all`}
                  style={{ width: `${usagePercent}%` }}
                />
              </div>
              <div className="flex justify-between text-[9px] text-[#b0ada8]">
                <span>{usagePercent.toFixed(0)}% of total capacity</span>
                {exceedsAvailable && (
                  <div className="flex flex-col items-end gap-1">
                    <span className="text-[var(--accent-strong)] flex items-center gap-1 font-bold">
                      <AlertTriangle className="w-3 h-3" />
                      Memory Pressure
                    </span>
                    <span className="text-[8px] text-[var(--ink3)] text-right leading-tight max-w-[120px]">
                      Exceeds available RAM. Risk of SIGKILL (-9) if other apps are running.
                    </span>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Warnings */}
          {estimated?.warnings && estimated.warnings.length > 0 && (
            <div className="space-y-1">
              {estimated.warnings.map((warning, idx) => (
                <div
                  key={idx}
                  className="flex items-start gap-1.5 text-[10px] text-[var(--accent-strong)]"
                >
                  <AlertTriangle className="w-3 h-3 mt-0.5 shrink-0" />
                  <span>{warning}</span>
                </div>
              ))}
            </div>
          )}

          {/* Info about resource estimation */}
          <div className="flex items-start gap-1.5 text-[9px] text-[#b0ada8]">
            <Info className="w-3 h-3 mt-0.5 shrink-0" />
            <span>
              {resourceMode === 'auto'
                ? 'Resources auto-estimated based on pricing model, device count, and load pattern.'
                : 'Manual override active. Lower values may cause OOM errors.'}
            </span>
          </div>

          {isLoading && (
            <div className="text-[10px] text-[#b0ada8] text-center">
              Estimating resources...
            </div>
          )}

          {error && (
            <div className="flex items-center gap-1.5 text-[10px] text-red-500">
              <AlertTriangle className="w-3 h-3" />
              <span>{error}</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default ResourceConfig;
