import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { SharedConfig } from '../../App';
import ScenarioPresetCard from './ScenarioPresetCard';

const current = {
    experimentName: 'current-work',
    computeTargets: [
        { id: 'local-default', name: 'Local Machine', mode: 'local' },
    ],
    selectedTargetId: 'local-default',
} as unknown as SharedConfig;

describe('ScenarioPresetCard', () => {
    it('explains the bounded demo before replacing the current scenario', () => {
        const setSharedConfig = vi.fn();
        render(<ScenarioPresetCard setSharedConfig={setSharedConfig} />);

        expect(screen.getByRole('heading', { name: 'Supervisor demo' })).toBeInTheDocument();
        expect(screen.getByText('1 simulated minute')).toBeInTheDocument();
        expect(screen.getByText('2 symmetric providers')).toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', { name: 'Load demo' }));
        expect(screen.getByRole('alertdialog', { name: 'Replace the current scenario?' })).toBeInTheDocument();
        expect(setSharedConfig).not.toHaveBeenCalled();

        fireEvent.click(screen.getByRole('button', { name: 'Keep current' }));
        expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
        expect(setSharedConfig).not.toHaveBeenCalled();
    });

    it('applies the deterministic preset and reports the next verification step', () => {
        const setSharedConfig = vi.fn();
        render(<ScenarioPresetCard setSharedConfig={setSharedConfig} />);

        fireEvent.click(screen.getByRole('button', { name: 'Load demo' }));
        fireEvent.click(screen.getByRole('button', { name: 'Replace with demo' }));

        expect(setSharedConfig).toHaveBeenCalledTimes(1);
        const update = setSharedConfig.mock.calls[0][0] as (value: SharedConfig) => SharedConfig;
        const result = update(current);
        expect(result.experimentName).toBe('supervisor-demo');
        expect(result.duration).toBe(1);
        expect(result.deviceCount).toBe(20);
        expect(result.selectedTargetId).toBe('local-default');
        expect(screen.getByRole('status')).toHaveTextContent('use Verify');
    });
});
