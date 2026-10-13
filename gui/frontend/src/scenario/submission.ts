import axios from 'axios';

import type { ComputeTarget, SharedConfig } from '../App';
import { BACKEND_URL } from '../config';

export interface SystemDefaults {
  defaultDockerImage: string;
  defaultApptainerSif: string;
  runtimeArtifacts?: {
    remoteDockerImage: string;
    remoteDockerDigest: string;
    apptainerSource: string;
    apptainerSifPath: string;
    apptainerSifSha256: string;
    runtimeArtifactCacheDir: string;
  };
}

export interface ResolvedRuntimeArtifactFields {
  runtime_artifact_mode: 'auto' | 'manual';
  docker_image: string;
  container_image: string;
  container_digest: string | null;
  apptainer_sif_path: string;
  apptainer_sif_sha256: string | null;
  runtime_artifact_cache_dir: string;
}

export function resolveRuntimeArtifactFields(
  target: ComputeTarget,
  defaults: SystemDefaults | null,
): ResolvedRuntimeArtifactFields {
  const mode = target.runtimeArtifactMode || 'auto';
  const isApptainer = target.containerRuntime === 'apptainer' || target.remoteScheduler === 'slurm';
  if (mode === 'manual') {
    const dockerImage = isApptainer ? '' : (target.dockerImage || defaults?.defaultDockerImage || 'ces-sim:latest');
    return {
      runtime_artifact_mode: 'manual',
      docker_image: dockerImage,
      container_image: isApptainer ? (target.containerImage || '') : dockerImage,
      container_digest: target.containerDigest?.trim() || null,
      apptainer_sif_path: target.apptainerSifPath || '',
      apptainer_sif_sha256: target.apptainerSifSha256?.trim() || null,
      runtime_artifact_cache_dir: target.runtimeArtifactCacheDir || '',
    };
  }

  if (!isApptainer) {
    const image = defaults?.runtimeArtifacts?.remoteDockerImage
      || defaults?.defaultDockerImage
      || 'ces-sim:latest';
    return {
      runtime_artifact_mode: 'auto',
      docker_image: image,
      container_image: image,
      container_digest: defaults?.runtimeArtifacts?.remoteDockerDigest?.trim() || null,
      apptainer_sif_path: '',
      apptainer_sif_sha256: null,
      runtime_artifact_cache_dir: '',
    };
  }

  const source = defaults?.runtimeArtifacts?.apptainerSource || '';
  const configuredPath = defaults?.runtimeArtifacts?.apptainerSifPath || '';
  const remoteRoot = target.remoteDir.replace(/\/+$/, '');
  const derivedPath = !source && remoteRoot
    ? `${remoteRoot}/images/${defaults?.defaultApptainerSif || 'ces_roihu_x86_64.sif'}`
    : '';
  return {
    runtime_artifact_mode: 'auto',
    docker_image: '',
    container_image: source,
    container_digest: null,
    apptainer_sif_path: configuredPath || derivedPath,
    apptainer_sif_sha256: defaults?.runtimeArtifacts?.apptainerSifSha256?.trim() || null,
    runtime_artifact_cache_dir: defaults?.runtimeArtifacts?.runtimeArtifactCacheDir || '',
  };
}

export interface SubmissionPayload {
  topology: string;
  server_count: number;
  heterogeneous: boolean;
  seed: number;
  iterations: number;
  parallel_simulation: boolean;
  update_interval: number;
  sim_batch_size: number;
  wait_for_all_tasks: boolean;
  device_count: number;
  duration: number;
  target: 'local' | 'remote';
  load_pattern: string;
  orchestration: string;
  pricing_model: string;
  execution_mode: string;
  target_name: string;
  [key: string]: unknown;
}

export interface ConfigurationEvidence {
  schemaVersion: string;
  configSha256: string;
  canonicalization: string;
  nodeCount: number;
  linkCount: number;
  serverCount: number;
}

export interface ConfigurationReviewResolution {
  evidence: ConfigurationEvidence;
  resolvedConfig: Record<string, unknown>;
}

