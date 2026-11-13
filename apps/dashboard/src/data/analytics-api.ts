import { useQuery, type UseQueryResult } from '@tanstack/react-query';
import { usePreferences, useDemo } from '../app/context';
import { useVisible } from '../lib/hooks';
import { request } from './client';
import type { Item, Topic, Trend } from './contracts';

/** Topics, trend episodes and their evidence items in the UI contract shape. */
export interface AnalyticsData { topics: Topic[]; trends: Trend[]; items: Item[]; updated_at: string | null }

/** Read the Backend snapshot written by the Processing stage (`GET /api/v1/analytics/snapshot`). */
export async function fetchAnalytics(signal?: AbortSignal): Promise<AnalyticsData> {
  return (await request<AnalyticsData>('/api/v1/analytics/snapshot', { signal })).data;
}

const REFRESH_MS = 60_000;

/**
 * Analytics data for the user pages: synthetic demo data in demo mode, the live snapshot in hybrid mode.
 * `data` is undefined while the live snapshot loads or failed; render `query` with QueryState then.
 */
export function useAnalytics(): { data: AnalyticsData | undefined; query: Pick<UseQueryResult<unknown>, 'isPending' | 'error' | 'refetch'>; live: boolean } {
  const { mode } = usePreferences(), demo = useDemo(), visible = useVisible();
  const query = useQuery({ queryKey: ['analytics', 'snapshot'], queryFn: ({ signal }) => fetchAnalytics(signal), enabled: mode === 'hybrid',
    refetchInterval: mode === 'hybrid' && visible ? REFRESH_MS : false });
  if (mode === 'demo') {
    return { data: { topics: demo.topics, trends: demo.trends, items: demo.items, updated_at: demo.updated_at }, query, live: false };
  }
  return { data: query.data, query, live: true };
}
