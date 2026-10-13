import type {
  ConfigurationEvidence,
  SubmissionPayload,
} from './submission';

export interface ReviewItem {
  label: string;
  value: string;
  mono?: boolean;
}

export interface ReviewSection {
  id: string;
  title: string;
  items: ReviewItem[];
}

export interface ReviewWarning {
  id: string;
  message: string;
}

export interface RunReview {
  payload: SubmissionPayload;
  evidence: ConfigurationEvidence;
  resolvedConfig: Record<string, unknown>;
  sections: ReviewSection[];
  warnings: ReviewWarning[];
  targetMode: 'local' | 'remote';
  targetLabel: string;
  confirmationLabel: string;
}

const asRecord = (value: unknown): Record<string, unknown> => (
  value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {}
);

const asRecords = (value: unknown): Record<string, unknown>[] => (
  Array.isArray(value) ? value.map(asRecord) : []
);

const display = (value: unknown, fallback = 'Not set'): string => {
  if (value === null || value === undefined || value === '') return fallback;
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  return String(value);
};

const limit = (value: unknown, unit: string): string => (
  value === null || value === undefined || value === '' ? 'No limit' : `${value} ${unit}`
);

const topologyLabel = (value: unknown): string => ({
  C: 'Centralized', H: 'Hybrid', D: 'Decentralized',
}[String(value)] || display(value));

const formatSites = (sites: Record<string, unknown>[]): string => {
  if (sites.length === 0) return 'Generated placement';
  return sites.map(site => (
    `${display(site.name)} (${display(site.tier)}, ${display(site.serverCount)} servers, `
    + `${Number(site.accessLatency || 0) * 1000} ms, ${display(site.accessBandwidth)} Mbps)`
  )).join('; ');
};

const formatRegions = (regions: Record<string, unknown>[]): string => {
  if (regions.length === 0) return 'No named Cloud regions';
  return regions.map(region => (
    `${display(region.name)} (${display(region.serverCount)} instances, `
    + `${Number(region.accessLatency || 0) * 1000} ms, ${display(region.accessBandwidth)} Mbps, `
    + `${display(region.carbonIntensityGco2PerKWh, 'default')} gCO₂e/kWh, `
    + `price ${display(region.priceAction, 'default')})`
  )).join('; ');
};

const linkEvidence = (linkValue: unknown): string => {
  const link = asRecord(linkValue);
  const variability = asRecord(link.variability);
  if (!variability.mode) {
    return `constant ${Number(link.latency || 0) * 1000} ms / ${display(link.bandwidth)} Mbps · uncalibrated`;
  }
  const source = asRecord(variability.source);
  const count = Array.isArray(variability.latencySamplesSeconds)
    ? variability.latencySamplesSeconds.length : 0;
  return `${display(variability.mode)} · ${count} paired samples / ${display(variability.updateIntervalSeconds)} s · `
    + `${display(source.kind)}: ${display(source.label)} ${display(source.version)} · offset ${display(variability.realizedOffset, 'resolved at queue')}`;
};

