export type ScenarioStepId = 'infrastructure' | 'workload' | 'placement' | 'economics' | 'review';

export interface ScenarioStep {
    id: ScenarioStepId;
    label: string;
    /** Label used on the "Next" button that leads to this step. */
    nextLabel: string;
}

export const SCENARIO_STEPS: ScenarioStep[] = [
    { id: 'infrastructure', label: 'Infrastructure', nextLabel: 'Infrastructure' },
    { id: 'workload', label: 'Workload', nextLabel: 'Workload' },
    { id: 'placement', label: 'Placement & SLOs', nextLabel: 'Placement & SLOs' },
    { id: 'economics', label: 'Economics & carbon', nextLabel: 'Economics & carbon' },
    { id: 'review', label: 'Review & run', nextLabel: 'Review & run' },
];

export const DEFAULT_SCENARIO_STEP: ScenarioStepId = 'infrastructure';

export function isScenarioStep(value: string | undefined): value is ScenarioStepId {
    return SCENARIO_STEPS.some(step => step.id === value);
}

export function scenarioStepPath(id: ScenarioStepId): string {
    return `/scenario/${id}`;
}