export type EvidenceState =
  | { status: 'unverified' }
  | { status: 'checking' }
  | { status: 'valid'; evidence: ConfigurationEvidence }
  | { status: 'invalid'; message: string };

export function buildSubmissionPayload(
  sharedConfig: SharedConfig,
  systemDefaults: SystemDefaults | null,
): SubmissionPayload {
  const runTarget = sharedConfig.computeTargets.find(
    target => target.id === sharedConfig.selectedTargetId,
  );
  const selectedMode = runTarget?.mode || 'local';
  const runtimeFields = runTarget ? resolveRuntimeArtifactFields(runTarget, systemDefaults) : {};
  const targetPayload = runTarget ? {
    target_access_method: runTarget.accessMethod || 'ssh',
    bastion_host: runTarget.bastionHost || '',
    bastion_port: runTarget.bastionPort || 22,
    bastion_user: runTarget.bastionUser || '',
    target_host: runTarget.targetHost || '',
    target_user: runTarget.targetUser || '',
    ssh_key_path: runTarget.sshKeyPath || '',
    remote_dir: runTarget.remoteDir || '',
    use_ssh_config: runTarget.useSshConfigHost ?? false,
    use_sudo: runTarget.useSudo ?? (
      runTarget.mode === 'remote' && (runTarget.remoteScheduler || 'direct') === 'direct'
    ),
    container_runtime: runTarget.containerRuntime || (
      (runTarget.remoteScheduler || 'direct') === 'slurm' ? 'apptainer' : 'docker'
    ),
    remote_scheduler: runTarget.remoteScheduler || 'direct',
    detach_remote_dispatch: runTarget.detachRemoteDispatch ?? true,
    slurm_resource_mode: runTarget.slurmResourceMode || 'auto',
    slurm_account: runTarget.slurmAccount || '',
    slurm_partition: runTarget.slurmPartition || '',
    slurm_gres_gpu: runTarget.slurmGresGpu ?? '',
    slurm_nvme_gb: runTarget.slurmNvmeGb ?? 0,
    slurm_time: runTarget.slurmTime || '',
    slurm_cpus: runTarget.slurmCpus ?? 0,
    slurm_mem_mb: runTarget.slurmMemMb ?? 0,
    slurm_workdir: runTarget.slurmWorkdir || runTarget.remoteDir || '',
    slurm_use_local_scratch: runTarget.slurmUseLocalScratch ?? true,
    slurm_scratch_environment: runTarget.slurmScratchEnvironment || 'auto',
    apptainer_cache_dir: runTarget.apptainerCacheDir || '',
    apptainer_tmp_dir: runTarget.apptainerTmpDir || '',
    apptainer_executable: runTarget.apptainerExecutable || '',
    apptainer_authfile: runTarget.apptainerAuthfile || '',
    runtime_artifact_allow_mutable: runTarget.runtimeArtifactAllowMutable ?? false,
    ...runtimeFields,
  } : {};

  const topologyCode = sharedConfig.controlArchitecture === 'Centralized'
    ? 'C'
    : sharedConfig.controlArchitecture === 'Hybrid' ? 'H' : 'D';
  const serverCount = sharedConfig.serverCount === 'Custom'
    ? sharedConfig.customServerCount
    : sharedConfig.serverCount;
  const experimentName = (sharedConfig.experimentName || '').trim()
    || `${topologyCode}-${sharedConfig.pricingModel}-${sharedConfig.loadPattern}-seed${sharedConfig.seed}`;
  const campaignName = (sharedConfig.campaignName || '').trim();

  return {
    experiment_name: experimentName,
    campaign_name: campaignName || null,
    topology: topologyCode,
    server_count: serverCount,
    heterogeneous: sharedConfig.heteroConfigs !== undefined,
    seed: sharedConfig.seed,
    iterations: sharedConfig.iterations,
    parallel_simulation: sharedConfig.parallelSimulation,
    update_interval: sharedConfig.updateInterval,
    sim_batch_size: sharedConfig.simBatchSize,
    wait_for_all_tasks: sharedConfig.waitForAllTasks,
    device_count: sharedConfig.deviceCount,
    duration: sharedConfig.duration,
    target: selectedMode,
    publication_evidence_required: sharedConfig.publicationEvidenceRequired ?? false,
    load_pattern: sharedConfig.loadPattern,
    orchestration: sharedConfig.orchestration,
    ddpg_config: sharedConfig.ddpgConfig,
    greedy_config: sharedConfig.greedyConfig,
    lyapunov_config: sharedConfig.lyapunovConfig,
    fixed_config: { price: sharedConfig.fixedPrice ?? 0.5 },
    fixed_price: sharedConfig.fixedPrice ?? 0.5,
    cloud_config: sharedConfig.cloudConfig,
    economics_config: sharedConfig.economicsConfig,
    decision_config: sharedConfig.decisionConfig,
    slo_config: sharedConfig.sloConfig,
    carbon_config: sharedConfig.carbonConfig,
    providers: sharedConfig.providerMode ? sharedConfig.providers : null,
    broker_config: sharedConfig.providerMode ? sharedConfig.brokerConfig : null,
    workload_calibration: sharedConfig.workloadCalibration,
    map_length: sharedConfig.mapLength,
    map_width: sharedConfig.mapWidth,
    coverage_radius: sharedConfig.coverageRadius,
    placement: sharedConfig.placement,
    target_name: runTarget?.name || 'Local',
    backend_target: runTarget ? { ...runTarget } : null,
    ...targetPayload,
    hetero_configs: sharedConfig.heteroConfigs,
    homo_config: sharedConfig.homoConfig,
    link_strategy: sharedConfig.linkStrategy,
    placement_strategy: sharedConfig.placementStrategy,
    pricing_model: sharedConfig.pricingModel,
    execution_mode: sharedConfig.executionMode,
    resource_mode: sharedConfig.resourceMode,
    resource_spec: sharedConfig.resourceSpec,
    pretrained_model_path: sharedConfig.pretrainedModelPath,
    network_config: sharedConfig.networkConfig,
    device_classes: sharedConfig.deviceClasses,
    applications: sharedConfig.applications,
  };
}

