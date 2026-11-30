import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { render, screen, act, fireEvent, within } from '@testing-library/react';
import axios from 'axios';

vi.mock('axios', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
    isAxiosError: vi.fn(() => false),
  },
}));

const mockedAxios = axios as unknown as {
  get: ReturnType<typeof vi.fn>;
  post: ReturnType<typeof vi.fn>;
  isAxiosError: ReturnType<typeof vi.fn>;
};

vi.mock('recharts', () => {
  const MockedChart = ({ children }: any) => <div data-testid="mocked-chart">{children}</div>;
  return {
    LineChart: MockedChart,
    Line: () => null,
    XAxis: () => null,
    YAxis: () => null,
    CartesianGrid: () => null,
    Tooltip: () => null,
    ResponsiveContainer: ({ children }: any) => <div>{children}</div>,
    Legend: () => null,
    AreaChart: MockedChart,
    Area: () => null,
    BarChart: MockedChart,
    Bar: () => null,
  };
});

import App from '../../App';

const resolvedConfig = {
  version: '2.0',
  simulation: { duration: 60, iterations: 1, seed: 42 },
  infrastructure: {
    nodes: [{ id: 0, type: 'SERVER', x: 100, y: 100 }],
    links: [],
  },
};

async function openRunReview(): Promise<HTMLElement> {
  await act(async () => {
    screen.getByText('Run Locally').click();
  });
  return screen.findByRole('dialog', { name: 'Review local experiment' });
}

async function confirmRunReview(): Promise<void> {
  await act(async () => {
    screen.getByRole('button', { name: 'Start local run' }).click();
  });
}

