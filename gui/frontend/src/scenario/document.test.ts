import { describe, expect, it } from 'vitest';

import type { SharedConfig } from '../App';
import {
  applyScenarioDocument,
  createScenarioDocument,
  parseScenarioDocument,
  SCENARIO_DOCUMENT_SCHEMA,
} from './document';

const config = {
  experimentName: 'Figure 4 baseline',
  campaignName: 'camera-ready',
  controlArchitecture: 'Centralized',
  orchestration: 'EDGE_ONLY',
  serverCount: 20,
  customServerCount: 50,
  pricingModel: 'DDPG',
  pricingCategory: 'rl',
  executionMode: 'both',
  ddpgConfig: {},
  greedyConfig: {},
  lyapunovConfig: {},
  fixedPrice: 0.5,
  cloudConfig: {},
  economicsConfig: {},
  decisionConfig: { policy: 'WEIGHTED' },
  sloConfig: { enforceDeadline: true, completionSafetyMargin: 1, minSuccessRate: 0.95 },
  carbonConfig: { enabled: true, edgeIntensityGco2PerKWh: 200 },
  providerMode: true,
  providers: [
    { id: 'provider-a', name: 'Provider A', serverCount: 10, controlTopology: 'CENTRALIZED', pricing: { model: 'FIXED', fixed: { price: 0.5 }, greedy: { lowThreshold: 0.3, highThreshold: 0.7, minimumPrice: 0.3, maximumPrice: 1.0 } } },
    { id: 'provider-b', name: 'Provider B', serverCount: 10, controlTopology: 'DECENTRALIZED', pricing: { model: 'LOAD_PROPORTIONAL', fixed: { price: 0.5 }, greedy: { lowThreshold: 0.3, highThreshold: 0.7, minimumPrice: 0.3, maximumPrice: 1.0 } } },
  ],
  brokerConfig: {
    enabled: true,
    tieBreaking: 'SEEDED_UNIFORM',
    requireSymmetricInfrastructure: true,
    allowLocalExecution: false,
  },
  mapLength: 1100,
  mapWidth: 1100,
  coverageRadius: 48,
  placement: {
    coordinateSystem: 'cartesian_meters',
    devices: { mode: 'uniform', zones: [] },
    edgeSites: [],
    cloudRegions: [],
  },
  heteroConfigs: {},
  homoConfig: {},
  linkStrategy: 'tree',
  placementStrategy: 'degree',
  loadPattern: 'steady',
  seed: 42,
  duration: 60,
  iterations: 1,
  parallelSimulation: false,
  updateInterval: 1,
  simBatchSize: 100,
  waitForAllTasks: true,
  deviceCount: 1000,
  networkConfig: {},
  deviceClasses: {},
  applications: [],
  computeTargets: [{ id: 'local-default' }],
  selectedTargetId: 'local-default',
  targetCheckResults: { 'local-default': { reachable: true } },
  targetHost: 'private.example',
  sshKeyPath: '/private/key',
} as unknown as SharedConfig;

describe('scenario documents', () => {
  it('exports scientific configuration without target credentials or paths', () => {
    const document = createScenarioDocument(config, '2026-08-11T00:00:00.000Z');
    const serialized = JSON.stringify(document);

    expect(document.schema).toBe(SCENARIO_DOCUMENT_SCHEMA);
    expect(document.config.seed).toBe(42);
    expect(document.config.experimentName).toBe('Figure 4 baseline');
    expect(document.config.campaignName).toBe('camera-ready');
    expect(document.config.placement.coordinateSystem).toBe('cartesian_meters');
    expect(document.config.decisionConfig.policy).toBe('WEIGHTED');
    expect(serialized).not.toContain('private.example');
    expect(serialized).not.toContain('/private/key');
    expect(serialized).not.toContain('computeTargets');
  });

  it('keeps local execution targets when importing a portable scenario', () => {
    const document = parseScenarioDocument(JSON.parse(JSON.stringify(
      createScenarioDocument({ ...config, seed: 99, heteroConfigs: undefined }),
    )));
    const result = applyScenarioDocument(config, document);

    expect(result.seed).toBe(99);
    expect(result.computeTargets).toBe(config.computeTargets);
    expect(result.selectedTargetId).toBe('local-default');
    expect(result.targetCheckResults).toBe(config.targetCheckResults);
  });

  it('accepts older v1 scenario files that predate identity fields', () => {
    const legacy = createScenarioDocument(config) as unknown as { schema: string; exportedAt: string; config: Record<string, unknown> };
    legacy.schema = 'ces-scenario/v1';
    delete legacy.config.experimentName;
    delete legacy.config.campaignName;
    delete legacy.config.providerMode;
    delete legacy.config.providers;
    delete legacy.config.brokerConfig;

    const parsed = parseScenarioDocument(legacy);
    const result = applyScenarioDocument(config, parsed);

    expect(result.experimentName).toBe('Figure 4 baseline');
    expect(result.campaignName).toBe('camera-ready');
  });

  it('fills posted-price bounds in older v2 provider documents', () => {
    const document = JSON.parse(JSON.stringify(createScenarioDocument(config))) as unknown as {
      schema: string;
      exportedAt: string;
      config: SharedConfig;
    };
    const greedy = document.config.providers[1].pricing.greedy as Partial<
      typeof document.config.providers[1]['pricing']['greedy']
    >;
    delete greedy.minimumPrice;
    delete greedy.maximumPrice;

    const result = applyScenarioDocument(config, parseScenarioDocument(document));

    expect(result.providers[1].pricing.greedy.minimumPrice).toBe(0.3);
    expect(result.providers[1].pricing.greedy.maximumPrice).toBe(1.0);
  });

  it('rejects unknown schemas and incomplete documents', () => {
    expect(() => parseScenarioDocument({ schema: 'ces-scenario/v3', config: {} }))
      .toThrow(/Unsupported scenario schema/);
    expect(() => parseScenarioDocument({ schema: SCENARIO_DOCUMENT_SCHEMA, config: {} }))
      .toThrow(/missing required fields/);
  });
});
