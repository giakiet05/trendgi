import type { WorkedTime } from '../lib/format';
import { request } from './client';
import { demoSnapshot } from './demo-store';
import type { DataMode, Source } from './contracts';

/** Posts scrapers published in rolling windows, by the start time of their runs. */
export interface OverviewPosts { last_24h: number; previous_24h: number; last_7d: number }
/** Posts one source published on one local day (UTC+7, `YYYY-MM-DD`). */
export interface DayPosts { day: string; source: Source; posts: number }
/** One scraper or processing run as the overview shows it. */
export interface OverviewRun extends WorkedTime {
  type: 'scraper' | 'pipeline'; id: string; source?: Source; kind?: string; trigger: string; status: string; health?: string | null;
  requested_at: string; started_at: string | null; finished_at: string | null; posts?: number; failed_step?: string;
  error: { code: string; message: string } | null;
}
/** Response of `GET /api/v1/admin/overview` (plan v0.6 round 3). */
export interface Overview { posts: OverviewPosts; posts_per_day: DayPosts[]; runs: OverviewRun[]; generated_at: string }

const HOUR = 3_600_000;

/** Local day (UTC+7) of an instant, as `YYYY-MM-DD`. */
export function localDay(at: number): string {
  return new Date(at + 7 * HOUR).toISOString().slice(0, 10);
}

/**
 * Build the overview from synthetic demo data with the server's rules: posts by run start, runs of the
 * last 24 hours or still active plus the newest few, newest first.
 *
 * @param now Current time in milliseconds.
 * @returns Overview of the demo store.
 */
export function demoOverview(now = Date.now()): Overview {
  const state = demoSnapshot();
  const posts: OverviewPosts = { last_24h: 0, previous_24h: 0, last_7d: 0 };
  const perDay = new Map<string, number>();
  for (const run of state.runs) {
    if (!run.started_at) continue;
    const started = Date.parse(run.started_at), age = now - started, items = run.counts.items_published;
    if (age > 14 * 24 * HOUR) continue;
    if (age < 24 * HOUR) posts.last_24h += items; else if (age < 48 * HOUR) posts.previous_24h += items;
    if (age < 7 * 24 * HOUR) posts.last_7d += items;
    const key = `${localDay(started)}|${run.source}`;
    perDay.set(key, (perDay.get(key) ?? 0) + items);
  }
  const posts_per_day = [...perDay].map(([key, count]) => { const [day, source] = key.split('|'); return { day, source: source as Source, posts: count }; })
    .sort((a, b) => a.day.localeCompare(b.day) || a.source.localeCompare(b.source));
  const recent = (requested: string, status: string) => now - Date.parse(requested) < 24 * HOUR || ['QUEUED', 'RUNNING', 'PAUSED', 'CANCEL_REQUESTED'].includes(status);
  const scrapers: OverviewRun[] = state.runs.map(run => ({ type: 'scraper', id: run.id, source: run.source, trigger: run.trigger, status: run.status, health: run.health_status,
    requested_at: run.requested_at, started_at: run.started_at, finished_at: run.finished_at, posts: run.counts.items_published, error: run.error }));
  const pipelines: OverviewRun[] = state.pipelineRuns.map(run => ({ type: 'pipeline', id: run.id, kind: run.kind, trigger: run.trigger, status: run.status,
    requested_at: run.requested_at, started_at: run.started_at, finished_at: run.finished_at, worked_ms: run.worked_ms, working_since: run.working_since, error: run.error,
    failed_step: run.stages.flatMap(stage => stage.steps).find(step => ['FAILED', 'UNKNOWN', 'CANCELLED'].includes(step.status))?.name }));
  const pick = (runs: OverviewRun[]) => { const newest = [...runs].sort((a, b) => b.requested_at.localeCompare(a.requested_at));
    return [...newest.filter(run => recent(run.requested_at, run.status)), ...newest.slice(0, 8)]; };
  const seen = new Set<string>();
  const runs = [...pick(scrapers), ...pick(pipelines)].filter(run => !seen.has(run.id) && seen.add(run.id)).sort((a, b) => b.requested_at.localeCompare(a.requested_at));
  return { posts, posts_per_day, runs, generated_at: new Date(now).toISOString() };
}

/**
 * Read the operations overview: from the server in live mode, computed from the demo store otherwise.
 *
 * @param mode Dashboard data mode.
 * @param signal Abort signal of the query.
 * @returns The overview.
 */
export async function fetchOverview(mode: DataMode, signal?: AbortSignal): Promise<Overview> {
  if (mode === 'demo') return demoOverview();
  return (await request<Overview>('/api/v1/admin/overview', { signal })).data;
}
