import { describe, expect, it } from 'vitest';

import { createRunReview } from './review';
import type { ConfigurationEvidence, SubmissionPayload } from './submission';

const evidence: ConfigurationEvidence = {
  schemaVersion: '2.0',
  configSha256: 'b'.repeat(64),
  canonicalization: 'json-sort-keys-v1',
  nodeCount: 12,
  linkCount: 11,
  serverCount: 4,
};

function payload(overrides: Partial<SubmissionPayload> = {}): SubmissionPayload {
  return {
    topology: 'H',
    server_count: 4,
    heterogeneous: false,
    seed: 42,
    iterations: 1,
    parallel_simulation: false,
    update_interval: 1,
    sim_batch_size: 100,
    wait_for_all_tasks: true,
    device_count: 100,
    duration: 60,
    target: 'local',
    target_name: 'Local machine',
    load_pattern: 'steady',
    orchestration: 'EDGE,CLOUD',
    pricing_model: 'GREEDY',
    execution_mode: 'eval',
    container_image: 'ces-sim:latest',
    placement: {
      devices: { mode: 'uniform' },
      edgeSites: [],
      cloudRegions: [],
    },
    decision_config: { policy: 'LATENCY_FIRST' },
    slo_config: { minSuccessRate: 0.95, enforceDeadline: true },
    carbon_config: {
      enabled: true,
      deviceIntensityGco2PerKWh: 400,
      edgeIntensityGco2PerKWh: 300,
      defaultCloudIntensityGco2PerKWh: 250,
      sourceLabel: 'User-specified fixed factors',
    },
    economics_config: { currencyCode: 'EUR', powerUsageEffectiveness: 1.2 },
    ...overrides,
  };
}

describe('createRunReview', () => {
  it('builds an explicit local-run review with reproducibility warnings', () => {
    const review = createRunReview(payload(), evidence, { version: '2.0' });

    expect(review.confirmationLabel).toBe('Start local run');
    expect(review.sections.map(section => section.title)).toEqual([
      'Identity and reproducibility',
      'Provider market and broker',
      'Continuum and workload',
      'Decision model and SLOs',
      'Carbon and economics assumptions',
      'Local execution',
    ]);
    expect(review.warnings.map(warning => warning.id)).toEqual(
      expect.arrayContaining(['low-iterations', 'carbon-provenance', 'mutable-image']),
    );
  });

  it('freezes serializable submission values and labels a remote target precisely', () => {
    const original = payload({
      target: 'remote',
      target_name: 'Puhti GPU',
      target_host: 'puhti.csc.fi',
      remote_scheduler: 'slurm',
      slurm_resource_mode: 'manual',
      slurm_cpus: 8,
      slurm_mem_mb: 32000,
      slurm_time: '01:00:00',
      iterations: 5,
    });
    const review = createRunReview(original, evidence, { version: '2.0' });
    original.seed = 999;

    expect(review.confirmationLabel).toBe('Submit to Puhti GPU');
    expect(review.sections.at(-1)?.title).toBe('Remote execution');
    expect(review.payload.seed).toBe(42);
    expect(review.warnings.map(warning => warning.id)).not.toContain('incomplete-slurm');
  });

  it('does not present legacy global pricing or architecture as provider-mode semantics', () => {
    const review = createRunReview(payload({ pricing_model: 'DDPG', execution_mode: 'eval' }), evidence, {
      version: '2.0',
      providers: [
        {
          id: 'provider-a', name: 'Provider A', serverCount: 2,
          controlTopology: 'CENTRALIZED',
          pricing: { model: 'FIXED', fixed: { price: 0.45 }, greedy: {} },
        },
        {
          id: 'provider-b', name: 'Provider B', serverCount: 2,
          controlTopology: 'DECENTRALIZED',
          pricing: {
            model: 'LOAD_PROPORTIONAL', fixed: { price: 0.45 },
            greedy: { lowThreshold: 0.3, highThreshold: 0.7, minimumPrice: 0.3, maximumPrice: 1 },
          },
        },
      ],
      broker: {
        enabled: true,
        tieBreaking: 'SEEDED_UNIFORM',
        requireSymmetricInfrastructure: true,
        allowLocalExecution: false,
      },
    });
    const continuum = review.sections.find(section => section.id === 'continuum');
    const objectives = review.sections.find(section => section.id === 'objectives');

    expect(continuum?.items).toContainEqual({
      label: 'Provider control',
      value: 'Provider-specific (see provider market)',
    });
    expect(objectives?.items).toContainEqual({
      label: 'Pricing semantics',
      value: 'Provider-specific posted-price rules',
    });
    expect(objectives?.items).not.toContainEqual(expect.objectContaining({ value: 'DDPG' }));
  });
});
