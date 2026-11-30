import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import type { SharedConfig } from '../../App'

// Mock axios
vi.mock('axios', () => ({
  default: {
    post: vi.fn(),
  },
}))

// Mock child components to isolate TopologyConfig testing
vi.mock('../TopologyMap', () => ({
  default: ({ data }: { data: unknown }) => (
    <div data-testid="topology-map">
      TopologyMap: {data ? 'has data' : 'no data'}
    </div>
  ),
}))

vi.mock('../topology/ArchitectureConfig', () => ({
  default: ({ sharedConfig, setSharedConfig }: { sharedConfig: SharedConfig; setSharedConfig: (config: SharedConfig) => void }) => (
    <div data-testid="architecture-config">
      <button
        onClick={() => setSharedConfig({ ...sharedConfig, controlArchitecture: 'Decentralized' })}
        data-testid="change-architecture"
      >
        Change Architecture
      </button>
    </div>
  ),
}))

vi.mock('../topology/ServerCapacityConfig', () => ({
  default: () => <div data-testid="server-capacity-config">ServerCapacityConfig</div>,
}))

vi.mock('../topology/StrategyConfig', () => ({
  default: () => <div data-testid="strategy-config">StrategyConfig</div>,
}))

vi.mock('../topology/MapConfig', () => ({
  default: () => <div data-testid="map-config">MapConfig</div>,
}))

vi.mock('../topology/LocationConfig', () => ({
  default: () => <div data-testid="location-config">LocationConfig</div>,
}))

// Import after mocking
import TopologyConfig from '../TopologyConfig'
import axios from 'axios'
import { BACKEND_URL } from '../../config';

