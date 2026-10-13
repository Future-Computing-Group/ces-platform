import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import type { SharedConfig } from '../../App';
import PricingConfigPage from '../PricingConfigPage';


const baseConfig = {
    providerMode: true,
    serverCount: 20,
    customServerCount: 20,
    linkStrategy: 'mesh',
    pricingModel: 'DDPG',
    executionMode: 'eval',
    providers: [
        {
            id: 'provider-a', name: 'Provider A', serverCount: 10,
            controlTopology: 'CENTRALIZED',
            pricing: {
                model: 'FIXED', fixed: { price: 0.45 },
                greedy: { lowThreshold: 0.3, highThreshold: 0.7, minimumPrice: 0.3, maximumPrice: 1 },
            },
        },
        {
            id: 'provider-b', name: 'Provider B', serverCount: 10,
            controlTopology: 'DECENTRALIZED',
            pricing: {
                model: 'LOAD_PROPORTIONAL', fixed: { price: 0.45 },
                greedy: { lowThreshold: 0.3, highThreshold: 0.7, minimumPrice: 0.3, maximumPrice: 1 },
            },
        },
    ],
    ddpgConfig: {
        randomDecisionSteps: 0, replayBufferSize: 2000, batchSize: 128,
        discountFactor: 0.99, learningRateActor: 0.001, learningRateCritic: 0.001,
        tau: 0.005, modelUpdates: 1, noiseSD: 0.5, noiseDecay: 0.000001,
    },
    greedyConfig: { lowThreshold: 0.3, highThreshold: 0.7 },
    lyapunovConfig: { v: 10 },
    fixedPrice: 0.5,
} as unknown as SharedConfig;

function StatefulPricingPage({ initial = baseConfig }: { initial?: SharedConfig }) {
    const [config, setConfig] = useState(initial);
    return <PricingConfigPage sharedConfig={config} setSharedConfig={setConfig} />;
}

describe('PricingConfigPage', () => {
    it('shows every single-provider pricing option while provider mode is active', () => {
        render(<StatefulPricingPage />);

        expect(screen.getByRole('button', { name: /^DDPG/ })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /^Stackelberg/ })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /^Load-Proportional/ })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /^Lyapunov/ })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /^Fixed/ })).toBeInTheDocument();
        expect(screen.getByText(/Selecting one switches from the two-provider market/)).toBeInTheDocument();
    });

    it('switches study mode when a global pricing model is selected', async () => {
        render(<StatefulPricingPage />);

        await userEvent.click(screen.getByRole('button', { name: /^Lyapunov/ }));

        expect(screen.getByText('Lyapunov Control Parameter')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Single-provider models/ })).toHaveAttribute('aria-pressed', 'true');
    });
});
