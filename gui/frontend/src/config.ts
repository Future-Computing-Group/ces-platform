export function resolveBackendUrl(configuredUrl: string | undefined, fallbackUrl: string): string {
  return (configuredUrl?.trim() || fallbackUrl).replace(/\/+$/, '');
}

const browserOrigin = typeof window === 'undefined' ? '' : window.location.origin;
const defaultBackendUrl = import.meta.env.DEV ? 'http://localhost:8000' : browserOrigin;

// Production uses the same-origin nginx proxy. Local Vite
// development keeps talking directly to the FastAPI development server.
export const BACKEND_URL = resolveBackendUrl(import.meta.env.VITE_BACKEND_URL, defaultBackendUrl);
export const DEFAULT_TARGET_ID = (import.meta.env.VITE_CES_DEFAULT_TARGET_ID || 'local-default').trim();
