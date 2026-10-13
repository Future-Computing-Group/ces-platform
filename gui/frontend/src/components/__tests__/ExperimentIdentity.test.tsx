import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import type { SharedConfig } from '../../App';
import ExperimentIdentity from '../topology/ExperimentIdentity';

const baseConfig = {
  experimentName: '',
  campaignName: '',
  serverCount: 20,
  customServerCount: 50,
  orchestration: 'EDGE_AND_CLOUD',
  cloudConfig: { count: 2 },
  placement: {
    coordinateSystem: 'cartesian_meters',
    devices: { mode: 'weighted_zones', zones: [{ id: 'z1' }, { id: 'z2' }] },
    edgeSites: [
      { id: 'local', serverCount: 8 },
      { id: 'regional', serverCount: 12 },
    ],
    cloudRegions: [{ id: 'eu', serverCount: 2 }],
  },
} as unknown as SharedConfig;

function Harness() {
  const [config, setConfig] = useState(baseConfig);
  return <ExperimentIdentity sharedConfig={config} setSharedConfig={setConfig} />;
}

describe('ExperimentIdentity', () => {
  it('edits stable experiment and campaign identity while showing placement state', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    await user.type(screen.getByLabelText('Experiment name'), 'Figure 4 baseline');
    await user.type(screen.getByLabelText('Campaign'), 'camera-ready');

    expect(screen.getByLabelText('Experiment name')).toHaveValue('Figure 4 baseline');
    expect(screen.getByLabelText('Campaign')).toHaveValue('camera-ready');
    expect(screen.getByText('2 device zones')).toBeInTheDocument();
    expect(screen.getByText('20/20 named Edge servers')).toBeInTheDocument();
    expect(screen.getByText('2/2 Cloud instances')).toBeInTheDocument();
  });

  it('jumps to a named scenario section', async () => {
    const user = userEvent.setup();
    const scrollIntoView = vi.fn();
    const target = document.createElement('div');
    target.id = 'scenario-locations';
    target.scrollIntoView = scrollIntoView;
    document.body.appendChild(target);

    render(<Harness />);
    await user.click(screen.getByRole('button', { name: /04 Locations/ }));

    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth', block: 'start' });
    target.remove();
  });
});
