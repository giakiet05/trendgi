import { useQuery } from '@tanstack/react-query';
import { usePreferences } from '../app/context';
import { request } from './client';
import type { SystemInfo } from './contracts';

/** Read the deployment's system mode and version (`GET /api/v1/admin/system/info`). */
export async function fetchSystemInfo(signal?: AbortSignal): Promise<SystemInfo> {
  return (await request<SystemInfo>('/api/v1/admin/system/info', { signal })).data;
}

/**
 * Whether development-only features are available: only against a live backend running in dev mode.
 * Synthetic demo data never shows them, and a failed or pending lookup counts as production.
 */
export function useDevMode(): boolean {
  return useSystemInfo()?.mode === 'dev';
}

/**
 * Whether admin backtest series and namespace previews are enabled on the live backend.
 * Defaults to `useDevMode()` when the server omits `backtest_enabled`.
 */
export function useBacktestEnabled(): boolean {
  const info = useSystemInfo();
  return info?.backtest_enabled ?? info?.mode === 'dev';
}

/** The live backend's system info, or undefined in demo mode and while the lookup is pending or failed. */
export function useSystemInfo(): SystemInfo | undefined {
  const { mode } = usePreferences();
  const info = useQuery({ queryKey: ['system', 'info'], queryFn: ({ signal }) => fetchSystemInfo(signal), enabled: mode === 'hybrid', staleTime: Infinity });
  return mode === 'hybrid' ? info.data : undefined;
}

/**
 * Release versions to show: the dashboard's own (from `/config.js`, written at container start from APP_VERSION)
 * and the server's; `mismatch` flags a container left on another release.
 */
export function useVersions(): { dashboard: string; server?: string; mismatch: boolean } {
  const dashboard = window.__DASHBOARD_CONFIG__?.version || 'dev', server = useSystemInfo()?.version;
  return { dashboard, server, mismatch: server !== undefined && server !== dashboard };
}
