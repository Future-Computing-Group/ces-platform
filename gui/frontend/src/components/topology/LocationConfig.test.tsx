import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import type { SharedConfig } from '../../App';
import LocationConfig from './LocationConfig';


const baseConfig = {
    serverCount: 4,
    customServerCount: 4,
    orchestration: 'EDGE_AND_CLOUD',
    mapWidth: 1200,
    mapLength: 900,
    cloudConfig: { count: 2 },
    carbonConfig: { defaultCloudIntensityGco2PerKWh: 300 },
    networkConfig: {
        man: { bandwidth: 1000, latency: 0.005 },
        wan: { bandwidth: 100, latency: 0.04 },
    },
    placement: {
        coordinateSystem: 'cartesian_meters',
        devices: {
            mode: 'uniform',
            zones: [{ id: 'zone-1', name: 'Campus', x: 300, y: 300, radius: 100, weight: 1 }],
        },
        edgeSites: [],
        cloudRegions: [],
    },
} as unknown as SharedConfig;

function Harness() {
    const [config, setConfig] = useState(baseConfig);
    return <LocationConfig sharedConfig={config} setSharedConfig={setConfig} />;
}

describe('LocationConfig', () => {
    it('explains the physical coordinate and remote-region model', () => {
        render(<Harness />);

        expect(screen.getByText(/Local positions use Cartesian metres/)).toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Device locations' })).toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Edge sites' })).toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Cloud regions' })).toBeInTheDocument();
    });

    it('reveals weighted device zones without losing the saved zone', async () => {
        const user = userEvent.setup();
        render(<Harness />);

        await user.click(screen.getByRole('button', { name: 'Weighted zones' }));

        expect(screen.getByDisplayValue('Campus')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Add device zone' })).toBeInTheDocument();
    });

    it('creates a count-consistent named Edge site', async () => {
        const user = userEvent.setup();
        render(<Harness />);

        await user.click(screen.getByRole('button', { name: 'Named sites' }));

        expect(screen.getByText('Assigned servers: 4 / 4')).toBeInTheDocument();
        expect(screen.getByDisplayValue('Local Edge 1')).toBeInTheDocument();
    });

    it('creates a Cloud region using the configured WAN defaults', async () => {
        const user = userEvent.setup();
        render(<Harness />);

        await user.click(screen.getByRole('button', { name: 'Configure Cloud regions' }));

        expect(screen.getByDisplayValue('Cloud region 1')).toBeInTheDocument();
        expect(screen.getByDisplayValue('0.04')).toBeInTheDocument();
        expect(screen.getByDisplayValue('300')).toBeInTheDocument();
        expect(screen.getByText('2 / 2 instances assigned')).toBeInTheDocument();
    });
});
