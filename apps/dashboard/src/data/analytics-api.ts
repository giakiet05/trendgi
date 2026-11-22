import { useMutation, useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { usePreferences, useDemo } from '../app/context';
import { useVisible } from '../lib/hooks';
import { request } from './client';
import { updateDemo } from './demo-store';
import type { DataMode, Item, Topic, TopicCategory, TopicCategoryOverride, Trend } from './contracts';

/** Topics, trend episodes and their evidence items in the UI contract shape. */
export interface AnalyticsData { topics: Topic[]; trends: Trend[]; items: Item[]; updated_at: string | null }

/** Read the Backend snapshot written by the Processing stage (`GET /api/v1/analytics/snapshot`). */
export async function fetchAnalytics(signal?: AbortSignal): Promise<AnalyticsData> {
  return (await request<AnalyticsData>('/api/v1/analytics/snapshot', { signal })).data;
}

/**
 * Persist or clear a human review category override for one topic.
 * @param mode Active dashboard data mode (`demo` updates localStorage; `hybrid` calls the backend API).
 * @param topicId Topic identifier.
 * @param category Target bucket (`EVENT`, `GENERAL`, `NOISE`), or `null` to revert to the LLM decision.
 * @returns Stored override record, or `null` when cleared.
 */
export async function setTopicCategory(mode: DataMode, topicId: string, category: TopicCategory | null): Promise<TopicCategoryOverride | null> {
  if (mode === 'demo') {
    const override = category ? { value: category, updated_at: new Date().toISOString() } : null;
    updateDemo(state => {
      const target = state.topics.find(topic => topic.id === topicId);
      if (target) target.category_override = override;
    });
    return override;
  }
  const response = await request<{ topic_id: string; category_override: TopicCategoryOverride | null }>(
    `/api/v1/analytics/topics/${encodeURIComponent(topicId)}/category`,
    { method: 'PATCH', body: JSON.stringify({ category }) },
  );
  return response.data.category_override;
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

/**
 * React Query mutation for human review overrides on a topic's category (`EVENT` / `GENERAL` / `NOISE` / reset).
 * Updates the cached live snapshot immediately on success so the topic moves tabs without waiting for polling.
 */
export function useUpdateTopicCategory() {
  const { mode } = usePreferences(), client = useQueryClient();
  return useMutation({
    mutationFn: ({ topicId, category }: { topicId: string; category: TopicCategory | null }) => setTopicCategory(mode, topicId, category),
    onSuccess: (override, { topicId }) => {
      if (mode === 'hybrid') {
        client.setQueryData<AnalyticsData>(['analytics', 'snapshot'], current =>
          current ? { ...current, topics: current.topics.map(topic => topic.id === topicId ? { ...topic, category_override: override } : topic) } : current);
      }
    },
  });
}
