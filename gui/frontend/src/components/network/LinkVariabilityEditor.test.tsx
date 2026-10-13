import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import type { LinkVariability } from '../../App';
import LinkVariabilityEditor from './LinkVariabilityEditor';

const inherited: LinkVariability = {
    mode: 'EMPIRICAL_TRACE', updateIntervalSeconds: 60, replayMode: 'LOOP',
    offsetStrategy: 'SEEDED', fixedOffset: 0, correlationGroup: 'regional-shared',
    latencySamplesSeconds: [0.01, 0.02], bandwidthSamplesMbps: [100, 80],
    source: {
        kind: 'ASSUMPTION', label: 'pilot', version: 'v1', uri: '', sha256: '',
        observationStart: '', observationEnd: '', method: '', sourceLocation: '', targetLocation: '',
    },
};

function Harness({ withInheritance = false }: { withInheritance?: boolean }) {
    const [value, setValue] = useState<LinkVariability>();
    return <>
        <LinkVariabilityEditor value={value} inheritedValue={withInheritance ? inherited : undefined}
            onChange={setValue} correlationGroup="site-a" />
        <output data-testid="group">{value?.correlationGroup ?? 'none'}</output>
        <output data-testid="source">{value?.source.label ?? 'none'}</output>
    </>;
}

describe('LinkVariabilityEditor', () => {
    it('makes inherited evidence visible and creates an explicit removable override', async () => {
        const user = userEvent.setup();
        render(<Harness withInheritance />);

        expect(screen.getByText(/inherited · 2 paired samples/)).toBeInTheDocument();
        await user.click(screen.getByRole('checkbox'));
        expect(screen.getByTestId('group')).toHaveTextContent('regional-shared');
        await user.click(screen.getByRole('checkbox'));
        expect(screen.getByTestId('group')).toHaveTextContent('none');
    });

    it('imports the calibration artifact emitted by the builder', async () => {
        const user = userEvent.setup();
        render(<Harness />);
        await user.click(screen.getByRole('checkbox'));
        const artifact = {
            schema: 'ces-network-calibration/v1',
            variability: { ...inherited, source: { ...inherited.source, label: 'Measured fixture' } },
        };
        const file = new File([JSON.stringify(artifact)], 'profile.json', { type: 'application/json' });

        await user.upload(screen.getByLabelText('Import calibration artifact'), file);

        expect(screen.getByTestId('source')).toHaveTextContent('Measured fixture');
        expect(screen.getByLabelText(/Paired observations/)).toHaveValue('10,100\n20,80');
    });
});
