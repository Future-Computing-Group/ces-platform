import { render, screen, waitFor } from '@testing-library/react';
import axios from 'axios';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Topbar from '../Topbar';
import { MemoryRouter } from 'react-router-dom';

vi.mock('axios');

describe('Topbar runtime status', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('reports an OpenShift engine as healthy without requiring Docker', async () => {
    vi.mocked(axios.get).mockResolvedValue({
      data: {
        backend: { name: 'CES Backend', hostname: 'rahti-pod' },
        runtime: {
          redis: 'healthy',
          workers: 1,
          mode: 'openshift',
          engine: 'OpenShift',
          engine_status: 'healthy',
          docker: 'not_applicable',
          default_image: 'registry.example/ces:latest',
          image_present: null,
        },
        remote_targets: [],
      },
    });

    render(
      <MemoryRouter>
        <Topbar
          breadcrumb={['Experiments']}
          theme="dark"
          onToggleTheme={vi.fn()}
        />
      </MemoryRouter>,
    );

    const status = await screen.findByLabelText('CES runtime status');
    await waitFor(() => expect(status).toHaveClass('status-pill-healthy'));
    expect(status).toHaveAttribute('title', expect.stringContaining('Execution engine: OpenShift (healthy)'));
    expect(status).toHaveTextContent('rahti-pod');
    expect(status).toHaveTextContent('1 worker');
  });
});
