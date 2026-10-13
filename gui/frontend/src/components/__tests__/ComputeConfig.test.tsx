import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, waitFor, fireEvent } from '@testing-library/react';
import axios from 'axios';
import ComputeConfig from '../ComputeConfig';
import type { SharedConfig } from '../../App';
import { BACKEND_URL } from '../../config';

vi.mock('axios', () => ({
  default: {
    post: vi.fn(),
  },
}));

const mockedAxios = axios as unknown as {
  post: ReturnType<typeof vi.fn>;
};

function makeConfig(): SharedConfig {
  return {
    controlArchitecture: 'Centralized',
    orchestration: 'EDGE_ONLY',
    serverCount: 20,
    customServerCount: 50,
    pricingModel: 'DDPG',
    pricingCategory: 'rl',
    executionMode: 'both',
    ddpgConfig: {
      randomDecisionSteps: 0,
      replayBufferSize: 2000,
      batchSize: 128,
      discountFactor: 0.99,
      learningRateActor: 0.001,
      learningRateCritic: 0.001,
      tau: 0.005,
      modelUpdates: 1,
      noiseSD: 0.5,
      noiseDecay: 0.000001,
    },
    greedyConfig: { lowThreshold: 0.3, highThreshold: 0.7 },
    lyapunovConfig: { v: 10 },
    mapLength: 1100,
    mapWidth: 1100,
    coverageRadius: 48,
    bastionHost: '',
    bastionPort: 22,
    bastionUser: '',
    targetHost: '',
    targetUser: '',
    sshKeyPath: '~/.ssh/id_ed25519',
    remoteDir: '',
    heteroConfigs: undefined,
    homoConfig: {
      cores: 10,
      mips: 10000,
      ram: 32000,
      storage: 100000,
      idleConsumption: 50,
      maxConsumption: 100,
    },
    linkStrategy: 'tree',
    placementStrategy: 'degree',
    computeTargets: [
      {
        id: 'local-default',
        name: 'Local Machine',
        mode: 'local',
        accessMethod: 'ssh',
        bastionHost: '',
        bastionPort: 22,
        bastionUser: '',
        targetHost: '',
        targetUser: '',
        sshKeyPath: '~/.ssh/id_ed25519',
        remoteDir: '',
      },
    ],
    selectedTargetId: 'local-default',
    targetCheckResults: {},
    loadPattern: 'steady',
    seed: 42,
    duration: 60,
    iterations: 100,
    deviceCount: 1000,
    resourceMode: 'auto',
    resourceSpec: null,
  };
}

function renderWithState() {
  let config = makeConfig();
  const setSharedConfig = vi.fn((updater: any) => {
    config = typeof updater === 'function' ? updater(config) : updater;
  });
  const view = render(<ComputeConfig sharedConfig={config} setSharedConfig={setSharedConfig as any} />);
  return { ...view, setSharedConfig, getConfig: () => config, rerenderWith: () => view.rerender(<ComputeConfig sharedConfig={config} setSharedConfig={setSharedConfig as any} />) };
}

