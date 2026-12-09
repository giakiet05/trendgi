import { useQuery } from '@tanstack/react-query';
import { usePreferences, useDemo } from '../app/context';
import { request } from './client';
import { useActiveNamespace, type AnalyticsData } from './analytics-api';
import type { PageMeta, TopicCategory, TopicDomain, Source } from './contracts';

/** List-only API DTO: no evidence, observations, story or full analysis payload. */
export interface AnalyticsListItem {
  id: string; topic_id?: string; name: string; category?: TopicCategory | 'UNANALYZED'; domain: TopicDomain | null;
  size: number | null; items_24h?: number | null; sources: Partial<Record<Source, number>>; keywords?: { term: string; weight: number }[];
  quality: string | null; flagged: boolean | null; noise_reason: string | null;
  hidden?: { reason: string; note: string }; reviewed: boolean;
  status?: string; open_trend_id?: string; wave?: number; on_story: string | null;
  label?: { value: string; note: string }; score: number | null;
  engagement?: { views_total: number | null; interactions_total: number | null };
  updated_at: string; sparkline?: number[];
}

/** Page metadata includes global matching category counts, not counts of the current page. */
export interface AnalyticsList { items: AnalyticsListItem[]; page: PageMeta; counts: Record<string, number> }

/** Fetch one server-filtered page; page size and namespace are explicit cache-key dimensions. */
export async function fetchAnalyticsList(collection: 'topics' | 'trends', params: URLSearchParams, size: number, namespace: string | null, signal?: AbortSignal): Promise<AnalyticsList> {
  const query = new URLSearchParams(params);
  query.set('page[number]', query.get('page') || '1'); query.delete('page');
  query.set('page[size]', String(size));
  if (namespace) query.set('namespace', namespace);
  const response = await request<AnalyticsListItem[]>(`/api/v1/admin/analytics/${collection}?${query}`, { signal });
  if (!response.meta.page) throw new Error('Missing analytics pagination metadata.');
  const meta = response.meta as typeof response.meta & { counts: Record<string, number> };
  return { items: response.data, page: meta.page!, counts: meta.counts };
}

/** Use the complete list query as its frontend key; focus/reconnect rechecks backend freshness. */
export function useAnalyticsList(collection: 'topics' | 'trends', params: URLSearchParams, size: number) {
  const namespace = useActiveNamespace();
  return useQuery({ queryKey: ['analytics', 'list', collection, namespace, params.toString(), size], queryFn: ({ signal }) => fetchAnalyticsList(collection, params, size, namespace, signal), staleTime: 0, refetchOnWindowFocus: true });
}

/** Load detail only for its route ID; demo retains its synthetic dataset without a network request. */
export function useAnalyticsDetail(collection: 'topics' | 'trends', id: string | undefined) {
  const { mode } = usePreferences(), demo = useDemo(), namespace = useActiveNamespace();
  const query = useQuery({ queryKey: ['analytics', 'detail', collection, id, namespace], enabled: mode === 'hybrid' && Boolean(id), staleTime: 0, refetchOnWindowFocus: true,
    queryFn: async ({ signal }) => (await request<AnalyticsData>(`/api/v1/admin/analytics/${collection}/${encodeURIComponent(id!)}${namespace ? `?namespace=${encodeURIComponent(namespace)}` : ''}`, { signal })).data });
  return { data: mode === 'demo' ? demo : query.data, query };
}
