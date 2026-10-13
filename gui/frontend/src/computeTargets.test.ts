import { describe, expect, it, vi } from 'vitest';

import {
  COMPUTE_TARGET_STORAGE_KEY,
  createDefaultComputeTargets,
  executionEnvironment,
  loadComputeTargetPreferences,
  normalizeTargetEnvironment,
  saveComputeTargetPreferences,
} from './computeTargets';

describe('compute target profiles', () => {
  it('ships portable, CPU-safe choices for all three execution environments', () => {
    const targets = createDefaultComputeTargets();

    expect(targets.map(executionEnvironment)).toEqual(['local', 'remote-docker', 'hpc-slurm']);
    expect(targets[2]).toMatchObject({
      targetHost: '',
      targetUser: '',
      remoteDir: '',
      slurmPartition: '',
      slurmGresGpu: '',
      containerRuntime: 'apptainer',
      remoteScheduler: 'slurm',
    });
    expect(targets[2].slurmAccount).toBeUndefined();
  });

  it('removes contradictory scheduler and runtime state when moving back to local', () => {
    const hpc = createDefaultComputeTargets()[2];
    const local = normalizeTargetEnvironment(hpc, 'local');

    expect(local).toMatchObject({
      mode: 'local',
      containerRuntime: 'docker',
      remoteScheduler: 'direct',
      useSudo: false,
    });
  });

  it('round-trips saved profiles and the selected target', () => {
    let stored = '';
    const storage = {
      getItem: vi.fn(() => stored || null),
      setItem: vi.fn((_key: string, value: string) => { stored = value; }),
    };
    const defaults = createDefaultComputeTargets();
    const customTargets = defaults.map(target => (
      target.id === 'remote-default' ? { ...target, targetHost: 'research-node' } : target
    ));

    saveComputeTargetPreferences({
      targets: customTargets,
      selectedTargetId: 'remote-default',
    }, storage);
    const loaded = loadComputeTargetPreferences(defaults, 'local-default', storage);

    expect(storage.setItem).toHaveBeenCalledWith(COMPUTE_TARGET_STORAGE_KEY, expect.any(String));
    expect(loaded.selectedTargetId).toBe('remote-default');
    expect(loaded.targets.find(target => target.id === 'remote-default')?.targetHost).toBe('research-node');
  });

  it('falls back safely when saved browser state is malformed', () => {
    const defaults = createDefaultComputeTargets();
    const storage = { getItem: vi.fn(() => '{not-json') };

    expect(loadComputeTargetPreferences(defaults, 'local-default', storage)).toEqual({
      targets: defaults,
      selectedTargetId: 'local-default',
    });
  });
});
