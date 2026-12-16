import { useMutation, useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { usePreferences, useDemo } from '../app/context';
import { request } from './client';
import { useAnalyticsNamespace } from './namespace';
import { useBacktestEnabled } from './system-api';
import { updateDemo } from './demo-store';
import type { DataMode, DismissReason, HideReason, Item, ManualAction, Topic, TopicAnalysisRecord, TopicCategory, TopicCategoryOverride, TopicDomain, TopicDomainOverride, Trend, TrendAnalysisRecord, TrendLabelValue } from './contracts';

/** Topics, trend episodes and their evidence items in the UI contract shape. */
export interface AnalyticsData { topics: Topic[]; trends: Trend[]; items: Item[]; updated_at: string | null }

/**
 * Read the Backend snapshot written by the Processing stage (`GET /api/v1/admin/analytics/snapshot`).
 * @param signal Cancellation signal.
 * @param namespace Backtest series to read instead of live data (dev mode only).
 */
export async function fetchAnalytics(signal?: AbortSignal, namespace?: string | null): Promise<AnalyticsData> {
  const query = namespace ? `?namespace=${encodeURIComponent(namespace)}` : '';
  return (await request<AnalyticsData>(`/api/v1/admin/analytics/snapshot${query}`, { signal })).data;
}

/** The namespace the user pages read: the selected backtest series when backtests are enabled, else null (live data). */
export function useActiveNamespace(): string | null {
  const backtest = useBacktestEnabled(), namespace = useAnalyticsNamespace();
  return backtest ? namespace : null;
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
    `/api/v1/admin/analytics/topics/${encodeURIComponent(topicId)}/category`,
    { method: 'PATCH', body: JSON.stringify({ category }) },
  );
  return response.data.category_override;
}

/**
 * Set or clear a human domain override (plan v0.9.1 3.13, ADR-0047); only `domain_override` changes.
 * @param mode Data mode: demo edits the local demo store, hybrid calls the backend.
 * @param topicId Topic to edit.
 * @param domain New domain, or null to follow the LLM again.
 * @returns The stored override, or null when cleared.
 * @throws ApiError when the backend rejects the request.
 */
export async function setTopicDomain(mode: DataMode, topicId: string, domain: TopicDomain | null): Promise<TopicDomainOverride | null> {
  if (mode === 'demo') {
    const override = domain ? { value: domain, updated_at: new Date().toISOString() } : null;
    updateDemo(state => {
      const target = state.topics.find(topic => topic.id === topicId);
      if (target) target.domain_override = override;
    });
    return override;
  }
  const response = await request<{ topic_id: string; domain_override: TopicDomainOverride | null }>(
    `/api/v1/admin/analytics/topics/${encodeURIComponent(topicId)}/domain`,
    { method: 'PATCH', body: JSON.stringify({ domain }) },
  );
  return response.data.domain_override;
}

/**
 * Analytics data for the user pages: synthetic demo data in demo mode, the live snapshot in hybrid mode.
 * `data` is undefined while the live snapshot loads or failed; render `query` with QueryState then.
 */
export function useAnalytics(): { data: AnalyticsData | undefined; query: Pick<UseQueryResult<unknown>, 'isPending' | 'error' | 'refetch'>; live: boolean } {
  const { mode } = usePreferences(), demo = useDemo(), namespace = useActiveNamespace();
  const query = useQuery({ queryKey: ['analytics', 'snapshot', namespace], queryFn: ({ signal }) => fetchAnalytics(signal, namespace), enabled: mode === 'hybrid' });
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
  const { mode } = usePreferences(), client = useQueryClient(), namespace = useActiveNamespace();
  return useMutation({
    onMutate: () => client.cancelQueries({ queryKey: ['analytics'] }),
    mutationFn: ({ topicId, category }: { topicId: string; category: TopicCategory | null }) => setTopicCategory(mode, topicId, category),
    onSuccess: (override, { topicId }) => {
      if (mode === 'hybrid') {
        client.setQueriesData<AnalyticsData>({ queryKey: ['analytics', 'detail'] }, current => current ? { ...current, topics: current.topics.map(topic => topic.id === topicId ? { ...topic, category_override: override } : topic) } : current);
        void client.invalidateQueries({ queryKey: ['analytics'] });
        client.setQueryData<AnalyticsData>(['analytics', 'snapshot', namespace], current =>
          current ? { ...current, topics: current.topics.map(topic => topic.id === topicId ? { ...topic, category_override: override } : topic) } : current);
      }
    },
  });
}

