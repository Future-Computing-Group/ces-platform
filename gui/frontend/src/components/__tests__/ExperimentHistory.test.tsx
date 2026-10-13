import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { render, screen, waitFor, act, fireEvent } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import axios from 'axios';

vi.mock('axios', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

const mockedAxios = axios as unknown as { get: ReturnType<typeof vi.fn>; post: ReturnType<typeof vi.fn> };

import ExperimentHistory from '../ExperimentHistory';

describe('ExperimentHistory', () => {
  beforeEach(() => {
    mockedAxios.get.mockResolvedValue({
      data: {
        status: 'success',
        data: [
          {
            id: 'exp-1',
            experimentName: 'Baseline DDPG',
            campaignName: 'Figure 4',
            status: 'completed',
            topology: 'C',
            pricingModel: 'DDPG',
            serverCount: 20,
            backendTarget: { name: 'eisim-puhti' },
            startTime: '2023-01-01T10:00:00Z',
            batchId: 'batch-A',
          },
          {
            id: 'exp-2',
            experimentName: 'Burst sensitivity',
            campaignName: 'Figure 5',
            status: 'running',
            topology: 'H',
            pricingModel: 'Stackelberg',
            serverCount: 10,
            targetHost: 'Local Machine',
            startTime: '2023-01-01T11:00:00Z',
            batchId: 'batch-A',
          },
          {
            id: 'exp-3',
            status: 'failed',
            topology: 'D',
            pricingModel: 'Lyapunov',
            serverCount: 5,
            targetHost: 'eisim-mahti',
            startTime: '2023-01-01T12:00:00Z',
          }
        ]
      }
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders history page with experiments', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/Experiment history/i)).toBeInTheDocument();
    });

    expect(screen.getByRole('columnheader', { name: 'Experiment' })).toBeInTheDocument();
    expect(screen.getByText('Baseline DDPG')).toBeInTheDocument();
    expect(screen.getByText(/Campaign · Figure 4/)).toBeInTheDocument();
    expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
    expect(screen.getByText(/exp-2/i)).toBeInTheDocument();
    expect(screen.getByText(/exp-3/i)).toBeInTheDocument();
  });

  it('loads history once on initial mount', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/Experiment history/i)).toBeInTheDocument();
    });

    const historyCalls = mockedAxios.get.mock.calls.filter(
      ([url]) => String(url).includes('/api/experiments/history')
    );
    expect(historyCalls.length).toBe(1);
  });

  it('displays correct status badges', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText('COMPLETED')).toBeInTheDocument();
    });
    expect(screen.getByText('RUNNING')).toBeInTheDocument();
    expect(screen.getByText('FAILED')).toBeInTheDocument();
  });

  it('shows no results message when database is empty', async () => {
    mockedAxios.get.mockResolvedValue({ data: { status: 'success', data: [] } });

    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/No simulation archives found/i)).toBeInTheDocument();
    });
  });

  it('renders all filter controls correctly', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
    });

    expect(screen.getByLabelText(/Search experiment history/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Filter by backend target/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Filter by status/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Filter by pricing model/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Filter by topology/i)).toBeInTheDocument();
  });

  it('filters by backend target dropdown correctly', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
      expect(screen.getByText(/exp-2/i)).toBeInTheDocument();
    });

    // Filter to eisim-puhti
    fireEvent.change(screen.getByLabelText(/Filter by backend target/i), { target: { value: 'eisim-puhti' } });

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
      expect(screen.queryByText(/exp-2/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/exp-3/i)).not.toBeInTheDocument();
    });

    // Reset filters
    fireEvent.change(screen.getByLabelText(/Filter by backend target/i), { target: { value: 'all' } });
    await waitFor(() => {
      expect(screen.getByText(/exp-2/i)).toBeInTheDocument();
    });
  });

  it('filters by status dropdown correctly', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
    });

    // Filter to running
    fireEvent.change(screen.getByLabelText(/Filter by status/i), { target: { value: 'running' } });

    await waitFor(() => {
      expect(screen.getByText(/exp-2/i)).toBeInTheDocument();
      expect(screen.queryByText(/exp-1/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/exp-3/i)).not.toBeInTheDocument();
    });
  });

  it('filters by pricing model dropdown correctly', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
    });

    // Filter to Lyapunov
    fireEvent.change(screen.getByLabelText(/Filter by pricing model/i), { target: { value: 'Lyapunov' } });

    await waitFor(() => {
      expect(screen.getByText(/exp-3/i)).toBeInTheDocument();
      expect(screen.queryByText(/exp-1/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/exp-2/i)).not.toBeInTheDocument();
    });
  });

  it('filters by topology dropdown correctly', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
    });

    // Filter to Decentralized (D)
    fireEvent.change(screen.getByLabelText(/Filter by topology/i), { target: { value: 'D' } });

    await waitFor(() => {
      expect(screen.getByText(/exp-3/i)).toBeInTheDocument();
      expect(screen.queryByText(/exp-1/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/exp-2/i)).not.toBeInTheDocument();
    });
  });

  it('filters by text search correctly', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
    });

    // Search for "Stackelberg"
    fireEvent.change(screen.getByLabelText(/Search experiment history/i), { target: { value: 'Stackelberg' } });

    await waitFor(() => {
      expect(screen.getByText(/exp-2/i)).toBeInTheDocument();
      expect(screen.queryByText(/exp-1/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/exp-3/i)).not.toBeInTheDocument();
    });
  });

  it('finds experiments by stable name and campaign', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => expect(screen.getByText('Baseline DDPG')).toBeInTheDocument());
    const search = screen.getByLabelText(/Search experiment history/i);

    fireEvent.change(search, { target: { value: 'Figure 5' } });
    expect(screen.getByText('Burst sensitivity')).toBeInTheDocument();
    expect(screen.queryByText('Baseline DDPG')).not.toBeInTheDocument();

    fireEvent.change(search, { target: { value: 'Baseline DDPG' } });
    expect(screen.getByText('Baseline DDPG')).toBeInTheDocument();
    expect(screen.queryByText('Burst sensitivity')).not.toBeInTheDocument();
  });

  it('shows no matches message and allows reset when filters exclude all records', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
    });

    // Search for non-existent text
    fireEvent.change(screen.getByLabelText(/Search experiment history/i), { target: { value: 'no-such-experiment' } });

    await waitFor(() => {
      expect(screen.getByTestId('no-matches')).toBeInTheDocument();
      expect(screen.getByText(/No simulations match the current filters/i)).toBeInTheDocument();
    });

    // Reset filters using the reset button
    fireEvent.click(screen.getByTestId('reset-filters'));

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
      expect(screen.getByText(/exp-2/i)).toBeInTheDocument();
    });
  });

  it('allows clearing filters using the clear button in the filter bar', async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <ExperimentHistory />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
    });

    // Select status running
    fireEvent.change(screen.getByLabelText(/Filter by status/i), { target: { value: 'running' } });

    await waitFor(() => {
      expect(screen.queryByText(/exp-1/i)).not.toBeInTheDocument();
      expect(screen.getByLabelText(/Clear filters/i)).toBeInTheDocument();
    });

    // Click the clear button
    fireEvent.click(screen.getByLabelText(/Clear filters/i));

    await waitFor(() => {
      expect(screen.getByText(/exp-1/i)).toBeInTheDocument();
      expect(screen.getByText(/exp-2/i)).toBeInTheDocument();
    });
  });

  it('opens an experiment row with the keyboard', async () => {
    await act(async () => {
      render(
        <MemoryRouter initialEntries={['/']}>
          <Routes>
            <Route path="/" element={<ExperimentHistory />} />
            <Route path="/simulations/:id" element={<div>Opened experiment</div>} />
          </Routes>
        </MemoryRouter>
      );
    });

    const row = await screen.findByRole('row', { name: 'Open Baseline DDPG' });
    fireEvent.keyDown(row, { key: 'Enter' });

    expect(await screen.findByText('Opened experiment')).toBeInTheDocument();
  });
});
