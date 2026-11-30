import type { DecisionPolicy, SharedConfig } from '../../App';

export interface SummaryItem {
    label: string;
    value: string;
}

export const DECISION_POLICY_LABELS: Record<DecisionPolicy, string> = {
    WEIGHTED: 'Balanced',
    LATENCY_FIRST: 'Latency first',
    CARBON_FIRST: 'Carbon first',
    ENERGY_FIRST: 'Energy first',
    PAYMENT_FIRST: 'Payment first',
};

export const LOAD_PATTERN_LABELS: Record<string, string> = {
    steady: 'steady',
    ramp_up: 'ramp up',
    ramp_down: 'ramp down',
    burst: 'bursts',
    sustained_overload: 'overload',
    sawtooth: 'sawtooth',
    peak_hours: 'peak hours',
    random: 'stochastic',
};

export const ORCHESTRATION_LABELS: Record<string, string> = {
    EDGE_ONLY: 'Edge only',
    EDGE_AND_CLOUD: 'Edge and Cloud',
};

export function serverTotal(config: SharedConfig): number {
    return config.serverCount === 'Custom' ? config.customServerCount : config.serverCount;
}

/** Short, human-readable description of the current scenario for the run rail. */
export function summarizeScenario(config: SharedConfig): SummaryItem[] {
    const classCount = config.heteroConfigs ? Object.keys(config.heteroConfigs).length : 1;
    const servers = `${serverTotal(config)} · ${classCount === 1 ? '1 class' : `${classCount} classes`}`;
    const load = config.workloadCalibration.mode === 'TARGET_EDGE_UTILIZATION'
        ? `${Math.round(config.workloadCalibration.targetEdgeUtilization * 100)}%`
        : 'Explicit rates';
    const pattern = LOAD_PATTERN_LABELS[config.loadPattern] ?? config.loadPattern;

    return [
        { label: 'Control', value: config.providerMode ? 'Two providers' : config.controlArchitecture },
        { label: 'Orchestration', value: ORCHESTRATION_LABELS[config.orchestration] ?? config.orchestration },
        { label: 'Edge servers', value: servers },
        { label: 'Devices', value: String(config.deviceCount) },
        { label: 'Offered load', value: `${load} · ${pattern}` },
        { label: 'Objective', value: DECISION_POLICY_LABELS[config.decisionConfig.policy] ?? config.decisionConfig.policy },
        { label: 'Pricing', value: config.providerMode ? 'Per provider' : config.pricingModel },
        { label: 'Carbon', value: config.carbonConfig.enabled ? 'Accounted' : 'Off' },
    ];
}
