import { describe, expect, it } from 'vitest';

import type { SharedConfig } from '../App';
import { createScenarioDocument } from './document';
import { createSupervisorDemoConfig, SUPERVISOR_DEMO_PRESET } from './presets';

function currentConfiguration(): SharedConfig {
  return {
    experimentName: 'work-in-progress',
    campaignName: 'private-campaign',
    computeTargets: [
      { id: 'remote-only', name: 'Remote', mode: 'remote' },
      { id: 'local-laptop', name: 'Local laptop', mode: 'local' },
    ],
    selectedTargetId: 'remote-only',
    targetCheckResults: {
      'remote-only': { reachable: false, status: 'not-ready' },
      'local-laptop': { reachable: true, status: 'ready' },
    },
    targetHost: 'private.example',
    sshKeyPath: '/private/key',
  } as unknown as SharedConfig;
}

describe('Supervisor demo preset', () => {
  it('loads a bounded, local, reproducible two-provider tour', () => {
    const current = currentConfiguration();
    const result = createSupervisorDemoConfig(current);

    expect(SUPERVISOR_DEMO_PRESET.version).toBe(1);
    expect(result.experimentName).toBe('supervisor-demo');
    expect(result.campaignName).toBe('ces-guided-tour');
    expect(result.duration).toBe(1);
    expect(result.iterations).toBe(1);
    expect(result.deviceCount).toBe(20);
    expect(result.seed).toBe(42);
    expect(result.selectedTargetId).toBe('local-laptop');
    expect(result.executionMode).toBe('eval');
    expect(result.resourceMode).toBe('auto');
    expect(result.resourceSpec).toBeNull();
    expect(result.providerMode).toBe(true);
    expect(result.brokerConfig).toEqual({
      enabled: true,
      tieBreaking: 'SEEDED_UNIFORM',
      requireSymmetricInfrastructure: true,
      allowLocalExecution: false,
    });
    expect(result.workloadCalibration).toEqual({
      mode: 'TARGET_EDGE_UTILIZATION',
      targetEdgeUtilization: 0.10,
    });
    expect(result.decisionConfig.policy).toBe('CARBON_FIRST');
    expect(result.sloConfig.enforceDeadline).toBe(true);
    expect(result.waitForAllTasks).toBe(true);
  });

  it('constructs physically paired providers and Cloud regions', () => {
    const result = createSupervisorDemoConfig(currentConfiguration());
    const [providerA, providerB] = result.providers;
    const [cloudA, cloudB] = result.placement.cloudRegions;

    expect(providerA.serverCount).toBe(providerB.serverCount);
    expect(providerA.controlTopology).toBe('CENTRALIZED');
    expect(providerA.pricing.model).toBe('FIXED');
    expect(providerB.controlTopology).toBe('DECENTRALIZED');
    expect(providerB.pricing.model).toBe('LOAD_PROPORTIONAL');
    expect(result.cloudConfig.count).toBe(2);
    expect(cloudA.providerId).toBe(providerA.id);
    expect(cloudB.providerId).toBe(providerB.id);
    expect({ ...cloudA, id: undefined, name: undefined, providerId: undefined }).toEqual({
      ...cloudB,
      id: undefined,
      name: undefined,
      providerId: undefined,
    });

    const classes = Object.values(result.heteroConfigs ?? {});
    expect(classes.reduce((sum, config) => sum + config.count, 0)).toBe(6);
    expect(classes.every(config => config.count % 2 === 0)).toBe(true);
  });

  it('retains machine-local targets without leaking them into portable exports', () => {
    const current = currentConfiguration();
    const result = createSupervisorDemoConfig(current);
    const portable = JSON.stringify(createScenarioDocument(result, '2026-08-12T00:00:00.000Z'));

    expect(result.computeTargets).toBe(current.computeTargets);
    expect(result.targetCheckResults).toBe(current.targetCheckResults);
    expect(result.targetHost).toBe('private.example');
    expect(portable).not.toContain('private.example');
    expect(portable).not.toContain('/private/key');
    expect(portable).not.toContain('computeTargets');
  });

  it('is deterministic and leaves the input untouched', () => {
    const current = currentConfiguration();
    const first = createSupervisorDemoConfig(current);
    const second = createSupervisorDemoConfig(current);

    expect(createScenarioDocument(first, '2026-08-12T00:00:00.000Z').config)
      .toEqual(createScenarioDocument(second, '2026-08-12T00:00:00.000Z').config);
    expect(current.experimentName).toBe('work-in-progress');
    expect(current.selectedTargetId).toBe('remote-only');
  });

  it('falls back to the selected target when no local target exists', () => {
    const current = currentConfiguration();
    current.computeTargets = current.computeTargets.filter(target => target.mode === 'remote');

    expect(createSupervisorDemoConfig(current).selectedTargetId).toBe('remote-only');
  });
});