export async function resolveConfigurationEvidence(
  payload: SubmissionPayload,
): Promise<ConfigurationEvidence> {
  return (await resolveConfigurationReview(payload)).evidence;
}

export async function resolveConfigurationReview(
  payload: SubmissionPayload,
): Promise<ConfigurationReviewResolution> {
  const response = await axios.post(`${BACKEND_URL}/api/config/generate`, payload);
  const evidence = response.data?.evidence;
  const resolvedConfig = response.data?.config;
  if (response.data?.status !== 'success' || !evidence?.config_sha256
      || !resolvedConfig || typeof resolvedConfig !== 'object' || Array.isArray(resolvedConfig)) {
    throw new Error('The backend did not return a resolved configuration and evidence.');
  }

  return {
    evidence: {
      schemaVersion: String(evidence.schema_version),
      configSha256: String(evidence.config_sha256),
      canonicalization: String(evidence.canonicalization),
      nodeCount: Number(evidence.node_count),
      linkCount: Number(evidence.link_count),
      serverCount: Number(evidence.server_count),
    },
    resolvedConfig: resolvedConfig as Record<string, unknown>,
  };
}

export function describeRequestError(error: unknown): string {
  if (typeof axios.isAxiosError === 'function' && axios.isAxiosError(error)) {
    const detail = error.response?.data?.detail;
    if (Array.isArray(detail)) {
      const messages = detail
        .map(item => {
          const message = item?.msg || String(item);
          const location = Array.isArray(item?.loc)
            ? item.loc.filter((part: unknown) => part !== 'body').join('.')
            : '';
          return location ? `${location}: ${message}` : message;
        })
        .filter(Boolean);
      return [...new Set(messages)].join('; ');
    }
    if (typeof detail === 'string' && detail.trim()) {
      return detail;
    }
    if (typeof error.response?.data?.message === 'string') {
      return error.response.data.message;
    }
    if (error.message) {
      return error.message;
    }
  }
  return error instanceof Error ? error.message : 'The request failed for an unknown reason.';
}