/** Mutation that sets or clears a topic's domain override and patches the cached snapshot in hybrid mode. */
export function useUpdateTopicDomain() {
  const { mode } = usePreferences(), client = useQueryClient(), namespace = useActiveNamespace();
  return useMutation({
    onMutate: () => client.cancelQueries({ queryKey: ['analytics'] }),
    mutationFn: ({ topicId, domain }: { topicId: string; domain: TopicDomain | null }) => setTopicDomain(mode, topicId, domain),
    onSuccess: (override, { topicId }) => {
      if (mode === 'hybrid') {
        client.setQueriesData<AnalyticsData>({ queryKey: ['analytics', 'detail'] }, current => current ? { ...current, topics: current.topics.map(topic => topic.id === topicId ? { ...topic, domain_override: override } : topic) } : current);
        void client.invalidateQueries({ queryKey: ['analytics'] });
        client.setQueryData<AnalyticsData>(['analytics', 'snapshot', namespace], current =>
          current ? { ...current, topics: current.topics.map(topic => topic.id === topicId ? { ...topic, domain_override: override } : topic) } : current);
      }
    },
  });
}

/** Link that downloads every trend label as CSV (live mode only). */
export const trendLabelsCsvUrl = '/api/v1/admin/analytics/trend-labels.csv';

const analyticsExportFilterKeys = ['q', 'source', 'status', 'sort', 'tab', 'activity', 'domain', 'risk', 'sentiment', 'label', 'from', 'to'] as const;

/**
 * Build the download URL for exporting filtered admin topics or trends as CSV or JSON.
 *
 * @param collection Analytics collection (`topics` or `trends`).
 * @param params Current URL filter parameters.
 * @param format Export format (`csv` or `json`).
 * @param namespace Optional active backtest namespace in dev mode.
 * @returns Relative download URL.
 */
export function analyticsExportUrl(
  collection: 'topics' | 'trends',
  params: URLSearchParams,
  format: 'csv' | 'json',
  namespace?: string | null,
): string {
  const query = new URLSearchParams({ format });
  for (const key of analyticsExportFilterKeys) {
    const val = params.get(key)?.trim();
    if (val) query.set(key, val);
  }
  if (namespace) query.set('namespace', namespace);
  return `/api/v1/admin/analytics/${collection}/export?${query.toString()}`;
}

/**
 * One manual action on a topic or trend: the backend request to send in live mode, and the same change applied locally
 * to the cached snapshot (live) or the demo store (demo) so the UI updates without waiting for the next poll.
 */
export type ActionPlan = { id: string; path: string; method: 'POST' | 'PUT'; body?: unknown }
  & ({ collection: 'topics'; patch: (topic: Topic) => Topic } | { collection: 'trends'; patch: (trend: Trend) => Trend });

/**
 * Apply an action's local change to the matching record of a snapshot-like value.
 * @param data Value holding topics and trends (cached snapshot or demo state).
 * @param plan Action whose patch is applied to the record with `plan.id`.
 * @returns A shallow copy with the patched record; other records are kept as they are.
 */
export function applyActionPlan<T extends { topics: Topic[]; trends: Trend[] }>(data: T, plan: ActionPlan): T {
  if (plan.collection === 'topics') return { ...data, topics: data.topics.map(topic => topic.id === plan.id ? plan.patch(topic) : topic) };
  return { ...data, trends: data.trends.map(trend => trend.id === plan.id ? plan.patch(trend) : trend) };
}

const analyticsPath = (collection: 'topics' | 'trends', id: string, action: string) => `/api/v1/admin/analytics/${collection}/${encodeURIComponent(id)}/${action}`;

