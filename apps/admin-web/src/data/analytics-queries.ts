import { useQuery, type UseQueryResult } from '@tanstack/react-query';
import { usePreferences, useDemo } from '../app/context';
import { request } from './client';
import { useActiveNamespace, type AnalyticsData } from './analytics-api';
import { demoInsights, demoList } from './demo-lists';
import type { Item, PageMeta, RiskLevel, Sentiment, Source, TopicDay, TopicDomain, TrendStatus } from './contracts';

/** List row of a topic or a trend; no observations, story or full analysis payload. Fields of one kind only are optional. */
export interface AnalyticsListItem {
  id: string; name: string; domain: TopicDomain | null; sentiment: Sentiment | null; risk: RiskLevel | null;
  size: number; posts_24h: number; previous_posts_24h: number; channels_24h: number; sources: Partial<Record<Source, number>>;
  engagement?: { views_total: number | null; interactions_total: number | null } | null; updated_at: string;
  /** Topics only: `status` is then the status of the open trend. */
  confirmed?: boolean; archived?: boolean; last_run_id?: string; stale_unanalyzed?: boolean; hidden?: { reason: string; note: string } | null; /** Why the review step took it down, or null. */ removed?: string | null; open_trend_id?: string | null; sparkline?: number[];
  status?: TrendStatus | null;
  /** Trends only. */
  topic_id?: string; /** Orders open trends, 0 to 100; null on closed ones. */ score?: number | null; peak_posts?: number; started_at?: string | null; ended_at?: string | null; end_reason?: string | null; label?: { value: string; note: string } | null;
}

/** `counts` holds the matching rows per tab over all pages (topics), or their total (trends). */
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
export function useAnalyticsList(collection: 'topics' | 'trends', params: URLSearchParams, size: number): { data: AnalyticsList | undefined; query: Pick<UseQueryResult<unknown>, 'isPending' | 'error' | 'refetch'> } {
  const { mode } = usePreferences(), demo = useDemo(), namespace = useActiveNamespace();
  const query = useQuery({ queryKey: ['analytics', 'list', collection, namespace, params.toString(), size], enabled: mode === 'hybrid', queryFn: ({ signal }) => fetchAnalyticsList(collection, params, size, namespace, signal), staleTime: 0, refetchOnWindowFocus: true });
  return { data: mode === 'demo' ? demoList(demo, collection, params, size) : query.data, query };
}

/** Namespace-wide figures and the short rankings of the Insights page. */
export interface Insights {
  counts: Record<string, number>; posts: number; trends: number; rising: number; emerging: number; sources: Partial<Record<Source, number>>; sentiment: Record<string, number>; daily: TopicDay[];
  topics: AnalyticsListItem[]; leaderboard: AnalyticsListItem[]; updated_at: string | null; highlight: { row: AnalyticsListItem; summary: string | null; activity: { at: string; posts: number }[] } | null;
}

/** Read the aggregates of a namespace; null reads live data. */
export async function fetchInsights(namespace: string | null, signal?: AbortSignal): Promise<Insights> {
  return (await request<Insights>(`/api/v1/admin/analytics/insights${namespace ? `?namespace=${encodeURIComponent(namespace)}` : ''}`, { signal })).data;
}

/** Aggregates of the Insights page, from the server or the demo store. */
export function useInsights() {
  const { mode } = usePreferences(), demo = useDemo(), namespace = useActiveNamespace();
  const query = useQuery({ queryKey: ['analytics', 'insights', namespace], enabled: mode === 'hybrid', staleTime: 0, refetchOnWindowFocus: true, queryFn: ({ signal }) => fetchInsights(namespace, signal) });
  return { data: mode === 'demo' ? demoInsights(demo) : query.data, query };
}

/** Load detail only for its route ID; demo retains its synthetic dataset without a network request. */
export function useAnalyticsDetail(collection: 'topics' | 'trends', id: string | undefined) {
  const { mode } = usePreferences(), demo = useDemo(), namespace = useActiveNamespace();
  const query = useQuery({ queryKey: ['analytics', 'detail', collection, id, namespace], enabled: mode === 'hybrid' && Boolean(id), staleTime: 0, refetchOnWindowFocus: true,
    queryFn: async ({ signal }) => (await request<AnalyticsData>(`/api/v1/admin/analytics/${collection}/${encodeURIComponent(id!)}${namespace ? `?namespace=${encodeURIComponent(namespace)}` : ''}`, { signal })).data });
  return { data: mode === 'demo' ? demo : query.data, query };
}