describe('App', () => {
  const originalWebSocket = global.WebSocket;

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    window.localStorage.clear();
    window.history.pushState({}, '', '/');

    // Mock matchMedia so Layout renders desktop mode (sidebar + control panel inline)
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: query === '(min-width: 1180px)',
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    });

    class FakeWebSocket {
      url: string;
      readyState = 1;
      onmessage: any = null;
      onerror: any = null;
      onclose: any = null;
      onopen: any = null;
      constructor(url: string) { this.url = url; }
      close() { this.readyState = 3; }
      send() { }
    }
    // @ts-expect-error override for tests
    global.WebSocket = FakeWebSocket;
    mockedAxios.get.mockImplementation((url: string) => {
      if (typeof url === 'string' && url.includes('/logs')) {
        return Promise.resolve({ data: { status: 'success', logs: [] } });
      }
      return Promise.resolve({ data: { status: 'success', data: [] } });
    });
    mockedAxios.post.mockImplementation((url: string) => {
      if (url.includes('/api/config/generate')) {
        return Promise.resolve({
          data: {
            status: 'success',
            config: resolvedConfig,
            evidence: {
              schema_version: '2.0',
              config_sha256: 'a'.repeat(64),
              canonicalization: 'json-sort-keys-v1',
              node_count: 20,
              link_count: 19,
              server_count: 20,
            },
          },
        });
      }
      return Promise.resolve({ data: { exp_id: 'new-exp', exp_ids: ['new-exp'] } });
    });
  });

  afterEach(() => {
    global.WebSocket = originalWebSocket;
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('renders sidebar and control panel', async () => {
    await act(async () => render(<App />));

    expect(screen.getByText('CES')).toBeInTheDocument();
    expect(screen.getByText('Active run')).toBeInTheDocument();
    expect(screen.getByText('Run Locally')).toBeInTheDocument();
  });

  it('exposes landmarks, a skip link, and portable scenario actions', async () => {
    await act(async () => render(<App />));

    expect(screen.getByRole('banner')).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: 'Primary' })).toBeInTheDocument();
    expect(screen.getByRole('main')).toHaveAttribute('id', 'main-content');
    expect(screen.getByRole('complementary', { name: 'Run controls' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Skip to main content' })).toHaveAttribute('href', '#main-content');
    expect(screen.getByRole('button', { name: 'Export portable scenario configuration' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Import portable scenario configuration' })).toBeInTheDocument();
  });

  it('closes mobile drawers with Escape and reports expanded state', async () => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    });
    await act(async () => render(<App />));

    const menu = screen.getByRole('button', { name: 'Toggle navigation' });
    const backdrop = document.querySelector('.mobile-backdrop');
    expect(backdrop).toHaveAttribute('aria-hidden', 'true');
    expect(backdrop).toHaveAttribute('tabindex', '-1');
    expect(menu).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(menu);
    expect(backdrop).toHaveAttribute('aria-hidden', 'false');
    expect(backdrop).toHaveAttribute('tabindex', '0');
    expect(menu).toHaveAttribute('aria-expanded', 'true');
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(backdrop).toHaveAttribute('aria-hidden', 'true');
    expect(backdrop).toHaveAttribute('tabindex', '-1');
    expect(menu).toHaveAttribute('aria-expanded', 'false');
  });

  it('has reorganized sidebar sections', async () => {
    await act(async () => render(<App />));

    expect(screen.getByText('CONFIGURE')).toBeInTheDocument();
    expect(screen.getByText('RUN')).toBeInTheDocument();
    expect(screen.getByText('ANALYZE')).toBeInTheDocument();
    const primary = screen.getByRole('navigation', { name: 'Primary' });
    for (const label of ['Scenario', 'Compute targets', 'Scientific workflows', 'Active runs', 'Run history', 'Evaluation', 'Compare runs']) {
      expect(within(primary).getByRole('link', { name: label })).toBeInTheDocument();
    }
    // Devices, workloads and pricing are steps of the scenario, not separate pages.
    expect(within(primary).queryByRole('link', { name: 'Devices' })).not.toBeInTheDocument();
  });

  it('shows the single-provider pricing selector by default', async () => {
    window.history.pushState({}, '', '/scenario/economics');
    await act(async () => render(<App />));

    expect(await screen.findByText('Pricing model')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^DDPG/ })).toBeInTheDocument();
    expect(screen.queryByText('Provider pricing')).not.toBeInTheDocument();
  });

  it('verifies and exposes resolved configuration evidence', async () => {
    await act(async () => render(<App />));

    await act(async () => {
      screen.getByRole('button', { name: 'Verify' }).click();
    });

    expect(await screen.findByText('Resolved configuration valid')).toBeInTheDocument();
    expect(screen.getByText('aaaaaaaaaaaaaaaa…')).toBeInTheDocument();
    expect(screen.getByText('20 nodes · 19 links')).toBeInTheDocument();
  });

  it('fails closed when verification evidence has no resolved configuration', async () => {
    mockedAxios.post.mockImplementation((url: string) => {
      if (url.includes('/api/config/generate')) {
        return Promise.resolve({
          data: {
            status: 'success',
            evidence: { config_sha256: 'a'.repeat(64) },
          },
        });
      }
      return Promise.resolve({ data: { exp_id: 'new-exp', exp_ids: ['new-exp'] } });
    });
    await act(async () => render(<App />));

    await act(async () => {
      screen.getByText('Run Locally').click();
    });

    expect(await screen.findByText(/Configuration verification failed:/)).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockedAxios.post.mock.calls.find(
      (call: any[]) => String(call[0]).includes('/api/queue'),
    )).toBeUndefined();
  });

  it('does not open a stale review when the scenario changes during verification', async () => {
    let completeVerification: ((value: unknown) => void) | undefined;
    mockedAxios.post.mockImplementation((url: string) => {
      if (url.includes('/api/config/generate')) {
        return new Promise(resolve => { completeVerification = resolve; });
      }
      return Promise.resolve({ data: { exp_id: 'new-exp', exp_ids: ['new-exp'] } });
    });
    await act(async () => render(<App />));

    fireEvent.click(screen.getByText('Run Locally'));
    fireEvent.change(screen.getByDisplayValue('42'), { target: { value: '43' } });
    await act(async () => {
      completeVerification?.({
        data: {
          status: 'success',
          config: resolvedConfig,
          evidence: {
            schema_version: '2.0',
            config_sha256: 'a'.repeat(64),
            canonicalization: 'json-sort-keys-v1',
            node_count: 20,
            link_count: 19,
            server_count: 20,
          },
        },
      });
    });

    expect((await screen.findAllByText(/scenario changed while verification was running/i)).length)
      .toBeGreaterThan(0);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('retries verification when an automatic resource estimate settles', async () => {
    let completeFirstVerification: ((value: unknown) => void) | undefined;
    let completeResourceEstimate: ((value: unknown) => void) | undefined;
    let verificationCalls = 0;
    mockedAxios.post.mockImplementation((url: string) => {
      if (url.includes('/api/resources/estimate')) {
        return new Promise(resolve => { completeResourceEstimate = resolve; });
      }
      if (url.includes('/api/config/generate')) {
        verificationCalls += 1;
        if (verificationCalls === 1) {
          return new Promise(resolve => { completeFirstVerification = resolve; });
        }
        return Promise.resolve({
          data: {
            status: 'success',
            config: resolvedConfig,
            evidence: {
              schema_version: '2.0',
              config_sha256: 'b'.repeat(64),
              canonicalization: 'json-sort-keys-v1',
              node_count: 20,
              link_count: 19,
              server_count: 20,
            },
          },
        });
      }
      return Promise.resolve({ data: { exp_id: 'new-exp', exp_ids: ['new-exp'] } });
    });
    await act(async () => render(<App />));

    fireEvent.click(screen.getByRole('button', { name: 'Verify' }));
    await act(async () => {
      completeResourceEstimate?.({
        data: {
          status: 'success',
          data: {
            estimated: {
              cpu_cores: 1,
              memory_mb: 8192,
              storage_mb: 1024,
              tier: 'medium',
            },
          },
        },
      });
    });
    await act(async () => {
      completeFirstVerification?.({
        data: {
          status: 'success',
          config: resolvedConfig,
          evidence: {
            schema_version: '2.0',
            config_sha256: 'a'.repeat(64),
            canonicalization: 'json-sort-keys-v1',
            node_count: 20,
            link_count: 19,
            server_count: 20,
          },
        },
      });
    });

    expect(await screen.findByText('Resolved configuration valid')).toBeInTheDocument();
    expect(verificationCalls).toBe(2);
    expect(document.querySelector('.evidence-hash')).toHaveTextContent('b'.repeat(16));
  });

  it('keeps advanced runtime controls out of the right sidebar', async () => {
    await act(async () => render(<App />));

    expect(screen.queryByText('Parallel Simulation')).not.toBeInTheDocument();
    expect(screen.queryByText('Wait For All Tasks')).not.toBeInTheDocument();
    expect(screen.queryByText('Sim Batch Size')).not.toBeInTheDocument();
    expect(screen.queryByText('Update Interval (s)')).not.toBeInTheDocument();
    expect(screen.queryByText('PRETRAINED MODEL')).not.toBeInTheDocument();
    expect(screen.queryByText('Model Directory (on host)')).not.toBeInTheDocument();
  });

  it('shows the Oulu research identity in the app shell', async () => {
    await act(async () => render(<App />));

    expect(screen.getByText('Future Computing Group')).toBeInTheDocument();
    expect(screen.getByText('University of Oulu')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'CES home' })).toHaveAttribute('href', '/scenario');
  });

  it('shows both independent provider pricing rules after provider mode is enabled', async () => {
    window.history.pushState({}, '', '/scenario/economics');
    await act(async () => render(<App />));
    fireEvent.click(await screen.findByLabelText('Enable two-provider broker'));
    expect(screen.getAllByText('Provider A').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Provider B').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Fixed').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Load-proportional').length).toBeGreaterThan(0);
  });

  it('polls active-status when running', async () => {
    await act(async () => render(<App />));

    await openRunReview();
    await confirmRunReview();

    await act(async () => {
      vi.advanceTimersByTime(6000);
    });

    const activeStatusCalls = mockedAxios.get.mock.calls.filter(
      (call: any[]) => String(call[0]).includes('/active-status')
    );
    expect(activeStatusCalls.length).toBeGreaterThan(0);
  });

  it('updates start button label when switching between local and remote targets', async () => {
    await act(async () => render(<App />));

    // Initially local
    expect(screen.getByText('Run Locally')).toBeInTheDocument();

    // Directly use the Backend dropdown in ControlPanel
    const backendSelect = screen.getByLabelText('Target');

    await act(async () => {
      fireEvent.change(backendSelect, { target: { value: 'remote-default' } });
    });

    // ControlPanel should update
    expect(screen.getByText('Run on remote Docker')).toBeInTheDocument();
    expect(screen.getByText('Configure and check this target before submission')).toBeInTheDocument();

    // Switch back to Local Machine
    await act(async () => {
      fireEvent.change(backendSelect, { target: { value: 'local-default' } });
    });

    expect(screen.getByText('Run Locally')).toBeInTheDocument();
  });

  it('shows the captured cause and fix when a submitted run fails on another page', async () => {
    mockedAxios.get.mockImplementation((url: string) => {
      if (url.includes('/failure-diagnostics')) return Promise.resolve({ data: { status: 'ready', data: {
        failure: { cause: 'The shared quota rejected this run.', suggested_fix: 'Wait for capacity.' },
      } } });
      return Promise.resolve({ data: { status: 'success', data: [] } });
    });
    await act(async () => render(<App />));
    await openRunReview();
    await confirmRunReview();
    await act(async () => { vi.advanceTimersByTime(4000); });
    expect(await screen.findByRole('alert')).toHaveTextContent('The shared quota rejected this run. Suggested fix: Wait for capacity.');
    expect(screen.getByRole('link', { name: 'View failure evidence' })).toHaveAttribute('href', '/simulations/new-exp');
  });

  it('submits the small fixed-price deployment-host default', async () => {
    await act(async () => render(<App />));
    expect(screen.getByLabelText('Target')).toHaveValue('local-default');
    await openRunReview();
    await confirmRunReview();
    const call = mockedAxios.post.mock.calls.find(([url]) => url.includes('/api/queue'));
    expect(call?.[1]).toMatchObject({ duration: 5, iterations: 1, device_count: 50, pricing_model: 'Fixed' });
  });

  it('sends correct config parameters when starting simulation', async () => {
    await act(async () => render(<App />));

    // Update duration input (default 5)
    const durationInput = screen.getByLabelText('Duration (min)');
    await act(async () => {
      fireEvent.change(durationInput, { target: { value: '120' } });
    });

    // Update device count input (default 50)
    const deviceCountInput = screen.getByDisplayValue('50');
    await act(async () => {
      fireEvent.change(deviceCountInput, { target: { value: '500' } });
    });

    await openRunReview();

    // Verification must not queue anything before explicit confirmation.
    expect(mockedAxios.post.mock.calls.find(
      (call: any[]) => String(call[0]).includes('/api/queue'),
    )).toBeUndefined();
    expect(screen.getByText('Identity and reproducibility')).toBeInTheDocument();
    expect(screen.getByText('Continuum and workload')).toBeInTheDocument();
    expect(screen.getAllByText('a'.repeat(64)).length).toBeGreaterThan(0);

    await confirmRunReview();

    // Verify axios.post was called with the correct parameters
    expect(mockedAxios.post).toHaveBeenCalled();
    const postCalls = mockedAxios.post.mock.calls;
    const evidenceCall = postCalls.find((call: any[]) => String(call[0]).includes('/api/config/generate'));
    const queueCall = postCalls.find((call: any[]) => String(call[0]).includes('/api/queue'));

    expect(evidenceCall).toBeDefined();
    expect(queueCall).toBeDefined();
    if (queueCall) {
      const payload = queueCall[1];
      expect(payload.duration).toBe(120);
      expect(payload.iterations).toBe(1); // default iterations
      expect(payload.device_count).toBe(500);
      expect(payload.expected_config_sha256).toBe('a'.repeat(64));
    }
  });

  it('returns to editing without queueing when review is cancelled', async () => {
    await act(async () => render(<App />));

    await openRunReview();
    fireEvent.click(screen.getByRole('button', { name: 'Edit configuration' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockedAxios.post.mock.calls.find(
      (call: any[]) => String(call[0]).includes('/api/queue'),
    )).toBeUndefined();
  });

  it('guards against duplicate confirmation clicks', async () => {
    await act(async () => render(<App />));
    await openRunReview();

    await act(async () => {
      const confirm = screen.getByRole('button', { name: 'Start local run' });
      confirm.click();
      confirm.click();
    });

    const queueCalls = mockedAxios.post.mock.calls.filter(
      (call: any[]) => String(call[0]).includes('/api/queue'),
    );
    expect(queueCalls).toHaveLength(1);
  });

  it('sends seed from config when starting simulation', async () => {
    await act(async () => render(<App />));

    // Update seed input
    const seedInput = screen.getByDisplayValue('42');
    await act(async () => {
      fireEvent.change(seedInput, { target: { value: '123' } });
    });

    await openRunReview();
    await confirmRunReview();

    // Verify axios.post was called with the correct seed
    const postCalls = mockedAxios.post.mock.calls;
    const queueCall = postCalls.find((call: any[]) => String(call[0]).includes('/api/queue'));

    expect(queueCall).toBeDefined();
    if (queueCall) {
      const payload = queueCall[1];
      expect(payload.seed).toBe(123);
    }
  });

  it('sends all required config fields when starting simulation', async () => {
    await act(async () => render(<App />));

    await openRunReview();
    await confirmRunReview();

    // Verify axios.post was called with all required fields
    const postCalls = mockedAxios.post.mock.calls;
    const queueCall = postCalls.find((call: any[]) => String(call[0]).includes('/api/queue'));

    expect(queueCall).toBeDefined();
    if (queueCall) {
      const payload = queueCall[1];

      // Core simulation parameters
      expect(payload).toHaveProperty('topology');
      expect(payload).toHaveProperty('server_count');
      expect(payload).toHaveProperty('seed');
      expect(payload).toHaveProperty('iterations');
      expect(payload).toHaveProperty('duration');
      expect(payload).toHaveProperty('device_count');

      // Pricing model configs
      expect(payload).toHaveProperty('pricing_model');
      expect(payload).toHaveProperty('ddpg_config');
      expect(payload).toHaveProperty('greedy_config');
      expect(payload).toHaveProperty('lyapunov_config');

      // Server configs
      expect(payload).toHaveProperty('homo_config');

      // Network configs
      expect(payload).toHaveProperty('link_strategy');
      expect(payload).toHaveProperty('placement_strategy');
      expect(payload).toHaveProperty('map_length');
      expect(payload).toHaveProperty('map_width');
      expect(payload).toHaveProperty('coverage_radius');

      // Execution mode
      expect(payload).toHaveProperty('execution_mode');
      expect(payload).toHaveProperty('load_pattern');
    }
  });
});
