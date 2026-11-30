import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { SharedConfig } from '../../App';
import type { EvidenceState } from '../../scenario/submission';

// The steps themselves are covered by their own tests; stub them here so this
// suite exercises navigation only.
vi.mock('../TopologyConfig', () => ({ default: () => <div data-testid="step-infrastructure" /> }));
vi.mock('./ScenarioSteps', () => ({
    WorkloadStep: () => <div data-testid="step-workload" />,
    PlacementStep: () => <div data-testid="step-placement" />,
    EconomicsStep: () => <div data-testid="step-economics" />,
    ReviewStep: () => <div data-testid="step-review" />,
}));

import ScenarioWorkspace from './ScenarioWorkspace';

function LocationProbe() {
    const location = useLocation();
    return <output data-testid="path">{location.pathname}</output>;
}

function renderAt(path: string, evidenceState: EvidenceState = { status: 'unverified' }) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route
                    path="/scenario/:step?"
                    element={(
                        <ScenarioWorkspace
                            sharedConfig={{} as SharedConfig}
                            setSharedConfig={vi.fn()}
                            evidenceState={evidenceState}
                            onVerify={vi.fn().mockResolvedValue(undefined)}
                            onStart={vi.fn()}
                            isSubmitting={false}
                        />
                    )}
                />
            </Routes>
            <LocationProbe />
        </MemoryRouter>,
    );
}

describe('ScenarioWorkspace', () => {
    beforeEach(() => window.sessionStorage.clear());

    it('opens the first step when no step is given', () => {
        renderAt('/scenario');
        expect(screen.getByTestId('path')).toHaveTextContent('/scenario/infrastructure');
        expect(screen.getByTestId('step-infrastructure')).toBeInTheDocument();
    });

    it('redirects an unknown step to the first step', () => {
        renderAt('/scenario/not-a-step');
        expect(screen.getByTestId('path')).toHaveTextContent('/scenario/infrastructure');
    });

    it('marks the current step and moves forward and back', async () => {
        const user = userEvent.setup();
        renderAt('/scenario/infrastructure');

        const steps = screen.getByRole('navigation', { name: 'Setup steps' });
        expect(steps.querySelector('[aria-current="step"]')).toHaveTextContent('Infrastructure');

        await user.click(screen.getByRole('link', { name: /Next: Workload/ }));
        expect(screen.getByTestId('path')).toHaveTextContent('/scenario/workload');
        expect(screen.getByTestId('step-workload')).toBeInTheDocument();
        // The step we left is now marked as reviewed.
        expect(screen.getByRole('link', { name: /Infrastructure\s*Reviewed/ })).toBeInTheDocument();

        await user.click(screen.getByRole('link', { name: 'Infrastructure' }));
        expect(screen.getByTestId('path')).toHaveTextContent('/scenario/infrastructure');
    });

    it('has no Next button on the last step and reflects verification', () => {
        renderAt('/scenario/review', {
            status: 'valid',
            evidence: { configSha256: 'a'.repeat(64), schemaVersion: '2.0', nodeCount: 20, linkCount: 19 } as never,
        });
        expect(screen.queryByRole('link', { name: /^Next:/ })).not.toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Economics & carbon' })).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /Review & run\s*Verified/ })).toBeInTheDocument();
    });
});