export function createRunReview(
  payloadInput: SubmissionPayload,
  evidence: ConfigurationEvidence,
  resolvedConfigInput: Record<string, unknown>,
): RunReview {
  // A JSON round-trip creates an immutable-by-convention snapshot containing
  // only the serializable values that can actually cross the API boundary.
  const payload = JSON.parse(JSON.stringify(payloadInput)) as SubmissionPayload;
  const resolvedConfig = JSON.parse(JSON.stringify(resolvedConfigInput)) as Record<string, unknown>;
  const placement = asRecord(payload.placement);
  const placementDevices = asRecord(placement.devices);
  const edgeSites = asRecords(placement.edgeSites);
  const cloudRegions = asRecords(placement.cloudRegions);
  const decision = asRecord(payload.decision_config);
  const slo = asRecord(payload.slo_config);
  const carbon = asRecord(payload.carbon_config);
  const resource = asRecord(payload.resource_spec);
  const providers = asRecords(resolvedConfig.providers);
  const broker = asRecord(resolvedConfig.broker);
  const workload = asRecord(resolvedConfig.workloadCalibration);
  const resolvedNetwork = asRecord(resolvedConfig.network);
  const infrastructure = asRecord(resolvedConfig.infrastructure);
  const deviceClasses = asRecord(infrastructure.deviceClasses);
  const accessLinkClasses = [...new Set(Object.values(deviceClasses).map(item => (
    String(asRecord(item).connectivity || 'wifi').toLowerCase()
  )))].filter(item => ['wifi', 'cellular', 'ethernet'].includes(item));
  if (!accessLinkClasses.length) accessLinkClasses.push('wifi');
  const targetMode = payload.target === 'remote' ? 'remote' : 'local';
  const targetLabel = display(payload.target_name, targetMode === 'local' ? 'Local machine' : 'Remote target');

  const sections: ReviewSection[] = [
    {
      id: 'identity',
      title: 'Identity and reproducibility',
      items: [
        { label: 'Experiment', value: display(payload.experiment_name) },
        { label: 'Campaign', value: display(payload.campaign_name) },
        { label: 'Seed', value: display(payload.seed), mono: true },
        { label: 'Iterations', value: display(payload.iterations) },
        { label: 'Duration', value: `${display(payload.duration)} min` },
        { label: 'Configuration SHA-256', value: evidence.configSha256, mono: true },
        { label: 'Schema', value: evidence.schemaVersion, mono: true },
        { label: 'Canonicalization', value: evidence.canonicalization, mono: true },
      ],
    },
    {
      id: 'provider-market',
      title: 'Provider market and broker',
      items: providers.length ? [
        ...providers.map((provider, index) => {
          const pricing = asRecord(provider.pricing);
          const model = String(pricing.model || '');
          const fixed = asRecord(pricing.fixed);
          const greedy = asRecord(pricing.greedy);
          const postedRule = model === 'FIXED'
            ? `fixed action ${display(fixed.price)}`
            : `load ${display(greedy.lowThreshold)}–${display(greedy.highThreshold)}, price ${display(greedy.minimumPrice)}–${display(greedy.maximumPrice)}`;
          return {
            label: `Provider ${index === 0 ? 'A' : 'B'}`,
            value: `${display(provider.name)} · ${display(provider.controlTopology)} · ${display(pricing.model)} (${postedRule}) · ${display(provider.serverCount)} Edge servers`,
          };
        }),
        { label: 'Global broker', value: display(broker.enabled) },
        { label: 'Tie breaking', value: display(broker.tieBreaking), mono: true },
        { label: 'Physical symmetry', value: display(broker.requireSymmetricInfrastructure) },
        { label: 'Local execution alternative', value: display(broker.allowLocalExecution) },
      ] : [
        { label: 'Provider market', value: 'Legacy single-provider mode' },
      ],
    },
    {
      id: 'continuum',
      title: 'Continuum and workload',
      items: [
        providers.length
          ? { label: 'Provider control', value: 'Provider-specific (see provider market)' }
          : { label: 'Control architecture', value: topologyLabel(payload.topology) },
        { label: 'Execution tiers', value: display(payload.orchestration) },
        { label: 'Resolved graph', value: `${evidence.nodeCount} nodes · ${evidence.linkCount} links` },
        { label: 'Edge servers', value: `${display(payload.server_count)} · ${payload.heterogeneous ? 'heterogeneous' : 'homogeneous'}` },
        { label: 'Devices', value: display(payload.device_count) },
        { label: 'Device placement', value: display(placementDevices.mode, 'uniform') },
        { label: 'Edge sites', value: formatSites(edgeSites) },
        { label: 'Cloud regions', value: formatRegions(cloudRegions) },
        { label: 'Device access calibration', value: accessLinkClasses.map(linkClass => (
          `${linkClass.toUpperCase()}: ${linkEvidence(resolvedNetwork[linkClass])}`
        )).join('; ') },
        { label: 'Regional/MAN calibration', value: linkEvidence(resolvedNetwork.man) },
        { label: 'Cloud/WAN calibration', value: linkEvidence(resolvedNetwork.wan) },
        { label: 'Map', value: `${display(payload.map_width)} × ${display(payload.map_length)} m · ${display(payload.coverage_radius)} m coverage` },
        { label: 'Load pattern', value: display(payload.load_pattern) },
        { label: 'Applications', value: `${Array.isArray(payload.applications) ? payload.applications.length : 0} configured` },
        { label: 'Workload calibration', value: display(workload.mode, 'EXPLICIT_RATE') },
        { label: 'Resolved Edge capacity', value: `${(Number(workload.edgeCapacityMiPerSecond || 0) / 1_000_000).toFixed(3)} M MI/s` },
        { label: 'Base offered utilization', value: `${(Number(workload.baseOfferedUtilization || 0) * 100).toFixed(1)}%` },
        { label: 'Peak offered utilization', value: `${(Number(workload.peakOfferedUtilization || 0) * 100).toFixed(1)}%` },
        { label: 'Application-rate scale', value: `${Number(workload.rateScaleApplied || 1).toFixed(6)}×`, mono: true },
      ],
    },
    {
      id: 'objectives',
      title: 'Decision model and SLOs',
      items: [
        providers.length
          ? { label: 'Pricing semantics', value: 'Provider-specific posted-price rules' }
          : { label: 'Pricing model', value: display(payload.pricing_model) },
        { label: 'Execution mode', value: display(payload.execution_mode) },
        { label: 'Placement objective', value: display(decision.policy, 'WEIGHTED') },
        { label: 'Deadline feasibility', value: display(slo.enforceDeadline ?? true) },
        { label: 'Completion margin', value: `${display(slo.completionSafetyMargin, '1')}×` },
        { label: 'Success-rate reporting target', value: `${Number(slo.minSuccessRate ?? 0.95) * 100}%` },
        { label: 'Payment cap / task', value: limit(slo.maxPaymentPerTask, display(asRecord(payload.economics_config).currencyCode, 'currency')) },
        { label: 'Carbon cap / task', value: limit(slo.maxCarbonPerTaskGco2, 'gCO₂e') },
        { label: 'Carbon-rate target', value: limit(slo.maxOperationalCarbonRateGco2PerHour, 'gCO₂e/h') },
      ],
    },
    {
      id: 'carbon',
      title: 'Carbon and economics assumptions',
      items: [
        { label: 'Carbon accounting', value: display(carbon.enabled ?? true) },
        { label: 'Device intensity', value: `${display(carbon.deviceIntensityGco2PerKWh)} gCO₂e/kWh` },
        { label: 'Edge intensity', value: `${display(carbon.edgeIntensityGco2PerKWh)} gCO₂e/kWh` },
        { label: 'Default Cloud intensity', value: `${display(carbon.defaultCloudIntensityGco2PerKWh)} gCO₂e/kWh` },
        { label: 'Evidence source', value: display(carbon.sourceLabel) },
        { label: 'Facility PUE', value: display(asRecord(payload.economics_config).powerUsageEffectiveness) },
      ],
    },
    {
      id: 'execution',
      title: targetMode === 'remote' ? 'Remote execution' : 'Local execution',
      items: [
        { label: 'Target', value: targetLabel },
        { label: 'Mode', value: targetMode === 'remote' ? 'Remote over SSH' : 'Local runtime' },
        { label: 'Artifact selection', value: display(payload.runtime_artifact_mode, 'auto') },
        { label: 'Container runtime', value: display(payload.container_runtime, 'docker') },
        { label: 'Container image', value: display(payload.container_image || payload.docker_image) },
        { label: 'Container digest', value: display(payload.container_digest) },
        { label: 'SIF SHA-256', value: display(payload.apptainer_sif_sha256) },
        { label: 'Strict publication evidence', value: display(payload.publication_evidence_required ?? false) },
        { label: 'Shared runtime cache', value: display(payload.runtime_artifact_cache_dir), mono: true },
        { label: 'Resource mode', value: display(payload.resource_mode, 'auto') },
        { label: 'CPU', value: resource.cpu_cores ? `${resource.cpu_cores} cores` : display(payload.slurm_cpus, 'Automatic') },
        { label: 'Memory', value: resource.memory_mb ? `${resource.memory_mb} MB` : (payload.slurm_mem_mb ? `${payload.slurm_mem_mb} MB` : 'Automatic') },
        { label: 'Scheduler', value: display(payload.remote_scheduler, targetMode === 'remote' ? 'direct' : 'Not applicable') },
        { label: 'Remote host', value: targetMode === 'remote' ? display(payload.target_host) : 'Not applicable' },
        { label: 'Remote directory', value: targetMode === 'remote' ? display(payload.remote_dir) : 'Not applicable', mono: targetMode === 'remote' },
        { label: 'Slurm account / partition', value: targetMode === 'remote'
          ? `${display(payload.slurm_account)} / ${display(payload.slurm_partition)}` : 'Not applicable' },
        { label: 'GPU / wall time', value: targetMode === 'remote'
          ? `${display(payload.slurm_gres_gpu, 'No GPU')} / ${display(payload.slurm_time, 'Automatic')}` : 'Not applicable' },
        { label: 'Pretrained model', value: display(payload.pretrained_model_path) },
        { label: 'Parallel simulation', value: display(payload.parallel_simulation) },
        { label: 'Update interval', value: `${display(payload.update_interval)} s` },
        { label: 'Batch size', value: display(payload.sim_batch_size) },
        { label: 'Drain admitted tasks', value: display(payload.wait_for_all_tasks) },
      ],
    },
  ];

  const warnings: ReviewWarning[] = [];
  if (Number(payload.iterations) < 3) {
    warnings.push({
      id: 'low-iterations',
      message: 'Only one or two iterations are configured. Publication results normally require multiple seeds or repetitions.',
    });
  }
  const peakUtilization = Number(workload.peakOfferedUtilization || 0);
  const requiredNetworkClasses = [...accessLinkClasses, 'man', ...(cloudRegions.length ? ['wan'] : [])];
  requiredNetworkClasses.forEach(linkClass => {
    const variability = asRecord(asRecord(resolvedNetwork[linkClass]).variability);
    const source = asRecord(variability.source);
    if (!variability.mode || source.kind === 'ASSUMPTION') {
      warnings.push({
        id: `uncalibrated-network-${linkClass}`,
        message: `${linkClass.toUpperCase()} uses ${variability.mode ? 'an assumption trace' : 'one constant'} rather than measured or public-dataset evidence. This is suitable for pilots only; the publication freeze gate will reject it.`,
      });
    }
  });
  const carbonSource = String(carbon.sourceLabel || '').toLowerCase();
  if (carbon.enabled && ['user-specified', 'fixed location', 'placeholder', 'replace', 'default']
    .some(token => carbonSource.includes(token))) {
    warnings.push({
      id: 'unversioned-carbon-source',
      message: 'Carbon is enabled without a versioned regional dataset or trace. This is suitable for a pilot only; the experiment freeze gate will reject it.',
    });
  }
  if (peakUtilization > 2) {
    warnings.push({
      id: 'extreme-overload',
      message: 'Peak offered compute load exceeds 200% of Edge capacity. Treat this as an explicit stress case, not a representative baseline.',
    });
  }
  if (peakUtilization > 0 && peakUtilization < 0.1) {
    warnings.push({
      id: 'underloaded-infrastructure',
      message: 'Peak offered compute load is below 10% of Edge capacity; provider-control and pricing effects may be unidentifiable.',
    });
  }
  const source = String(carbon.sourceLabel || '').trim();
  if (carbon.enabled !== false && (!source || source.startsWith('User-specified fixed'))) {
    warnings.push({
      id: 'carbon-provenance',
      message: 'The carbon-intensity source is still generic. Record the dataset, version, region, and observation window for publication runs.',
    });
  }
  const imageReference = String(payload.container_image || payload.docker_image || '');
  if (imageReference && !imageReference.includes('@sha256:')
      && !payload.container_digest && !payload.apptainer_sif_sha256) {
    warnings.push({
      id: 'mutable-image',
      message: 'The container image uses a mutable tag rather than an immutable digest.',
    });
  }
  if (targetMode === 'remote' && String(payload.remote_scheduler || 'direct') === 'slurm'
      && String(payload.slurm_resource_mode || 'auto') === 'manual'
      && (!payload.slurm_cpus || !payload.slurm_mem_mb || !payload.slurm_time)) {
    warnings.push({
      id: 'incomplete-slurm',
      message: 'Manual Slurm mode is missing CPU, memory, or wall-time values.',
    });
  }
  if (payload.execution_mode === 'eval' && payload.pricing_model === 'DDPG'
      && !payload.pretrained_model_path) {
    warnings.push({
      id: 'missing-model',
      message: 'DDPG evaluation is selected without an explicit pretrained model path.',
    });
  }
  if (Array.isArray(resource.warnings)) {
    resource.warnings.forEach((warning, index) => warnings.push({
      id: `resource-${index}`,
      message: String(warning),
    }));
  }

  return {
    payload,
    evidence,
    resolvedConfig,
    sections,
    warnings,
    targetMode,
    targetLabel,
    confirmationLabel: targetMode === 'remote'
      ? `Submit to ${targetLabel}`
      : 'Start local run',
  };
}
