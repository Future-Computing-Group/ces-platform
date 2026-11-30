import { describe, expect, it } from 'vitest';

import type { SharedConfig } from '../../App';
import { breadcrumbFor } from '../ui/Layout';
import { summarizeScenario } from './summary';

const base = {
    providerMode: false,
    controlArchitecture: 'Centralized',
    orchestration: 'EDGE_ONLY',
    serverCount: 20,
    customServerCount: 50,
    heteroConfigs: { A: {}, B: {}, C: {} },
    deviceCount: 50,
    workloadCalibration: { mode: 'TARGET_EDGE_UTILIZATION', targetEdgeUtilization: 0.65 },
    loadPattern: 'steady',
    decisionConfig: { policy: 'WEIGHTED' },
    pricingModel: 'Fixed',
    carbonConfig: { enabled: true },
} as unknown as SharedConfig;

const asMap = (config: SharedConfig) =>
    Object.fromEntries(summarizeScenario(config).map(item => [item.label, item.value]));

describe('summarizeScenario', () => {
    it('describes the default scenario in plain words', () => {
        expect(asMap(base)).toEqual({
            Control: 'Centralized',
            Orchestration: 'Edge only',
            'Edge servers': '20 · 3 classes',
            Devices: '50',
            'Offered load': '65% · steady',
            Objective: 'Balanced',
            Pricing: 'Fixed',
            Carbon: 'Accounted',
        });
    });

    it('covers custom counts, one class, explicit rates and the provider market', () => {
        const summary = asMap({
            ...base,
            providerMode: true,
            serverCount: 'Custom',
            customServerCount: 64,
            heteroConfigs: undefined,
            orchestration: 'EDGE_AND_CLOUD',
            workloadCalibration: { mode: 'EXPLICIT_RATE', targetEdgeUtilization: 0.65 },
            loadPattern: 'burst',
            decisionConfig: { policy: 'CARBON_FIRST' },
            carbonConfig: { ...base.carbonConfig, enabled: false },
        } as SharedConfig);
        expect(summary.Control).toBe('Two providers');
        expect(summary.Orchestration).toBe('Edge and Cloud');
        expect(summary['Edge servers']).toBe('64 · 1 class');
        expect(summary['Offered load']).toBe('Explicit rates · bursts');
        expect(summary.Objective).toBe('Carbon first');
        expect(summary.Pricing).toBe('Per provider');
        expect(summary.Carbon).toBe('Off');
    });
});

describe('breadcrumbFor', () => {
    it('names scenario steps and run pages', () => {
        expect(breadcrumbFor('/scenario/placement')).toEqual(['Scenario', 'Placement & SLOs']);
        expect(breadcrumbFor('/scenario')).toEqual(['Scenario']);
        expect(breadcrumbFor('/results/history/')).toEqual(['Run history']);
        expect(breadcrumbFor('/simulations/exp-42')).toEqual(['Runs', 'exp-42']);
    });
});
