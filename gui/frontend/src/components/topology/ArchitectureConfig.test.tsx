import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import type { SharedConfig } from '../../App';
import ArchitectureConfig from './ArchitectureConfig';

const baseConfig = {
    controlArchitecture: 'Centralized',
    orchestration: 'EDGE_AND_CLOUD',
    cloudConfig: {
        count: 1, cores: 64, mips: 50_000, ram: 262_144, storage: 10_000_000,
        idleConsumption: 400, maxConsumption: 900, priceAction: 0.5,
    },
    placement: {
        coordinateSystem: 'cartesian_meters', devices: { mode: 'uniform', zones: [] },
        edgeSites: [], cloudRegions: [],
    },
    economicsConfig: {
        currencyCode: 'USD', electricityPricePerKWh: 0.13, powerUsageEffectiveness: 1.5,
        maxTariffPerGi: 0.000005, referencePriceAction: 0.5, ingressCostPerGb: 0,
        egressCostPerGb: 0.09, slaPenaltyFraction: 0.1,
        edgeInfrastructureCostPerServerHour: 0.16, cloudInfrastructureCostPerServerHour: 0.5,
        pricingIntervalSeconds: 5,
    },
    decisionConfig: { policy: 'WEIGHTED' },
    sloConfig: {
        enforceDeadline: true, completionSafetyMargin: 1, maxPaymentPerTask: null,
        maxCarbonPerTaskGco2: null, minSuccessRate: 0.95,
        maxOperationalCarbonRateGco2PerHour: null,
    },
    carbonConfig: {
        enabled: true, deviceIntensityGco2PerKWh: 250, edgeIntensityGco2PerKWh: 200,
        defaultCloudIntensityGco2PerKWh: 300, sourceLabel: 'fixed test fixture',
    },
} as unknown as SharedConfig;

function Harness() {
    const [config, setConfig] = useState(baseConfig);
    return (
        <>
            <ArchitectureConfig sharedConfig={config} setSharedConfig={setConfig} />
            <output data-testid="policy">{config.decisionConfig.policy}</output>
            <output data-testid="success-target">{config.sloConfig.minSuccessRate}</output>
        </>
    );
}

describe('ArchitectureConfig decision and SLO controls', () => {
    it('selects a declared decision objective and stores normalized SLO values', async () => {
        const user = userEvent.setup();
        render(<Harness />);

        await user.click(screen.getByRole('button', { name: /Carbon first/ }));
        await user.clear(screen.getByLabelText('Success target (%)'));
        await user.type(screen.getByLabelText('Success target (%)'), '99');

        expect(screen.getByTestId('policy')).toHaveTextContent('CARBON_FIRST');
        expect(screen.getByTestId('success-target')).toHaveTextContent('0.99');
        expect(screen.getByText(/filters infeasible candidates first/)).toBeInTheDocument();
    });

    it('supports an empty optional per-task carbon cap', async () => {
        const user = userEvent.setup();
        render(<Harness />);

        const carbonCap = screen.getByLabelText('Carbon cap / task (g)');
        await user.type(carbonCap, '0.2');
        expect(carbonCap).toHaveValue(0.2);
        await user.clear(carbonCap);
        expect(carbonCap).toHaveValue(null);
    });
});
