import type { ComputeTarget } from './App';

export type ExecutionEnvironment = 'local' | 'remote-docker' | 'hpc-slurm';

export interface ComputeTargetPreferences {
  targets: ComputeTarget[];
  selectedTargetId: string;
}

const STORAGE_KEY = 'ces.compute-targets.v1';

function baseTarget(id: string, name: string): ComputeTarget {
  return {
    id,
    name,
    mode: 'local',
    accessMethod: 'ssh',
    bastionHost: '',
    bastionPort: 22,
    bastionUser: '',
    targetHost: '',
    targetUser: '',
    sshKeyPath: '~/.ssh/id_ed25519',
    remoteDir: '',
    useSshConfigHost: false,
    dockerImage: 'ces-sim:latest',
    useSudo: false,
    containerRuntime: 'docker',
    remoteScheduler: 'direct',
    detachRemoteDispatch: true,
    slurmResourceMode: 'auto',
    slurmPartition: '',
    slurmGresGpu: '',
    slurmNvmeGb: 0,
    slurmTime: '',
    slurmCpus: 0,
    slurmMemMb: 0,
    slurmUseLocalScratch: true,
    slurmScratchEnvironment: 'auto',
    runtimeArtifactMode: 'auto',
  };
}

export function normalizeTargetEnvironment(
  target: ComputeTarget,
  environment: ExecutionEnvironment,
): ComputeTarget {
  if (environment === 'local') {
    return {
      ...target,
      mode: 'local',
      containerRuntime: 'docker',
      remoteScheduler: 'direct',
      useSudo: false,
    };
  }
  if (environment === 'remote-docker') {
    return {
      ...target,
      mode: 'remote',
      containerRuntime: 'docker',
      remoteScheduler: 'direct',
      useSudo: target.mode === 'local' ? false : (target.useSudo ?? false),
    };
  }
  return {
    ...target,
    mode: 'remote',
    containerRuntime: 'apptainer',
    remoteScheduler: 'slurm',
    useSudo: false,
    detachRemoteDispatch: true,
    slurmResourceMode: target.slurmResourceMode || 'auto',
    slurmPartition: target.slurmPartition || '',
    slurmGresGpu: target.slurmGresGpu || '',
  };
}

export function executionEnvironment(target?: ComputeTarget): ExecutionEnvironment {
  if (!target || target.mode === 'local') return 'local';
  return target.remoteScheduler === 'slurm' ? 'hpc-slurm' : 'remote-docker';
}

export function executionEnvironmentLabel(target?: ComputeTarget): string {
  const environment = executionEnvironment(target);
  if (environment === 'hpc-slurm') return 'HPC · Slurm + Apptainer';
  if (environment === 'remote-docker') return 'Remote · Docker over SSH';
  return target?.id === 'local-default' ? 'Deployment host · local runtime' : 'Local · Docker';
}

export function createComputeTarget(
  environment: ExecutionEnvironment,
  index: number,
  defaultDockerImage = 'ces-sim:latest',
): ComputeTarget {
  const prefix = environment === 'hpc-slurm' ? 'hpc' : environment === 'remote-docker' ? 'remote' : 'local';
  const name = environment === 'hpc-slurm'
    ? `HPC Cluster ${index}`
    : environment === 'remote-docker' ? `Remote Docker ${index}` : `Local Machine ${index}`;
  const target = baseTarget(`${prefix}-${Date.now()}-${index}`, name);
  target.dockerImage = defaultDockerImage;
  return normalizeTargetEnvironment(target, environment);
}

export function createDefaultComputeTargets(): ComputeTarget[] {
  return [
    normalizeTargetEnvironment(baseTarget('local-default', 'Deployment host'), 'local'),
    normalizeTargetEnvironment(baseTarget('remote-default', 'Remote Docker Host'), 'remote-docker'),
    normalizeTargetEnvironment(baseTarget('hpc-default', 'HPC Cluster'), 'hpc-slurm'),
  ];
}

function isComputeTarget(value: unknown): value is ComputeTarget {
  if (!value || typeof value !== 'object') return false;
  const candidate = value as Partial<ComputeTarget>;
  return typeof candidate.id === 'string'
    && candidate.id.length > 0
    && typeof candidate.name === 'string'
    && candidate.name.length > 0
    && (candidate.mode === 'local' || candidate.mode === 'remote')
    && candidate.accessMethod === 'ssh';
}

export function loadComputeTargetPreferences(
  defaults: ComputeTarget[],
  preferredTargetId: string,
  storage: Pick<Storage, 'getItem'> | undefined = typeof window === 'undefined' ? undefined : window.localStorage,
): ComputeTargetPreferences {
  let targets = defaults;
  let savedSelectedTargetId = '';
  try {
    const raw = storage?.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as { targets?: unknown; selectedTargetId?: unknown };
      const savedTargets = Array.isArray(parsed.targets) ? parsed.targets.filter(isComputeTarget) : [];
      if (savedTargets.length > 0) targets = savedTargets;
      if (typeof parsed.selectedTargetId === 'string') savedSelectedTargetId = parsed.selectedTargetId;
    }
  } catch {
    // Invalid browser state must never prevent the application from starting.
  }
  const selectedTargetId = [savedSelectedTargetId, preferredTargetId, targets[0]?.id]
    .find(candidate => candidate && targets.some(target => target.id === candidate)) || targets[0]?.id || '';
  return { targets, selectedTargetId };
}

export function saveComputeTargetPreferences(
  preferences: ComputeTargetPreferences,
  storage: Pick<Storage, 'setItem'> | undefined = typeof window === 'undefined' ? undefined : window.localStorage,
): void {
  try {
    storage?.setItem(STORAGE_KEY, JSON.stringify({
      version: 1,
      targets: preferences.targets,
      selectedTargetId: preferences.selectedTargetId,
    }));
  } catch {
    // Storage can be unavailable in private browsing or under restrictive policy.
  }
}

export const COMPUTE_TARGET_STORAGE_KEY = STORAGE_KEY;
