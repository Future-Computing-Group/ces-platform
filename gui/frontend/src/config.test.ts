import { describe, expect, it } from 'vitest';

import { resolveBackendUrl } from './config';

describe('resolveBackendUrl', () => {
  it('uses the configured backend and removes trailing slashes', () => {
    expect(resolveBackendUrl(' https://api.example.test/// ', 'https://app.example.test')).toBe(
      'https://api.example.test',
    );
  });

  it('uses the same-origin fallback when no backend is configured', () => {
    expect(resolveBackendUrl(undefined, 'https://app.example.test')).toBe('https://app.example.test');
  });
});
