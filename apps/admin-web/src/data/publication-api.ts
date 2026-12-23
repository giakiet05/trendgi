import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { usePreferences } from '../app/context';
import { useActiveNamespace } from './analytics-api';
import { request } from './client';

/** Admin decision stored on a topic (`internal/publication.Publication`). */
export type PublicationMode = 'AUTO' | 'APPROVED' | 'HIDDEN';
/** Where a topic ends up on the public site. */
export type PublicationPlacement = 'RANKED' | 'ARCHIVE_ONLY' | 'PENDING' | 'HIDDEN';
/** Admin tables of the Public site page. */
export type PublicationView = 'pending' | 'live' | 'hidden';
/** Admin actions on one topic. */
export type PublicationAction = 'approve' | 'hide' | 'restore' | 'pin' | 'unpin';

/** Stored admin decision. */
export interface Publication { mode: PublicationMode; pinned: boolean; hidden_reason: string | null; by: string; at: string }

/** One topic in the admin Public site tables (`internal/publication.AdminTopicRow`). */
export interface PublicationRow {
  id: string; short_id: string; slug: string; name: string; domain: string | null;
  decision: { placement: PublicationPlacement; reason: string }; publication: Publication | null;
  rank: number | null; previous_rank: number | null; items: number; sources: Record<string, number>;
  open_trend: { id: string; status: string; risk: string | null } | null;
  development: string | null; summary: string | null; last_seen_at: string;
  trend: { status: string; number: number; started_at: string } | null;
}

/** Counts for the stat tiles and the sidebar badge. */
export interface PublicationSummary {
  live: number; auto: number; approved: number; pinned: number; pending: number; oldest_pending_since: string | null;
  hidden_by_admin: number; archive: number; evaluated_at: string | null;
}

/** Rules that decide AUTO topics. */
export interface PublicationRules { high_risk: 'PUBLISH' | 'QUEUE' | 'HIDE'; archive_enabled: boolean; channel_name_min_followers: number; updated_at?: string }

/** User feedback category and review status from the public site. */
export type FeedbackCategory = 'SUGGESTION' | 'BUG' | 'CONTENT' | 'OTHER';
export type FeedbackStatus = 'NEW' | 'RESOLVED' | 'ARCHIVED';

/** One public feedback item managed in the admin Public site Feedback tab. */
export interface FeedbackItem {
  id: string;
  category: FeedbackCategory;
  message: string;
  page_path: string;
  status: FeedbackStatus;
  created_at: string;
  resolved_at?: string;
  resolved_by?: string;
}

/** Feedback list response with per-status summary counts. */
export interface FeedbackListResponse {
  items: FeedbackItem[];
  total: number;
  new_count: number;
  resolved_count: number;
}

/** One Vietnam calendar day's recorded pageviews on Trend Gì. */
export interface DailyTrafficRow {
  date: string;
  month: string;
  views: number;
}

/** Aggregated recorded pageviews for one Vietnam calendar month on Trend Gì. */
export interface MonthlyTrafficRow {
  month: string;
  views: number;
  days: number;
}

/** Live online visitors plus daily and monthly traffic breakdown for the admin dashboard. */
export interface AdminTrafficReport {
  online: number;
  today_views: number;
  month_views: number;
  total_views: number;
  daily: DailyTrafficRow[];
  monthly: MonthlyTrafficRow[];
}

const base = '/api/v1/admin/publication';

function nsQuery(namespace?: string | null, prefix: '?' | '&' = '?'): string {
  return namespace ? `${prefix}namespace=${encodeURIComponent(namespace)}` : '';
}

/** Read one admin table. */
export async function fetchPublicationTopics(view: PublicationView, namespace?: string | null, signal?: AbortSignal): Promise<PublicationRow[]> {
  return (await request<PublicationRow[]>(`${base}/topics?view=${view}${nsQuery(namespace, '&')}`, { signal })).data;
}

/** Build the authenticated download URL for exporting publication topics in CSV or JSON format. */
export function publicationExportUrl(view: PublicationView | 'all', format: 'csv' | 'json', namespace?: string | null): string {
  return `${base}/export/topics?view=${encodeURIComponent(view)}&format=${format}${nsQuery(namespace, '&')}`;
}

/** Read one topic's publication row. */
export async function fetchPublicationTopic(topicId: string, namespace?: string | null, signal?: AbortSignal): Promise<PublicationRow> {
  return (await request<PublicationRow>(`${base}/topics/${encodeURIComponent(topicId)}${nsQuery(namespace)}`, { signal })).data;
}

/** Read the stat tile counts. */
export async function fetchPublicationSummary(namespace?: string | null, signal?: AbortSignal): Promise<PublicationSummary> {
  return (await request<PublicationSummary>(`${base}/summary${nsQuery(namespace)}`, { signal })).data;
}

/** Read the publishing rules. */
export async function fetchPublicationRules(signal?: AbortSignal): Promise<PublicationRules> {
  return (await request<PublicationRules>(`${base}/rules`, { signal })).data;
}

/** Save the publishing rules; the server validates ranges. */
export async function savePublicationRules(rules: PublicationRules): Promise<PublicationRules> {
  return (await request<PublicationRules>(`${base}/rules`, { method: 'PUT', body: JSON.stringify(rules) })).data;
}

/**
 * Apply one admin action to a topic.
 * @param reason Required for `hide`, ignored otherwise.
 * @returns The topic's updated row.
 */
export async function applyPublicationAction(topicId: string, action: PublicationAction, reason?: string, namespace?: string | null): Promise<PublicationRow> {
  return (await request<PublicationRow>(`${base}/topics/${encodeURIComponent(topicId)}/${action}${nsQuery(namespace)}`, {
    method: 'POST', body: action === 'hide' ? JSON.stringify({ reason }) : undefined,
  })).data;
}

/** Whether publication data is available: it lives on the server only, so demo mode has none. */
export function usePublicationLive(): boolean {
  return usePreferences().mode !== 'demo';
}

/** Stat tile and sidebar counts, refreshed every minute like the server cache. */
export function usePublicationSummary() {
  const live = usePublicationLive(), namespace = useActiveNamespace();
  return useQuery({ queryKey: ['publication', 'summary', namespace], queryFn: ({ signal }) => fetchPublicationSummary(namespace, signal), enabled: live, refetchInterval: 60_000 });
}

/** Admin action mutation that refreshes every publication query afterwards. */
export function usePublicationAction() {
  const client = useQueryClient(), namespace = useActiveNamespace();
  return useMutation({
    mutationFn: ({ topicId, action, reason }: { topicId: string; action: PublicationAction; reason?: string }) => applyPublicationAction(topicId, action, reason, namespace),
    onSettled: () => { void client.invalidateQueries({ queryKey: ['publication'] }); },
  });
}

/** List public user feedback items, optionally filtered by status. */
export async function fetchPublicationFeedback(status?: FeedbackStatus | '', signal?: AbortSignal): Promise<FeedbackListResponse> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : '';
  return (await request<FeedbackListResponse>(`${base}/feedback${qs}`, { signal })).data;
}

/** Update the review status of one public feedback item. */
export async function updatePublicationFeedbackStatus(id: string, status: FeedbackStatus): Promise<FeedbackItem> {
  return (await request<FeedbackItem>(`${base}/feedback/${encodeURIComponent(id)}/status`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  })).data;
}

/** Read live online visitors and daily/monthly pageview history for the public site. */
export async function fetchPublicationTraffic(signal?: AbortSignal): Promise<AdminTrafficReport> {
  return (await request<AdminTrafficReport>(`${base}/traffic`, { signal })).data;
}