describe('ComputeConfig', () => {
  beforeEach(() => {
    mockedAxios.post.mockResolvedValue({
      data: { data: { reachable: true, status: 'online', specs: { hostname: 'test-host' }, message: 'ok' } },
    });
  });

  it('adds remote target profiles', async () => {
    const t = renderWithState();
    await act(async () => {
      screen.getByTitle('Add Remote').click();
    });
    t.rerenderWith();
    expect(t.getConfig().computeTargets.length).toBe(2);
  });

  it('updates selected target fields', async () => {
    const t = renderWithState();
    await act(async () => {
      screen.getByTitle('Add Remote').click();
    });
    t.rerenderWith();

    const nameInput = screen.getByDisplayValue(/Remote Docker/i);
    await act(async () => {
      fireEvent.change(nameInput, { target: { value: 'GPU Cluster A' } });
    });
    t.rerenderWith();

    expect(t.getConfig().computeTargets.some(x => x.name === 'GPU Cluster A')).toBe(true);
  });

  it('checks reachability/specs via backend endpoint', async () => {
    const t = renderWithState();
    await act(async () => {
      screen.getByRole('button', { name: /Check Now/i }).click();
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalled();
      const [url, body] = mockedAxios.post.mock.calls[0];
      expect(url).toBe(`${BACKEND_URL}/api/targets/check`);
      expect(body).toMatchObject({ mode: 'local', name: 'Local Machine' });
    });
    t.rerenderWith();
    expect(screen.getByText(/Online & Ready/i)).toBeInTheDocument();
  });

  it('prevents removing the last target', () => {
    renderWithState();
    const removeBtn = screen.getByRole('button', { name: /Delete/i });
    expect(removeBtn).toBeDisabled();
  });

  it('checks all targets and persists results to sharedConfig', async () => {
    const t = renderWithState();
    await act(async () => {
      screen.getByTitle('Add Remote').click();
    });
    t.rerenderWith();

    await act(async () => {
      screen.getByRole('button', { name: /Check All Reachability/i }).click();
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledTimes(2);
    });
    const results = t.getConfig().targetCheckResults;
    expect(results).toBeDefined();
    expect(Object.keys(results || {}).length).toBe(2);
  });

  it('creates CPU-safe HPC targets with the Slurm and Apptainer contract', async () => {
    const t = renderWithState();
    await act(async () => {
      screen.getByRole('button', { name: 'Add HPC Slurm target' }).click();
    });

    const target = t.getConfig().computeTargets.at(-1);
    expect(target).toMatchObject({
      mode: 'remote',
      remoteScheduler: 'slurm',
      containerRuntime: 'apptainer',
      slurmPartition: '',
      slurmGresGpu: '',
      useSudo: false,
    });
  });

  it('normalizes the runtime contract and invalidates readiness when environment changes', async () => {
    const config = makeConfig();
    config.targetCheckResults = {
      'local-default': { reachable: true, status: 'online' },
    };
    let current = config;
    const setSharedConfig = vi.fn((updater: any) => {
      current = typeof updater === 'function' ? updater(current) : updater;
    });
    const view = render(
      <ComputeConfig sharedConfig={current} setSharedConfig={setSharedConfig as any} systemDefaults={null} />,
    );

    await act(async () => {
      screen.getByRole('button', { name: 'HPC' }).click();
    });
    view.rerender(<ComputeConfig sharedConfig={current} setSharedConfig={setSharedConfig as any} systemDefaults={null} />);

    expect(current.computeTargets[0]).toMatchObject({
      mode: 'remote',
      remoteScheduler: 'slurm',
      containerRuntime: 'apptainer',
      useSudo: false,
    });
    expect(current.targetCheckResults?.['local-default']).toBeUndefined();

    await act(async () => {
      screen.getByRole('button', { name: 'Local' }).click();
    });
    expect(current.computeTargets[0]).toMatchObject({
      mode: 'local',
      remoteScheduler: 'direct',
      containerRuntime: 'docker',
    });
  });

  it('does not restore a stale readiness result when a profile changes during its probe', async () => {
    let resolveProbe: ((value: unknown) => void) | undefined;
    mockedAxios.post.mockReturnValueOnce(new Promise(resolve => { resolveProbe = resolve; }));
    const t = renderWithState();

    await act(async () => {
      screen.getByRole('button', { name: /Check Now/i }).click();
    });
    await act(async () => {
      fireEvent.change(screen.getByDisplayValue('Local Machine'), { target: { value: 'Changed Local' } });
    });
    t.rerenderWith();
    await act(async () => {
      resolveProbe?.({
        data: { data: { reachable: true, status: 'online', message: 'old result' } },
      });
    });

    expect(t.getConfig().targetCheckResults?.['local-default']).toBeUndefined();
  });

  it('uses a system-managed runtime by default and hides artifact path inputs', async () => {
    const t = renderWithState();
    await act(async () => {
      screen.getByRole('button', { name: 'Add remote Docker target' }).click();
    });
    t.rerenderWith();

    expect(screen.getByText('System-managed runtime')).toBeInTheDocument();
    expect(screen.queryByText('Image Digest (Recommended)')).not.toBeInTheDocument();

    await act(async () => {
      screen.getByRole('button', { name: 'Advanced' }).click();
    });
    t.rerenderWith();

    expect(screen.getByText('Image Digest (Recommended)')).toBeInTheDocument();
    expect(t.getConfig().computeTargets.at(-1)?.runtimeArtifactMode).toBe('manual');
  });
});
