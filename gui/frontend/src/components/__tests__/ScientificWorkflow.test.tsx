import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios from 'axios';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import ScientificWorkflow from '../ScientificWorkflow';


vi.mock('axios');
const mockedAxios = vi.mocked(axios, true);

const protocol = {
    id: 'rq1_v12_compute_replay_protocol',
    filename: 'rq1_v12_compute_replay_protocol.json',
    schema: 'ces-rq1-compute-replay-protocol/v1',
    version: 'V12',
    sha256: 'a'.repeat(64),
    state: 'frozen',
    claim_boundary: 'Compute replay only.',
    dimensions: [{ label: 'Holdout traces per stratum', value: 10 }],
    runner: {
        script: 'run_rq1_v12_compute_holdout.py',
        note: 'Frozen server-arrival compute holdout.',
        inputs: [
            { key: 'output', flag: '--output', label: 'Campaign output', kind: 'output_path', required: true, help: 'Output directory.', default: '' },
            { key: 'calibration_source', flag: '--calibration-source', label: 'Frozen calibration source', kind: 'path', required: true, help: 'Frozen input.', default: '' },
        ],
    },
};

describe('ScientificWorkflow', () => {
    beforeEach(() => {
        vi.resetAllMocks();
        mockedAxios.get.mockResolvedValue({ data: { data: { protocols: [protocol] } } });
    });

    it('shows the immutable protocol identity and operational fields', async () => {
        render(<MemoryRouter><ScientificWorkflow /></MemoryRouter>);

        expect(await screen.findByRole('heading', { name: 'Scientific workflows' })).toBeInTheDocument();
        expect((await screen.findAllByText('Frozen protocol')).length).toBeGreaterThan(0);
        expect(screen.getByText('a'.repeat(64))).toBeInTheDocument();
        expect(screen.getByLabelText(/Campaign output/)).toBeInTheDocument();
        expect(screen.getByText('Compute replay only.')).toBeInTheDocument();
    });

    it('renders field-specific validation failures from the backend plan', async () => {
        mockedAxios.post.mockResolvedValue({
            data: { data: {
                schema: 'ces-scientific-workflow-plan/v1', valid: false,
                issues: [{ field: 'output', message: 'parent directory does not exist' }],
                protocol, runner: protocol.runner.script, display_argv: [],
                launch_supported: false, launch_note: 'Use the campaign controller.',
            } },
        });
        render(<MemoryRouter><ScientificWorkflow /></MemoryRouter>);

        await userEvent.click(await screen.findByRole('button', { name: 'Validate workflow plan' }));

        expect(await screen.findByText(/parent directory does not exist/)).toBeInTheDocument();
        await waitFor(() => expect(mockedAxios.post).toHaveBeenCalledWith(
            expect.stringContaining('/api/scientific-workflows/plan'),
            expect.objectContaining({
                protocol_id: protocol.id,
                expected_sha256: protocol.sha256,
            }),
        ));
    });

    it('explains that a 404 requires a safe backend restart', async () => {
        mockedAxios.get.mockRejectedValue({
            isAxiosError: true,
            response: { status: 404, data: { detail: 'Not Found' } },
            message: 'Request failed',
        });
        mockedAxios.isAxiosError.mockReturnValue(true);

        render(<MemoryRouter><ScientificWorkflow /></MemoryRouter>);

        expect(await screen.findByRole('alert')).toHaveTextContent(/started before the Scientific Workflows API/i);
        expect(screen.getByRole('alert')).toHaveTextContent(/No running experiment was interrupted/i);
    });
});
