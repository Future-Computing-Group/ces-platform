import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import axios from 'axios';
import ResourceConfig from '../ResourceConfig';

// Mock axios
vi.mock('axios', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

const mockedAxios = axios as unknown as {
  get: ReturnType<typeof vi.fn>;
  post: ReturnType<typeof vi.fn>;
};

describe('ResourceConfig', () => {
  const defaultProps = {
    pricingModel: 'Stackelberg',
    deviceCount: 1000,
    serverCount: 20,
    topology: 'Centralized',
    loadPattern: 'steady',
    duration: 60,
    iterations: 100,
    resourceMode: 'auto' as const,
    resourceSpec: null,
    selectedTargetId: 'local-default',
    computeTargets: [
      {
        id: 'local-default',
        name: 'Local',
        mode: 'local' as const,
        accessMethod: 'ssh' as const,
        bastionHost: '',
        bastionPort: 22,
        bastionUser: '',
        targetHost: '',
        targetUser: '',
        sshKeyPath: '~/.ssh/id_ed25519',
        remoteDir: '',
      },
    ],
    onResourceModeChange: vi.fn(),
    onResourceSpecChange: vi.fn(),
  };

  const mockEstimatedResponse = {
    status: 'success',
    data: {
      estimated: {
        memory_mb: 8192,
        cpu_cores: 2.0,
        storage_mb: 2048,
        tier: 'standard',
        confidence: 'high',
        warnings: [],
      },
    },
  };

  const mockHostResponse = {
    status: 'success',
    data: {
      available: {
        total_memory_mb: 32768,
        available_memory_mb: 16384,
        total_cpu_cores: 16,
        available_cpu_cores: 12.0,
        total_storage_mb: 102400,
        available_storage_mb: 51200,
      },
    },
  };

  beforeEach(() => {
    vi.clearAllMocks();
    mockedAxios.post.mockImplementation((url: string) =>
      Promise.resolve({
        data: url.includes('/api/resources/host') ? mockHostResponse : mockEstimatedResponse,
      })
    );
    mockedAxios.get.mockResolvedValue({ data: mockHostResponse });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders collapsed view with resource summary', async () => {
    const props = {
      ...defaultProps,
      resourceSpec: {
        memory_mb: 8192,
        cpu_cores: 2.0,
        storage_mb: 2048,
      },
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    expect(screen.getByText('RESOURCES')).toBeInTheDocument();
    expect(screen.getByText('Auto')).toBeInTheDocument();
    expect(screen.getByText(/8\.0 GB/)).toBeInTheDocument();
    expect(screen.getByText(/2 cores/)).toBeInTheDocument();
  });

  it('expands when clicked', async () => {
    await act(async () => {
      render(<ResourceConfig {...defaultProps} />);
    });

    // Initially collapsed - look for mode selector which is in expanded view
    expect(screen.queryByText('Auto-estimate')).not.toBeInTheDocument();

    // Click to expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    // Now expanded
    expect(screen.getByText('Auto-estimate')).toBeInTheDocument();
    expect(screen.getByText('Manual')).toBeInTheDocument();
  });

  it('fetches estimated resources on mount', async () => {
    await act(async () => {
      render(<ResourceConfig {...defaultProps} />);
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledWith(
        expect.stringContaining('/api/resources/estimate'),
        expect.objectContaining({
          pricing_model: 'Stackelberg',
          device_count: 1000,
          server_count: 20,
        })
      );
    });
  });

  it('converts topology names to codes for API', async () => {
    const props = {
      ...defaultProps,
      topology: 'Distributed',
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledWith(
        expect.stringContaining('/api/resources/estimate'),
        expect.objectContaining({
          topology: 'D',
        })
      );
    });
  });

  it('calls onResourceSpecChange in auto mode when estimate received', async () => {
    const onResourceSpecChange = vi.fn();

    await act(async () => {
      render(
        <ResourceConfig
          {...defaultProps}
          onResourceSpecChange={onResourceSpecChange}
        />
      );
    });

    await waitFor(() => {
      expect(onResourceSpecChange).toHaveBeenCalledWith(
        expect.objectContaining({
          memory_mb: 8192,
          cpu_cores: 2.0,
          storage_mb: 2048,
        })
      );
    });
  });

  it('switches to manual mode when button clicked', async () => {
    const onResourceModeChange = vi.fn();

    await act(async () => {
      render(
        <ResourceConfig
          {...defaultProps}
          onResourceModeChange={onResourceModeChange}
        />
      );
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    // Click manual button
    await act(async () => {
      fireEvent.click(screen.getByText('Manual'));
    });

    expect(onResourceModeChange).toHaveBeenCalledWith('manual');
  });

  it('shows manual sliders when in manual mode', async () => {
    const props = {
      ...defaultProps,
      resourceMode: 'manual' as const,
      resourceSpec: {
        memory_mb: 8192,
        cpu_cores: 2.0,
        storage_mb: 2048,
      },
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    // Should show slider elements (range inputs)
    const sliders = screen.getAllByRole('slider');
    expect(sliders.length).toBe(3); // Memory, CPU, Storage
  });

  it('calls onResourceSpecChange when manual slider changed', async () => {
    const onResourceSpecChange = vi.fn();

    const props = {
      ...defaultProps,
      resourceMode: 'manual' as const,
      resourceSpec: {
        memory_mb: 8192,
        cpu_cores: 2.0,
        storage_mb: 2048,
      },
      onResourceSpecChange,
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    // Change memory slider
    const sliders = screen.getAllByRole('slider');
    const memorySlider = sliders[0];

    await act(async () => {
      fireEvent.change(memorySlider, { target: { value: '9216' } });
    });

    expect(onResourceSpecChange).toHaveBeenCalledWith(
      expect.objectContaining({
        memory_mb: 9216,
      })
    );
  });

  it('fetches host resources when expanded', async () => {
    await act(async () => {
      render(<ResourceConfig {...defaultProps} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledWith(
        expect.stringContaining('/api/resources/host'),
        expect.objectContaining({
          id: 'local-default',
        })
      );
    });
  });

  it('displays host resources when expanded', async () => {
    await act(async () => {
      render(<ResourceConfig {...defaultProps} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    await waitFor(() => {
      expect(screen.getByText(/Host capacity:/)).toBeInTheDocument();
    });
  });

  it('shows usage percentage bar', async () => {
    const props = {
      ...defaultProps,
      resourceSpec: {
        memory_mb: 16384, // 50% of 32768 total
        cpu_cores: 2.0,
        storage_mb: 2048,
      },
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    await waitFor(() => {
      expect(screen.getByText(/50% of total capacity/)).toBeInTheDocument();
    });
  });

  it('shows tier badge in auto mode', async () => {
    await act(async () => {
      render(<ResourceConfig {...defaultProps} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    await waitFor(() => {
      expect(screen.getByText('Standard')).toBeInTheDocument();
    });
  });

  it('shows warnings from estimation', async () => {
    mockedAxios.post.mockResolvedValueOnce({
      data: {
        status: 'success',
        data: {
          estimated: {
            memory_mb: 8192,
            cpu_cores: 4.0,
            storage_mb: 10240,
            tier: 'training',
            confidence: 'high',
            warnings: ['High device count (10000) may require extended runtime'],
          },
        },
      },
    });

    const props = {
      ...defaultProps,
      deviceCount: 10000,
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    await waitFor(() => {
      expect(screen.getByText(/High device count/)).toBeInTheDocument();
    });
  });

  it('handles API error gracefully', async () => {
    mockedAxios.post.mockRejectedValueOnce(new Error('Network error'));

    await act(async () => {
      render(<ResourceConfig {...defaultProps} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    await waitFor(() => {
      expect(screen.getByText(/Failed to estimate resources/)).toBeInTheDocument();
    });
  });

  it('shows Manual badge when in manual mode', async () => {
    const props = {
      ...defaultProps,
      resourceMode: 'manual' as const,
      resourceSpec: {
        memory_mb: 8192,
        cpu_cores: 2.0,
        storage_mb: 2048,
      },
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    expect(screen.getByText('Manual')).toBeInTheDocument();
  });

  it('shows info text for auto mode', async () => {
    await act(async () => {
      render(<ResourceConfig {...defaultProps} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    await waitFor(() => {
      expect(screen.getByText(/auto-estimated/i)).toBeInTheDocument();
    });
  });

  it('shows info text for manual mode', async () => {
    const props = {
      ...defaultProps,
      resourceMode: 'manual' as const,
      resourceSpec: {
        memory_mb: 8192,
        cpu_cores: 2.0,
        storage_mb: 2048,
      },
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    await waitFor(() => {
      expect(screen.getByText(/Manual override active/i)).toBeInTheDocument();
    });
  });

  it('re-estimates when config parameters change', async () => {
    const { rerender } = render(<ResourceConfig {...defaultProps} />);

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledTimes(1);
    });

    // Change device count
    await act(async () => {
      rerender(<ResourceConfig {...defaultProps} deviceCount={5000} />);
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledTimes(2);
      expect(mockedAxios.post).toHaveBeenLastCalledWith(
        expect.stringContaining('/api/resources/estimate'),
        expect.objectContaining({
          device_count: 5000,
        })
      );
    });
  });

  it('re-estimates when pricing model changes', async () => {
    const { rerender } = render(<ResourceConfig {...defaultProps} />);

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledTimes(1);
    });

    // Change pricing model
    await act(async () => {
      rerender(<ResourceConfig {...defaultProps} pricingModel="DDPG" />);
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledTimes(2);
      expect(mockedAxios.post).toHaveBeenLastCalledWith(
        expect.stringContaining('/api/resources/estimate'),
        expect.objectContaining({
          pricing_model: 'DDPG',
        })
      );
    });
  });

  it('shows high usage warning when above 80%', async () => {
    const props = {
      ...defaultProps,
      resourceSpec: {
        memory_mb: 20000, // exceeds 16384 available
        cpu_cores: 2.0,
        storage_mb: 2048,
      },
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    await waitFor(() => {
      expect(screen.getByText(/Memory Pressure/)).toBeInTheDocument();
    });
  });

  it('switches back to auto mode and updates spec', async () => {
    const onResourceModeChange = vi.fn();
    const onResourceSpecChange = vi.fn();

    const props = {
      ...defaultProps,
      resourceMode: 'manual' as const,
      resourceSpec: {
        memory_mb: 8192,
        cpu_cores: 4.0,
        storage_mb: 4096,
      },
      onResourceModeChange,
      onResourceSpecChange,
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    // Click auto-estimate button
    await act(async () => {
      fireEvent.click(screen.getByText('Auto-estimate'));
    });

    expect(onResourceModeChange).toHaveBeenCalledWith('auto');
    // Should also update spec to the estimated values
    expect(onResourceSpecChange).toHaveBeenCalledWith(
      expect.objectContaining({
        memory_mb: 8192,
        cpu_cores: 2.0,
      })
    );
  });
});

describe('ResourceConfig edge cases', () => {
  const defaultProps = {
    pricingModel: 'Stackelberg',
    deviceCount: 1000,
    serverCount: 20,
    topology: 'Centralized',
    loadPattern: 'steady',
    duration: 60,
    iterations: 100,
    resourceMode: 'auto' as const,
    resourceSpec: null,
    selectedTargetId: 'local-default',
    computeTargets: [
      {
        id: 'local-default',
        name: 'Local',
        mode: 'local' as const,
        accessMethod: 'ssh' as const,
        bastionHost: '',
        bastionPort: 22,
        bastionUser: '',
        targetHost: '',
        targetUser: '',
        sshKeyPath: '~/.ssh/id_ed25519',
        remoteDir: '',
      },
    ],
    onResourceModeChange: vi.fn(),
    onResourceSpecChange: vi.fn(),
  };

  beforeEach(() => {
    vi.clearAllMocks();
    const estimatePayload = {
      status: 'success',
      data: {
        estimated: {
          memory_mb: 8192,
          cpu_cores: 2.0,
          storage_mb: 2048,
          tier: 'standard',
          confidence: 'high',
          warnings: [],
        },
      },
    };
    const hostPayload = {
      status: 'success',
      data: {
        available: {
          total_memory_mb: 32768,
          available_memory_mb: 16384,
          total_cpu_cores: 16,
          available_cpu_cores: 12.0,
          total_storage_mb: 102400,
          available_storage_mb: 51200,
        },
      },
    };
    mockedAxios.post.mockImplementation((url: string) =>
      Promise.resolve({
        data: url.includes('/api/resources/host') ? hostPayload : estimatePayload,
      })
    );
    mockedAxios.get.mockResolvedValue({ data: hostPayload });
  });

  it('handles Hybrid topology', async () => {
    const props = {
      ...defaultProps,
      topology: 'Hybrid',
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledWith(
        expect.stringContaining('/api/resources/estimate'),
        expect.objectContaining({
          topology: 'H',
        })
      );
    });
  });

  it('handles already-coded topologies', async () => {
    const props = {
      ...defaultProps,
      topology: 'C',
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledWith(
        expect.stringContaining('/api/resources/estimate'),
        expect.objectContaining({
          topology: 'C',
        })
      );
    });
  });

  it('handles zero device count', async () => {
    const props = {
      ...defaultProps,
      deviceCount: 0,
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    // Should still make API call
    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalled();
    });
  });

  it('handles DDPG pricing model', async () => {
    const props = {
      ...defaultProps,
      pricingModel: 'DDPG',
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledWith(
        expect.stringContaining('/api/resources/estimate'),
        expect.objectContaining({
          pricing_model: 'DDPG',
        })
      );
    });
  });

  it('handles burst load pattern', async () => {
    const props = {
      ...defaultProps,
      loadPattern: 'burst',
    };

    await act(async () => {
      render(<ResourceConfig {...props} />);
    });

    await waitFor(() => {
      expect(mockedAxios.post).toHaveBeenCalledWith(
        expect.stringContaining('/api/resources/estimate'),
        expect.objectContaining({
          load_pattern: 'burst',
        })
      );
    });
  });

  it('handles host resource fetch failure gracefully', async () => {
    mockedAxios.post.mockImplementation((url: string) => {
      if (url.includes('/api/resources/host')) {
        return Promise.reject(new Error('Network error'));
      }
      return Promise.resolve({
        data: {
          status: 'success',
          data: {
            estimated: {
              memory_mb: 8192,
              cpu_cores: 2.0,
              storage_mb: 2048,
              tier: 'standard',
              confidence: 'high',
              warnings: [],
            },
          },
        },
      });
    });

    await act(async () => {
      render(<ResourceConfig {...defaultProps} />);
    });

    // Expand
    await act(async () => {
      fireEvent.click(screen.getByText('RESOURCES'));
    });

    // Should not crash, just not show host resources
    expect(screen.queryByText(/Host capacity:/)).not.toBeInTheDocument();
  });
});