/** Compact row returned by GET /api/v1/admin/analytics/items. */
export interface AnalyticsItemRow {
  id: string;
  source: Source;
  title: string | null;
  text: string | null;
  author: string;
  url: string;
  published_at: string | null;
  collected_at: string;
  topic_id: string | null;
  topic_name: string | null;
  views: number | null;
}

/** Compact topic filter entry returned alongside paginated items. */
export interface AnalyticsTopicOption { id: string; name: string }

/** Paginated item list response with topic dropdown options. */
export interface AnalyticsItemList { items: AnalyticsItemRow[]; page: PageMeta; topics: AnalyticsTopicOption[] }

/** Single item detail response with resolved topic display name. */
export interface AnalyticsItemDetail { item: Item; topic_name: string | null }

/**
 * Fetch one server-filtered, DB-paginated page of items without loading the full analytics snapshot.
 * @param params URL search params (`q`, `source`, `topic`, `from`, `to`, `page`).
 * @param size Requested page size.
 * @param namespace Optional dev-mode backtest namespace.
 * @param signal Cancellation signal.
 * @returns Paginated items, page metadata, and topic filter options.
 */
export async function fetchAnalyticsItems(params: URLSearchParams, size: number, namespace: string | null, signal?: AbortSignal): Promise<AnalyticsItemList> {
  const query = new URLSearchParams();
  for (const key of ['q', 'source', 'topic', 'from', 'to'] as const) {
    const value = params.get(key);
    if (value) query.set(key, value);
  }
  query.set('page[number]', params.get('page') || '1');
  query.set('page[size]', String(size));
  if (namespace) query.set('namespace', namespace);
  const response = await request<AnalyticsItemRow[]>(`/api/v1/admin/analytics/items?${query}`, { signal });
  if (!response.meta.page) throw new Error('Missing item pagination metadata.');
  const meta = response.meta as typeof response.meta & { topics?: AnalyticsTopicOption[] };
  return { items: response.data, page: meta.page!, topics: meta.topics ?? [] };
}

/**
 * Query paginated items from the dedicated items endpoint in hybrid mode.
 * @param params URL filter parameters.
 * @param size Page size.
 * @returns React Query result for the current item page.
 */
export function useAnalyticsItems(params: URLSearchParams, size: number) {
  const { mode } = usePreferences(), namespace = useActiveNamespace();
  return useQuery({
    queryKey: ['analytics', 'items', 'list', namespace, params.toString(), size],
    enabled: mode === 'hybrid',
    staleTime: 0,
    refetchOnWindowFocus: true,
    queryFn: ({ signal }) => fetchAnalyticsItems(params, size, namespace, signal),
  });
}

/**
 * Query a single item's detail and observation history without loading the full analytics snapshot.
 * @param id Content item identifier from route params.
 * @returns Item detail payload (from demo store in demo mode or backend API in hybrid mode) and query state.
 */
export function useAnalyticsItemDetail(id: string | undefined) {
  const { mode } = usePreferences(), demo = useDemo(), namespace = useActiveNamespace();
  const query = useQuery({
    queryKey: ['analytics', 'items', 'detail', id, namespace],
    enabled: mode === 'hybrid' && Boolean(id),
    staleTime: 0,
    refetchOnWindowFocus: true,
    queryFn: async ({ signal }) => (await request<AnalyticsItemDetail>(
      `/api/v1/admin/analytics/items/${encodeURIComponent(id!)}${namespace ? `?namespace=${encodeURIComponent(namespace)}` : ''}`,
      { signal },
    )).data,
  });
  if (mode === 'demo') {
    const item = demo.items.find(entry => entry.id === id);
    const topic = item?.topic_id ? demo.topics.find(tp => tp.id === item.topic_id) : undefined;
    return { data: item ? { item, topic_name: topic?.name ?? null } : null, query };
  }
  return { data: query.data, query };
}