/**
 * Hide a topic from the Event/General/Noise lists.
 * @param topicId Topic identifier.
 * @param input Reason and optional free-text note.
 */
export function hideTopicAction(topicId: string, input: { reason: HideReason; note?: string }): ActionPlan {
  const note = input.note?.trim() || '', at = new Date().toISOString();
  return { collection: 'topics', id: topicId, path: analyticsPath('topics', topicId, 'hide'), method: 'POST', body: note ? { reason: input.reason, note } : { reason: input.reason },
    patch: topic => ({ ...topic, hidden: { reason: input.reason, note, at } }) };
}

/** Bring a hidden topic back to its category tab. @param topicId Topic identifier. */
export function unhideTopicAction(topicId: string): ActionPlan {
  return { collection: 'topics', id: topicId, path: analyticsPath('topics', topicId, 'unhide'), method: 'POST', patch: topic => ({ ...topic, hidden: null }) };
}

/**
 * Dismiss a trend by hand; its status becomes DISMISSED and the previous status is kept for restore.
 * @param trendId Trend identifier.
 * @param input Reason and optional free-text note.
 */
export function dismissTrendAction(trendId: string, input: { reason: DismissReason; note?: string }): ActionPlan {
  const note = input.note?.trim() || '', at = new Date().toISOString();
  return { collection: 'trends', id: trendId, path: analyticsPath('trends', trendId, 'dismiss'), method: 'POST', body: note ? { reason: input.reason, note } : { reason: input.reason },
    patch: trend => ({ ...trend, status: 'DISMISSED', dismissed_by: 'USER', dismissal: { reason: input.reason, note, at, status_before: trend.status } }) };
}

/** Undo a user dismissal, returning the trend to the status it had before. @param trendId Trend identifier. */
export function restoreTrendAction(trendId: string): ActionPlan {
  return { collection: 'trends', id: trendId, path: analyticsPath('trends', trendId, 'restore'), method: 'POST',
    patch: trend => ({ ...trend, status: trend.dismissal?.status_before ?? trend.status, dismissed_by: null, dismissal: null }) };
}

/**
 * Set or clear the ground-truth label of a trend.
 * @param trendId Trend identifier.
 * @param value `CONFIRMED`, `FALSE_ALARM`, or null to clear the label.
 * @param note Optional free-text note.
 */
export function labelTrendAction(trendId: string, value: TrendLabelValue | null, note?: string): ActionPlan {
  const text = note?.trim() || '', at = new Date().toISOString();
  return { collection: 'trends', id: trendId, path: analyticsPath('trends', trendId, 'label'), method: 'PUT', body: text ? { value, note: text } : { value },
    patch: trend => ({ ...trend, label: value ? { value, note: text, at } : null }) };
}

/**
 * Set (or clear with null) the user-written topic name or trend title; generated names stay stored.
 * @param collection Topics or trends.
 * @param id Record identifier.
 * @param value New name, or null to use the generated one again.
 */
export function renameAction(collection: 'topics' | 'trends', id: string, value: string | null): ActionPlan {
  const text = value?.trim() || null;
  if (collection === 'topics') return { collection, id, path: analyticsPath('topics', id, 'name'), method: 'PUT', body: { name: text }, patch: topic => ({ ...topic, name_override: text }) };
  return { collection, id, path: analyticsPath('trends', id, 'title'), method: 'PUT', body: { title: text }, patch: trend => ({ ...trend, title_override: text }) };
}

/**
 * Ask the next run to analyze the topic or trend again with the LLM, skipping the reuse check.
 * @param collection Topics or trends.
 * @param id Record identifier.
 */
export function reanalyzeAction(collection: 'topics' | 'trends', id: string): ActionPlan {
  const at = new Date().toISOString();
  return { collection, id, path: analyticsPath(collection, id, 'reanalyze'), method: 'POST', patch: (record: Topic & Trend) => ({ ...record, reanalyze_requested_at: at }) } as unknown as ActionPlan;
}

/**
 * Run a manual action: demo mode changes the demo store, hybrid mode sends the request to the backend.
 * @param mode Active data mode.
 * @param plan Action to perform.
 * @throws ApiError when the backend rejects the action.
 */
