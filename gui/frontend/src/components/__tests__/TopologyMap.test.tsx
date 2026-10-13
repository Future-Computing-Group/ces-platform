import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import type { SharedConfig } from '../../App';
import TopologyMap from '../TopologyMap';

const baseConfig = {
    serverCount: 4,
    customServerCount: 4,
    orchestration: 'EDGE_ONLY',
    deviceCount: 500,
    mapWidth: 1000,
    mapLength: 800,
    cloudConfig: { count: 1 },
    networkConfig: {
        man: { bandwidth: 1000, latency: 0.005 },
        wan: { bandwidth: 100, latency: 0.04 },
    },
    placement: {
        coordinateSystem: 'cartesian_meters',
        devices: { mode: 'uniform', zones: [] },
        edgeSites: [],
        cloudRegions: [],
    },
} as unknown as SharedConfig;

const preview = {
    nodes: [
        { id: 'ap-1', type: 'ap' as const, x: 100, y: 100, cluster: -1, isHead: false },
        { id: 'server-1', type: 'server' as const, x: 500, y: 400, cluster: 0, isHead: true },
    ],
    links: [{ source: 'ap-1', target: 'server-1' }],
};

function Harness() {
    const [config, setConfig] = useState(baseConfig);
    return <TopologyMap data={preview} sharedConfig={config} setSharedConfig={setConfig} />;
}

describe('TopologyMap continuum editor', () => {
    it('offers distinct add controls for every continuum tier', () => {
        render(<Harness />);
        expect(screen.getByRole('button', { name: 'Add Device population' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Add Local Edge' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Add Regional Edge' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Add Cloud region' })).toBeInTheDocument();
    });

    it('adds selectable device, Edge, and Cloud components directly from the canvas toolbar', async () => {
        const user = userEvent.setup();
        const { container } = render(<Harness />);

        await user.click(screen.getByRole('button', { name: 'Add Device population' }));
        await user.click(screen.getByRole('button', { name: 'Add Local Edge' }));
        await user.click(screen.getByRole('button', { name: 'Add Regional Edge' }));
        await user.click(screen.getByRole('button', { name: 'Add Cloud region' }));

        expect(container.querySelector('[data-testid^="device-zone-"]')).toBeInTheDocument();
        expect(container.querySelectorAll('[data-testid^="edge-site-"]')).toHaveLength(2);
        expect(container.querySelector('[data-testid^="cloud-region-"]')).toBeInTheDocument();
        expect(container.querySelector('[data-link-kind="device-access"]')).toBeInTheDocument();
        expect(container.querySelector('[data-link-kind="wan"]')).toBeInTheDocument();
    });

    it('removes a selected component without leaving a decorative-only node', async () => {
        const user = userEvent.setup();
        const { container } = render(<Harness />);
        await user.click(screen.getByRole('button', { name: 'Add Local Edge' }));
        await user.click(container.querySelector('[data-testid^="edge-site-"]') as Element);
        await user.click(screen.getByRole('button', { name: 'Remove selected component' }));
        expect(container.querySelector('[data-testid^="edge-site-"]')).not.toBeInTheDocument();
    });
});
