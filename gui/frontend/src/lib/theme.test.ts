import { beforeEach, describe, expect, it } from 'vitest';
import { applyTheme, getInitialTheme, THEME_STORAGE_KEY } from './theme';

describe('theme utilities', () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.classList.remove('dark');
    delete document.documentElement.dataset.theme;
    document.documentElement.style.colorScheme = '';
  });

  it('defaults to dark when no theme is stored', () => {
    expect(getInitialTheme()).toBe('dark');
  });

  it('returns a valid stored theme', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'light');
    expect(getInitialTheme()).toBe('light');
  });

  it('falls back to dark when stored value is invalid', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'blue');
    expect(getInitialTheme()).toBe('dark');
  });

  it('applies and persists dark theme', () => {
    applyTheme('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(document.documentElement.style.colorScheme).toBe('dark');
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
  });

  it('applies and persists light theme', () => {
    applyTheme('light');
    expect(document.documentElement.classList.contains('dark')).toBe(false);
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(document.documentElement.style.colorScheme).toBe('light');
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('light');
  });
});
