import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Layout from '../Layout';
import { THEME_STORAGE_KEY } from '../../../lib/theme';

vi.mock('../Topbar', () => ({
  default: ({ theme, onToggleTheme }: { theme: string; onToggleTheme: () => void }) => (
    <button onClick={onToggleTheme} data-testid="theme-toggle">
      {theme}
    </button>
  ),
}));

vi.mock('../Sidebar', () => ({
  default: () => <div data-testid="sidebar" />,
}));

vi.mock('../ControlPanel', () => ({
  default: () => <div data-testid="control-panel" />,
}));

function renderLayout() {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Layout
        sharedConfig={{} as any}
        setSharedConfig={vi.fn() as any}
        activeCount={0}
        activeJob={null}
        running={false}
        onStart={vi.fn()}
        onStop={vi.fn()}
        isSubmitting={false}
      >
        <div>Content</div>
      </Layout>
    </MemoryRouter>
  );
}

describe('Layout theme behavior', () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.classList.remove('dark');
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: query === '(min-width: 1180px)',
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    });
  });

  it('uses dark theme by default', async () => {
    renderLayout();
    await waitFor(() => {
      expect(document.documentElement.classList.contains('dark')).toBe(true);
    });
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
  });

  it('loads stored light theme and toggles to dark', async () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'light');
    renderLayout();

    await waitFor(() => {
      expect(document.documentElement.classList.contains('dark')).toBe(false);
    });
    expect(screen.getByTestId('theme-toggle')).toHaveTextContent('light');

    fireEvent.click(screen.getByTestId('theme-toggle'));

    await waitFor(() => {
      expect(document.documentElement.classList.contains('dark')).toBe(true);
    });
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
    expect(screen.getByTestId('theme-toggle')).toHaveTextContent('dark');
  });
});