describe('TopologyConfig', () => {
  const defaultSharedConfig: SharedConfig = {
    experimentName: '',
    campaignName: '',
    controlArchitecture: 'Centralized',
    orchestration: 'EDGE_ONLY',
    serverCount: 20,
    customServerCount: 0,
    pricingModel: 'Stackelberg',
    pricingCategory: 'classic',
    executionMode: 'both',
    mapLength: 1100,
    mapWidth: 1100,
    coverageRadius: 45,
    placement: {
      coordinateSystem: 'cartesian_meters',
      devices: { mode: 'uniform', zones: [] },
      edgeSites: [],
      cloudRegions: [],
    },
    linkStrategy: 'tree',
    placementStrategy: 'degree',
    loadPattern: 'steady',
    seed: 42,
    ddpgConfig: {
      learningRateActor: 0.0001,
      learningRateCritic: 0.001,
      discountFactor: 0.99,
      tau: 0.001,
      replayBufferSize: 100000,
      batchSize: 64,
      randomDecisionSteps: 0,
      modelUpdates: 1,
      noiseSD: 0.2,
      noiseDecay: 0.000001,
    },
    greedyConfig: {
      lowThreshold: 0.30,
      highThreshold: 0.70,
    },
    lyapunovConfig: {
      v: 10.0,
    },
    cloudConfig: {
      count: 1,
      cores: 64,
      mips: 50000,
      ram: 262144,
      storage: 10000000,
      idleConsumption: 400,
      maxConsumption: 900,
      priceAction: 0.5,
    },
    economicsConfig: {
      currencyCode: 'USD',
      electricityPricePerKWh: 0.1341,
      powerUsageEffectiveness: 1.56,
      maxTariffPerGi: 0.000005555555555555556,
      referencePriceAction: 0.5,
      ingressCostPerGb: 0,
      egressCostPerGb: 0.09,
      slaPenaltyFraction: 0.1,
      edgeInfrastructureCostPerServerHour: 0.16,
      cloudInfrastructureCostPerServerHour: 0.5,
      pricingIntervalSeconds: 5,
    },
    decisionConfig: { policy: 'WEIGHTED' },
    sloConfig: {
      enforceDeadline: true,
      completionSafetyMargin: 1,
      maxPaymentPerTask: null,
      maxCarbonPerTaskGco2: null,
      minSuccessRate: 0.95,
      maxOperationalCarbonRateGco2PerHour: null,
    },
    carbonConfig: {
      enabled: true,
      deviceIntensityGco2PerKWh: 250,
      edgeIntensityGco2PerKWh: 200,
      defaultCloudIntensityGco2PerKWh: 300,
      sourceLabel: 'test fixture',
    },
    homoConfig: {
      cores: 15,
      mips: 20000,
      ram: 80000,
      storage: 1280000,
      idleConsumption: 105,
      maxConsumption: 185,
    },
    computeTargets: [],
    selectedTargetId: 'local-default',
    duration: 60,
    iterations: 100,
    parallelSimulation: false,
    updateInterval: 1,
    simBatchSize: 100,
    waitForAllTasks: true,
    deviceCount: 1000,
    bastionHost: '',
    bastionPort: 22,
    bastionUser: '',
    targetHost: '',
    targetUser: '',
    sshKeyPath: '~/.ssh/id_ed25519',
    remoteDir: '',
    resourceMode: 'auto',
    resourceSpec: null,
    networkConfig: {},
    deviceClasses: {},
    applications: [],
  }

  let mockSetSharedConfig: ReturnType<typeof vi.fn>

  beforeEach(() => {
    vi.clearAllMocks()
    mockSetSharedConfig = vi.fn()

      // Mock successful API response
      ; (axios.post as ReturnType<typeof vi.fn>).mockResolvedValue({
        data: {
          data: {
            servers: [{ id: 1, x: 100, y: 100 }],
            accessPoints: [{ id: 1, x: 200, y: 200 }],
            links: [],
          },
        },
      })
  })

  it('renders the infrastructure step cards', () => {
    render(
      <TopologyConfig
        sharedConfig={defaultSharedConfig}
        setSharedConfig={mockSetSharedConfig}
      />
    )

    for (const heading of ['Topology', 'Edge servers', 'Network', 'Map bounds', 'Deployment locations']) {
      expect(screen.getByRole('heading', { name: heading })).toBeInTheDocument()
    }
    expect(screen.queryByText('Experiment identity')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Experiment name')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Campaign')).not.toBeInTheDocument()
    expect(screen.queryByText('Quick start')).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Supervisor demo' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Load demo' })).not.toBeInTheDocument()
  })

  it('renders all sub-components', () => {
    render(
      <TopologyConfig
        sharedConfig={defaultSharedConfig}
        setSharedConfig={mockSetSharedConfig}
      />
    )

    expect(screen.getByTestId('server-capacity-config')).toBeInTheDocument()
    expect(screen.getByTestId('strategy-config')).toBeInTheDocument()
    expect(screen.getByTestId('map-config')).toBeInTheDocument()
    expect(screen.getByTestId('location-config')).toBeInTheDocument()
    // Control and placement policy live in the Placement & SLOs step.
    expect(screen.queryByTestId('architecture-config')).not.toBeInTheDocument()
  })

  it('does not show DDPG config when pricing model is not DDPG', () => {
    render(
      <TopologyConfig
        sharedConfig={{ ...defaultSharedConfig, pricingModel: 'Stackelberg' }}
        setSharedConfig={mockSetSharedConfig}
      />
    )

    expect(screen.queryByText(/DDPG Deep RL Hyperparameters/i)).not.toBeInTheDocument()
  })

  it('does not show pricing hyperparameters (moved to PricingConfigPage)', () => {
    render(
      <TopologyConfig
        sharedConfig={{ ...defaultSharedConfig, pricingModel: 'DDPG' }}
        setSharedConfig={mockSetSharedConfig}
      />
    )

    // Pricing panels moved to dedicated page
    expect(screen.queryByText(/DDPG Deep RL Hyperparameters/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/Greedy Model Thresholds/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/Lyapunov Control Parameters/i)).not.toBeInTheDocument()
  })

  it('fetches preview data on mount', async () => {
    render(
      <TopologyConfig
        sharedConfig={defaultSharedConfig}
        setSharedConfig={mockSetSharedConfig}
      />
    )

    // Wait for debounced API call
    await waitFor(
      () => {
        expect(axios.post).toHaveBeenCalled()
      },
      { timeout: 1000 }
    )

    expect(axios.post).toHaveBeenCalledWith(
      `${BACKEND_URL}/api/config/preview`,
      expect.objectContaining({
        topology: 'C',
        server_count: 20,
        map_length: 1100,
        map_width: 1100,
      })
    )
  })

  it('uses correct topology code for different architectures', async () => {
    // Test Hybrid
    const { rerender } = render(
      <TopologyConfig
        sharedConfig={{ ...defaultSharedConfig, controlArchitecture: 'Hybrid' }}
        setSharedConfig={mockSetSharedConfig}
      />
    )

    await waitFor(
      () => {
        expect(axios.post).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ topology: 'H' })
        )
      },
      { timeout: 1000 }
    )

    vi.clearAllMocks()

    // Test Decentralized
    rerender(
      <TopologyConfig
        sharedConfig={{ ...defaultSharedConfig, controlArchitecture: 'Decentralized' }}
        setSharedConfig={mockSetSharedConfig}
      />
    )

    await waitFor(
      () => {
        expect(axios.post).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ topology: 'D' })
        )
      },
      { timeout: 1000 }
    )
  })

  it('handles custom server count correctly', async () => {
    render(
      <TopologyConfig
        sharedConfig={{
          ...defaultSharedConfig,
          serverCount: 'Custom',
          customServerCount: 50,
        }}
        setSharedConfig={mockSetSharedConfig}
      />
    )

    await waitFor(
      () => {
        expect(axios.post).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ server_count: 50 })
        )
      },
      { timeout: 1000 }
    )
  })

  it('handles API errors gracefully', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => { })

      ; (axios.post as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('Network error'))

    render(
      <TopologyConfig
        sharedConfig={defaultSharedConfig}
        setSharedConfig={mockSetSharedConfig}
      />
    )

    await waitFor(
      () => {
        expect(consoleError).toHaveBeenCalledWith('Failed to fetch preview', expect.any(Error))
      },
      { timeout: 1000 }
    )

    consoleError.mockRestore()
  })
})
