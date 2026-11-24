import { useQuery } from '@tanstack/react-query';
import { usePreferences } from '../app/context';
import { request } from './client';
import type { SystemInfo } from './contracts';

/** Read the deployment's system mode (`GET /api/v1/admin/system/info`). */
export async function fetchSystemInfo(signal?: AbortSignal): Promise<SystemInfo> {
  return (await request<SystemInfo>('/api/v1/admin/system/info', { signal })).data;
}

/**
 * Whether development-only features are available: only against a live backend running in dev mode.
 * Synthetic demo data never shows them, and a failed or pending lookup counts as production.
 */
export function useDevMode(): boolean {
  const { mode } = usePreferences();
  const info = useQuery({ queryKey: ['system', 'info'], queryFn: ({ signal }) => fetchSystemInfo(signal), enabled: mode === 'hybrid', staleTime: Infinity });
  return mode === 'hybrid' && info.data?.mode === 'dev';
}