export async function performAction(mode: DataMode, plan: ActionPlan): Promise<void> {
  if (mode === 'demo') {
    updateDemo(state => { const next = applyActionPlan(state, plan); state.topics = next.topics; state.trends = next.trends; });
    return;
  }
  await request<unknown>(plan.path, { method: plan.method, ...(plan.body === undefined ? {} : { body: JSON.stringify(plan.body) }) });
}

/**
 * React Query mutation for manual topic/trend actions. On success the cached live snapshot is patched immediately
 * and the subject's action history is refetched.
 */
export function useAnalyticsAction() {
  const { mode } = usePreferences(), client = useQueryClient(), namespace = useActiveNamespace();
  return useMutation({
    onMutate: () => client.cancelQueries({ queryKey: ['analytics'] }),
    mutationFn: (plan: ActionPlan) => performAction(mode, plan),
    onSuccess: (_, plan) => {
      if (mode !== 'hybrid') return;
      void client.invalidateQueries({ queryKey: ['analytics'] });
      client.setQueriesData<AnalyticsData>({ queryKey: ['analytics', 'detail'] }, current => current ? applyActionPlan(current, plan) : current);
      client.setQueryData<AnalyticsData>(['analytics', 'snapshot', namespace], current => current ? applyActionPlan(current, plan) : current);
      void client.invalidateQueries({ queryKey: ['analytics', 'actions', plan.id] });
    },
  });
}

/**
 * Manual action history of one topic or trend, newest first (`GET /api/v1/admin/analytics/actions`).
 * @param signal Cancellation signal.
 * @param subjectId Topic or trend identifier.
 */
export async function fetchActions(subjectId: string, signal?: AbortSignal): Promise<ManualAction[]> {
  return (await request<ManualAction[]>(`/api/v1/admin/analytics/actions?subject_id=${encodeURIComponent(subjectId)}`, { signal })).data;
}

/**
 * LLM analysis history of one topic, oldest first (`GET /api/v1/admin/analytics/topics/:id/analyses`).
 * @param topicId Topic identifier.
 * @param signal Cancellation signal.
 */
export async function fetchTopicAnalyses(topicId: string, signal?: AbortSignal): Promise<TopicAnalysisRecord[]> {
  return (await request<TopicAnalysisRecord[]>(`/api/v1/admin/analytics/topics/${encodeURIComponent(topicId)}/analyses`, { signal })).data;
}

/** Analysis history of a topic; hybrid mode only because demo data has no history. @param topicId Topic identifier. */
export function useTopicAnalyses(topicId: string) {
  const { mode } = usePreferences();
  return useQuery({ queryKey: ['analytics', 'topic-analyses', topicId], queryFn: ({ signal }) => fetchTopicAnalyses(topicId, signal), enabled: mode === 'hybrid' });
}

/**
 * LLM analysis history of one trend, oldest first (`GET /api/v1/admin/analytics/trends/:id/analyses`).
 * @param trendId Trend identifier.
 * @param signal Cancellation signal.
 */
export async function fetchTrendAnalyses(trendId: string, signal?: AbortSignal): Promise<TrendAnalysisRecord[]> {
  return (await request<TrendAnalysisRecord[]>(`/api/v1/admin/analytics/trends/${encodeURIComponent(trendId)}/analyses`, { signal })).data;
}

/** Analysis history of a trend; hybrid mode only because demo data has no history. @param trendId Trend identifier. */
export function useTrendAnalyses(trendId: string) {
  const { mode } = usePreferences();
  return useQuery({ queryKey: ['analytics', 'trend-analyses', trendId], queryFn: ({ signal }) => fetchTrendAnalyses(trendId, signal), enabled: mode === 'hybrid' });
}

/** Action history of a subject; only queried in hybrid mode because demo actions are not logged. @param subjectId Topic or trend identifier. */
export function useActions(subjectId: string) {
  const { mode } = usePreferences();
  return useQuery({ queryKey: ['analytics', 'actions', subjectId], queryFn: ({ signal }) => fetchActions(subjectId, signal), enabled: mode === 'hybrid' });
}
