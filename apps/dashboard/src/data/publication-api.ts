import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { usePreferences } from '../app/context';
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
  id: string; short_id: string; slug: string; name: string; domain: string | null; category: string;
  decision: { placement: PublicationPlacement; reason: string }; publication: Publication | null;
  rank: number | null; previous_rank: number | null; items: number; sources: Record<string, number>;
  open_trend: { id: string; status: string; risk: string | null } | null;
  development: string | null; summary: string | null; last_seen_at: string;
  trend: { status: string; wave: number } | null;
}

/** Counts for the stat tiles and the sidebar badge. */
export interface PublicationSummary {
  live: number; auto: number; approved: number; pinned: number; pending: number; oldest_pending_since: string | null;
  hidden_by_admin: number; archive: number; evaluated_at: string | null;
}

/** Rules that decide AUTO topics. */
export interface PublicationRules { min_items: number; high_risk: 'QUEUE' | 'HIDE'; archive_enabled: boolean; channel_name_min_followers: number; updated_at?: string }

const base = '/api/v1/admin/publication';

/** Read one admin table. */
export async function fetchPublicationTopics(view: PublicationView, signal?: AbortSignal): Promise<PublicationRow[]> {
  return (await request<PublicationRow[]>(`${base}/topics?view=${view}`, { signal })).data;
}

/** Read one topic's publication row. */
export async function fetchPublicationTopic(topicId: string, signal?: AbortSignal): Promise<PublicationRow> {
  return (await request<PublicationRow>(`${base}/topics/${encodeURIComponent(topicId)}`, { signal })).data;
}

/** Read the stat tile counts. */
export async function fetchPublicationSummary(signal?: AbortSignal): Promise<PublicationSummary> {
  return (await request<PublicationSummary>(`${base}/summary`, { signal })).data;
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
export async function applyPublicationAction(topicId: string, action: PublicationAction, reason?: string): Promise<PublicationRow> {
  return (await request<PublicationRow>(`${base}/topics/${encodeURIComponent(topicId)}/${action}`, {
    method: 'POST', body: action === 'hide' ? JSON.stringify({ reason }) : undefined,
  })).data;
}

/** Whether publication data is available: it lives on the server only, so demo mode has none. */
export function usePublicationLive(): boolean {
  return usePreferences().mode !== 'demo';
}

/** Stat tile and sidebar counts, refreshed every minute like the server cache. */
export function usePublicationSummary() {
  const live = usePublicationLive();
  return useQuery({ queryKey: ['publication', 'summary'], queryFn: ({ signal }) => fetchPublicationSummary(signal), enabled: live, refetchInterval: 60_000 });
}

/** Admin action mutation that refreshes every publication query afterwards. */
export function usePublicationAction() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ topicId, action, reason }: { topicId: string; action: PublicationAction; reason?: string }) => applyPublicationAction(topicId, action, reason),
    onSettled: () => { void client.invalidateQueries({ queryKey: ['publication'] }); },
  });
}
