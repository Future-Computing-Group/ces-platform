import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, waitFor, screen, fireEvent, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import axios from 'axios';
import TrainingDashboard from '../TrainingDashboard';

vi.mock('axios', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

const mockedAxios = axios as unknown as { get: ReturnType<typeof vi.fn>; post: ReturnType<typeof vi.fn> };

function makeActiveStatus(rows: any[]) {
  return { status: 'success', data: rows };
}

function makeBatchMetrics(entries: Record<string, any>) {
  return { status: 'success', data: entries };
}

describe('TrainingDashboard', () => {
  beforeEach(() => {
    mockedAxios.post.mockResolvedValue({ data: { status: 'success' } });
    mockedAxios.get.mockImplementation((url: string) => {
      if (url.includes('/api/queue/active-status')) {
        return Promise.resolve({
          data: makeActiveStatus([
            {
              id: 'exp-1', status: 'running', pricingModel: 'Lyapunov', targetName: 'eisim-puhti',
              topology: 'C', serverCount: 20, deviceCount: 1000, remoteJobId: '99001',
            },
          ]),
        });
      }
      if (url.includes('/api/queue/batch-metrics')) {
        return Promise.resolve({
          data: makeBatchMetrics({
            'exp-1': {
              status: 'running',
              successRate: 67.1,
              avgExecutionDelay: 0.678,
              energyConsumption: 3817.51,
              targetName: 'eisim-puhti',
              topology: 'C',
              serverCount: 20,
              deviceCount: 1000,
              remoteJobId: '99001',
              pricingModel: 'Lyapunov',
            },
          }),
        });
      }
      if (url.includes('/api/queue/exp-1')) {
        return Promise.resolve({
          data: {
            id: 'exp-1',
            status: 'running',
            created_at: '2026-04-04T08:00:00Z',
            started_at: '2026-04-04T08:01:00Z',
            config: {
              pricing_model: 'Lyapunov',
              topology: 'C',
              server_count: 20,
              device_count: 1000,
              target_name: 'eisim-puhti',
              remote_scheduler: 'slurm',
            },
          },
        });
      }
      return Promise.resolve({ data: { status: 'success', data: [] } });
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('loads active sessions from global active-status when no explicit ids are provided', async () => {
    render(
      <MemoryRouter>
        <TrainingDashboard expIds={[]} />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText(/Active Simulations/i)).toBeInTheDocument();
      expect(screen.getByText('exp-1')).toBeInTheDocument();
    });

    expect(mockedAxios.get).toHaveBeenCalledWith(expect.stringContaining('/api/queue/active-status'));
    expect(screen.queryByText(/Training Dashboard/i)).not.toBeInTheDocument();
  });

  it('shows live basic metrics and allows stopping a running simulation', async () => {
    render(
      <MemoryRouter>
        <TrainingDashboard expIds={['exp-1']} />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('67.1%')).toBeInTheDocument();
      expect(screen.getByText('0.678s')).toBeInTheDocument();
      expect(screen.getByText('3817.5 Wh')).toBeInTheDocument();
      const card = screen.getByTestId('sim-card-exp-1');
      expect(within(card).getByText('Lyapunov')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTitle('Stop simulation'));
    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledWith(expect.stringContaining('/api/queue/exp-1/stop'));
    });
  });

  it('renders backend-target badge and SLURM job id on remote job cards', async () => {
    render(
      <MemoryRouter>
        <TrainingDashboard expIds={['exp-1']} />
      </MemoryRouter>
    );

    await waitFor(() => {
      // Backend target badge ("PUHTI" stripped from "eisim-puhti")
      expect(screen.getByText('PUHTI')).toBeInTheDocument();
      // SLURM job id badge
      expect(screen.getByText(/SLURM #99001/i)).toBeInTheDocument();
    });
  });

  it('renders the filter bar with target/status/pricing/topology dropdowns and a search input', async () => {
    render(
      <MemoryRouter>
        <TrainingDashboard expIds={['exp-1']} />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('exp-1')).toBeInTheDocument();
    });

    expect(screen.getByLabelText(/Filter by backend target/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Filter by status/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Filter by pricing model/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Filter by topology/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Search active simulations/i)).toBeInTheDocument();
  });

  it('filters the card grid when a non-matching backend target is selected', async () => {
    // Two jobs on different targets
    mockedAxios.get.mockImplementation((url: string) => {
      if (url.includes('/api/queue/active-status')) {
        return Promise.resolve({
          data: makeActiveStatus([
            { id: 'puhti-1', status: 'running', pricingModel: 'Lyapunov', targetName: 'eisim-puhti', topology: 'C' },
            { id: 'mahti-1', status: 'running', pricingModel: 'DDPG', targetName: 'eisim-mahti', topology: 'D' },
          ]),
        });
      }
      if (url.includes('/api/queue/batch-metrics')) {
        return Promise.resolve({
          data: makeBatchMetrics({
            'puhti-1': { status: 'running', targetName: 'eisim-puhti', pricingModel: 'Lyapunov', topology: 'C' },
            'mahti-1': { status: 'running', targetName: 'eisim-mahti', pricingModel: 'DDPG', topology: 'D' },
          }),
        });
      }
      if (url.includes('/api/queue/puhti-1') || url.includes('/api/queue/mahti-1')) {
        const target = url.includes('puhti') ? 'eisim-puhti' : 'eisim-mahti';
        return Promise.resolve({
          data: {
            id: target === 'eisim-puhti' ? 'puhti-1' : 'mahti-1',
            status: 'running',
            started_at: '2026-04-04T08:01:00Z',
            config: { pricing_model: target === 'eisim-puhti' ? 'Lyapunov' : 'DDPG', target_name: target },
          },
        });
      }
      return Promise.resolve({ data: { status: 'success', data: [] } });
    });

    render(
      <MemoryRouter>
        <TrainingDashboard expIds={[]} />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('puhti-1')).toBeInTheDocument();
      expect(screen.getByText('mahti-1')).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Filter by backend target/i), { target: { value: 'eisim-puhti' } });

    await waitFor(() => {
      expect(screen.getByText('puhti-1')).toBeInTheDocument();
      expect(screen.queryByText('mahti-1')).not.toBeInTheDocument();
    });
    expect(screen.getByTestId('active-count').textContent).toMatch(/1\s*\/\s*2/);
  });

  it('shows an empty filter state and a clear-filters control when search excludes all jobs', async () => {
    render(
      <MemoryRouter>
        <TrainingDashboard expIds={['exp-1']} />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('exp-1')).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Search active simulations/i), { target: { value: 'zzz-no-match' } });

    await waitFor(() => {
      expect(screen.getByTestId('no-matches')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('reset-filters'));
    await waitFor(() => {
      expect(screen.getByText('exp-1')).toBeInTheDocument();
    });
  });
});
