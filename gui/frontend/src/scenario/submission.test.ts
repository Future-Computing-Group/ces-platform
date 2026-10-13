import { describe, expect, it } from 'vitest';

import type { SharedConfig } from '../App';
import { buildSubmissionPayload, describeRequestError } from './submission';


describe('scenario submission', () => {
  it('sends the portable placement contract without translation loss', () => {
    const placement: SharedConfig['placement'] = {
      coordinateSystem: 'cartesian_meters',
      devices: {
        mode: 'weighted_zones',
        zones: [{ id: 'devices', name: 'Devices', x: 300, y: 300, radius: 100, weight: 1 }],
      },
      edgeSites: [{
        id: 'local-edge', name: 'Local Edge', tier: 'LOCAL_EDGE', x: 300, y: 300,
        serverCount: 4, accessLatency: 0.002, accessBandwidth: 1000,
      }],
      cloudRegions: [],
    };
    const config = {
      experimentName: '  Figure 4 baseline  ', campaignName: '  camera-ready  ',
      computeTargets: [], selectedTargetId: 'local-default', controlArchitecture: 'Centralized',
      serverCount: 4, customServerCount: 4, heteroConfigs: undefined, seed: 42, iterations: 1,
      parallelSimulation: false, updateInterval: 1, simBatchSize: 100, waitForAllTasks: true,
      deviceCount: 100, duration: 60, loadPattern: 'steady', orchestration: 'EDGE_ONLY',
      ddpgConfig: {}, greedyConfig: {}, lyapunovConfig: {}, fixedPrice: 0.5, cloudConfig: {},
      economicsConfig: {}, mapLength: 900, mapWidth: 1200, coverageRadius: 48,
      decisionConfig: { policy: 'CARBON_FIRST' },
      sloConfig: { enforceDeadline: true, completionSafetyMargin: 1.1, minSuccessRate: 0.99 },
      carbonConfig: { enabled: true, edgeIntensityGco2PerKWh: 80 },
      homoConfig: {}, linkStrategy: 'tree', placementStrategy: 'degree', pricingModel: 'DDPG',
      executionMode: 'both', resourceMode: 'auto', resourceSpec: null, networkConfig: {},
      deviceClasses: {}, applications: [], placement,
    } as unknown as SharedConfig;

    const payload = buildSubmissionPayload(config, null);

    expect(payload.placement).toEqual(placement);
    expect(payload.decision_config).toEqual(config.decisionConfig);
    expect(payload.slo_config).toEqual(config.sloConfig);
    expect(payload.carbon_config).toEqual(config.carbonConfig);
    expect(payload.experiment_name).toBe('Figure 4 baseline');
    expect(payload.campaign_name).toBe('camera-ready');
  });

  it('creates a deterministic searchable name when identity is blank', () => {
    const config = {
      experimentName: '', campaignName: '', computeTargets: [], selectedTargetId: 'local-default',
      controlArchitecture: 'Hybrid', serverCount: 10, customServerCount: 10,
      heteroConfigs: undefined, seed: 77, iterations: 1, parallelSimulation: false,
      updateInterval: 1, simBatchSize: 100, waitForAllTasks: true, deviceCount: 100,
      duration: 60, loadPattern: 'bursty', orchestration: 'EDGE_ONLY', ddpgConfig: {},
      greedyConfig: {}, lyapunovConfig: {}, fixedPrice: 0.5, cloudConfig: {},
      economicsConfig: {}, mapLength: 900, mapWidth: 1200, coverageRadius: 48,
      placement: { coordinateSystem: 'cartesian_meters', devices: { mode: 'uniform', zones: [] }, edgeSites: [], cloudRegions: [] },
      homoConfig: {}, linkStrategy: 'tree', placementStrategy: 'degree', pricingModel: 'Lyapunov',
      executionMode: 'both', resourceMode: 'auto', resourceSpec: null, networkConfig: {},
      deviceClasses: {}, applications: [], publicationEvidenceRequired: true,
    } as unknown as SharedConfig;

    const payload = buildSubmissionPayload(config, null);

    expect(payload.experiment_name).toBe('H-Lyapunov-bursty-seed77');
    expect(payload.campaign_name).toBeNull();
  });

  it('submits immutable shared-cache fields for a Slurm target', () => {
    const digest = 'a'.repeat(64);
    const target = {
      id: 'roihu-cpu', name: 'CSC Roihu CPU', mode: 'remote', accessMethod: 'ssh',
      bastionHost: '', bastionPort: 22, bastionUser: '', targetHost: 'eisim-roihu',
      targetUser: 'vdo', sshKeyPath: '~/.ssh/id_ed25519',
      remoteDir: '/scratch/project_example/user/ces', useSshConfigHost: true,
      containerRuntime: 'apptainer', remoteScheduler: 'slurm', useSudo: false,
      runtimeArtifactMode: 'manual',
      containerImage: `docker://ghcr.io/example/ces@sha256:${digest}`,
      apptainerSifSha256: digest,
      runtimeArtifactCacheDir: '/scratch/project_example/user/.ces/runtime-artifacts',
      apptainerAuthfile: '/scratch/project_example/user/.secrets/auth.json',
      runtimeArtifactAllowMutable: false,
    };
    const config = {
      experimentName: '', campaignName: '', computeTargets: [target], selectedTargetId: target.id,
      controlArchitecture: 'Centralized', serverCount: 2, customServerCount: 2,
      heteroConfigs: undefined, seed: 1, iterations: 1, parallelSimulation: false,
      updateInterval: 1, simBatchSize: 10, waitForAllTasks: true, deviceCount: 10,
      duration: 1, loadPattern: 'steady', orchestration: 'EDGE_ONLY', ddpgConfig: {},
      greedyConfig: {}, lyapunovConfig: {}, fixedPrice: 0.5, cloudConfig: {},
      economicsConfig: {}, mapLength: 100, mapWidth: 100, coverageRadius: 20,
      placement: { coordinateSystem: 'cartesian_meters', devices: { mode: 'uniform', zones: [] }, edgeSites: [], cloudRegions: [] },
      homoConfig: {}, linkStrategy: 'tree', placementStrategy: 'degree', pricingModel: 'Stackelberg',
      executionMode: 'both', resourceMode: 'auto', resourceSpec: null, networkConfig: {},
      deviceClasses: {}, applications: [], publicationEvidenceRequired: true,
    } as unknown as SharedConfig;

    const payload = buildSubmissionPayload(config, null);

    expect(payload.container_image).toBe(target.containerImage);
    expect(payload.apptainer_sif_path).toBe('');
    expect(payload.apptainer_sif_sha256).toBe(digest);
    expect(payload.runtime_artifact_cache_dir).toBe(target.runtimeArtifactCacheDir);
    expect(payload.apptainer_authfile).toBe(target.apptainerAuthfile);
    expect(payload.publication_evidence_required).toBe(true);
  });

  it('serializes missing optional runtime digests as null', () => {
    const target = {
      id: 'local-default', name: 'Local', mode: 'local', accessMethod: 'ssh',
      containerRuntime: 'docker', containerDigest: '   ', apptainerSifSha256: '',
      runtimeArtifactMode: 'manual',
    };
    const config = {
      experimentName: '', campaignName: '', computeTargets: [target], selectedTargetId: target.id,
      controlArchitecture: 'Centralized', serverCount: 2, customServerCount: 2,
      heteroConfigs: undefined, seed: 1, iterations: 1, parallelSimulation: false,
      updateInterval: 1, simBatchSize: 10, waitForAllTasks: true, deviceCount: 10,
      duration: 1, loadPattern: 'steady', orchestration: 'EDGE_ONLY', ddpgConfig: {},
      greedyConfig: {}, lyapunovConfig: {}, fixedPrice: 0.5, cloudConfig: {},
      economicsConfig: {}, mapLength: 100, mapWidth: 100, coverageRadius: 20,
      placement: { coordinateSystem: 'cartesian_meters', devices: { mode: 'uniform', zones: [] }, edgeSites: [], cloudRegions: [] },
      homoConfig: {}, linkStrategy: 'tree', placementStrategy: 'degree', pricingModel: 'Stackelberg',
      executionMode: 'both', resourceMode: 'auto', resourceSpec: null, networkConfig: {},
      deviceClasses: {}, applications: [], publicationEvidenceRequired: false,
    } as unknown as SharedConfig;

    const payload = buildSubmissionPayload(config, null);

    expect(payload.container_digest).toBeNull();
    expect(payload.apptainer_sif_sha256).toBeNull();
  });

  it('resolves automatic Docker and HPC artifacts from backend-managed defaults', () => {
    const defaults = {
      defaultDockerImage: 'ces-sim:latest',
      defaultApptainerSif: 'ces-release.sif',
      runtimeArtifacts: {
        remoteDockerImage: 'registry.example/ces:release',
        remoteDockerDigest: 'a'.repeat(64),
        apptainerSource: '',
        apptainerSifPath: '',
        apptainerSifSha256: 'b'.repeat(64),
        runtimeArtifactCacheDir: '/shared/ces-cache',
      },
    };
    const base = {
      experimentName: '', campaignName: '', controlArchitecture: 'Centralized',
      serverCount: 2, customServerCount: 2, heteroConfigs: undefined, seed: 1, iterations: 1,
      parallelSimulation: false, updateInterval: 1, simBatchSize: 10, waitForAllTasks: true,
      deviceCount: 10, duration: 1, loadPattern: 'steady', orchestration: 'EDGE_ONLY',
      ddpgConfig: {}, greedyConfig: {}, lyapunovConfig: {}, fixedPrice: 0.5, cloudConfig: {},
      economicsConfig: {}, mapLength: 100, mapWidth: 100, coverageRadius: 20,
      placement: { coordinateSystem: 'cartesian_meters', devices: { mode: 'uniform', zones: [] }, edgeSites: [], cloudRegions: [] },
      homoConfig: {}, linkStrategy: 'tree', placementStrategy: 'degree', pricingModel: 'Stackelberg',
      executionMode: 'eval', resourceMode: 'auto', resourceSpec: null, networkConfig: {},
      deviceClasses: {}, applications: [], publicationEvidenceRequired: false,
    };
    const dockerTarget = {
      id: 'remote', name: 'Remote', mode: 'remote', accessMethod: 'ssh', remoteScheduler: 'direct',
      containerRuntime: 'docker', runtimeArtifactMode: 'auto', remoteDir: '/srv/ces',
    };
    const dockerPayload = buildSubmissionPayload({
      ...base, computeTargets: [dockerTarget], selectedTargetId: dockerTarget.id,
    } as unknown as SharedConfig, defaults);
    expect(dockerPayload).toMatchObject({
      runtime_artifact_mode: 'auto',
      container_image: 'registry.example/ces:release',
      container_digest: 'a'.repeat(64),
    });

    const hpcTarget = {
      ...dockerTarget, id: 'hpc', name: 'HPC', remoteScheduler: 'slurm',
      containerRuntime: 'apptainer', remoteDir: '/scratch/project/ces',
    };
    const hpcPayload = buildSubmissionPayload({
      ...base, computeTargets: [hpcTarget], selectedTargetId: hpcTarget.id,
    } as unknown as SharedConfig, defaults);
    expect(hpcPayload).toMatchObject({
      runtime_artifact_mode: 'auto',
      container_image: '',
      apptainer_sif_path: '/scratch/project/ces/images/ces-release.sif',
      apptainer_sif_sha256: 'b'.repeat(64),
      runtime_artifact_cache_dir: '/shared/ces-cache',
    });
  });

  it('includes validation field paths in API errors', () => {
    const error = {
      isAxiosError: true,
      response: {
        data: {
          detail: [
            { loc: ['body', 'container_digest'], msg: 'Must be a complete SHA-256 digest' },
            { loc: ['body', 'apptainer_sif_sha256'], msg: 'Must be a complete SHA-256 digest' },
          ],
        },
      },
    };

    expect(describeRequestError(error)).toBe(
      'container_digest: Must be a complete SHA-256 digest; '
      + 'apptainer_sif_sha256: Must be a complete SHA-256 digest',
    );
  });
});
