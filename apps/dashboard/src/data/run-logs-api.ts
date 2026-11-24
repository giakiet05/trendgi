import { ApiError, queryString, request } from './client';
import { demoSnapshot } from './demo-store';
import type { DataMode, LogLevel, PipelineRun, RunLogEntry, RunLogPage, RunLogQuery, ScraperRun } from './contracts';

/** RunLogsApi reads the stored log lines of one run, oldest first, after a cursor. */
export interface RunLogsApi {
  pipeline(runId: string, query: RunLogQuery, signal?: AbortSignal): Promise<RunLogPage>;
  scraper(runId: string, query: RunLogQuery, signal?: AbortSignal): Promise<RunLogPage>;
}

/** Turn a log query into the endpoint's query string. */
function logQuery(query: RunLogQuery): string {
  return queryString({ after: query.after, step: query.step, target: query.target, level: query.level, limit: query.limit });
}

const live: RunLogsApi = {
  pipeline: async (runId, query, signal) => (await request<RunLogPage>(`/api/v1/admin/pipeline/runs/${encodeURIComponent(runId)}/logs?${logQuery(query)}`, { signal })).data,
  scraper: async (runId, query, signal) => (await request<RunLogPage>(`/api/v1/admin/scrapers/runs/${encodeURIComponent(runId)}/logs?${logQuery(query)}`, { signal })).data,
};

const levelRank: Record<LogLevel, number> = { DEBUG: 10, INFO: 20, WARNING: 30, ERROR: 40, CRITICAL: 50 };

/** Apply the server's cursor, step, target, level and limit rules to synthetic lines. */
export function pageOf(lines: RunLogEntry[], query: RunLogQuery): RunLogPage {
  const start = query.after ? lines.findIndex(line => line.id === query.after) + 1 : 0;
  const items = lines.slice(start).filter(line => (!query.step || line.step === query.step) && (!query.target || line.target === query.target)
    && (!query.level || levelRank[line.level] >= levelRank[query.level])).slice(0, query.limit ?? 500);
  return { items, next: items.at(-1)?.id ?? query.after ?? '' };
}

/** Synthesize the lines a demo pipeline run would have stored: start, progress, outcome per attempt. */
export function demoPipelineLines(run: PipelineRun): RunLogEntry[] {
  const lines: RunLogEntry[] = [];
  const add = (step: string, attempt: number, at: string, level: LogLevel, message: string, fields?: Record<string, unknown>, exception: string | null = null) =>
    lines.push({ id: `${run.id}-${String(lines.length + 1).padStart(6, '0')}`, run_id: run.id, kind: 'PIPELINE', step, attempt, at, level, logger: 'trend_processor.worker', message, fields, exception });
  for (const step of run.stages.flatMap(stage => stage.steps)) for (const attempt of step.attempts) {
    if (!attempt.started_at) continue;
    add(step.name, attempt.number, attempt.started_at, 'INFO', 'job started');
    const counts = attempt.counts ?? attempt.progress;
    if (counts) add(step.name, attempt.number, attempt.finished_at ?? attempt.started_at, 'INFO', 'progress', { counts });
    if (attempt.status === 'COMPLETED') add(step.name, attempt.number, attempt.finished_at ?? attempt.started_at, 'INFO', 'job completed', { counts: attempt.counts });
    if (attempt.status === 'FAILED' && attempt.error) add(step.name, attempt.number, attempt.finished_at ?? attempt.started_at, 'ERROR', 'job failed', { reason: attempt.error.code },
      `Traceback (most recent call last):\n  File "trend_processor/steps/${step.name.toLowerCase()}.py", in __call__\nStepError: ${attempt.error.message}`);
    if (attempt.status === 'CANCELLED') add(step.name, attempt.number, attempt.finished_at ?? attempt.started_at, 'WARNING', 'job stopped', { reason: 'CANCELLED' });
  }
  return lines;
}

/** Synthesize per-target lines for a demo scraper run from its counters. */
export function demoScraperLines(run: ScraperRun): RunLogEntry[] {
  if (!run.started_at) return [];
  const lines: RunLogEntry[] = [];
  const add = (level: LogLevel, message: string, target?: string, fields?: Record<string, unknown>) =>
    lines.push({ id: `${run.id}-${String(lines.length + 1).padStart(6, '0')}`, run_id: run.id, kind: 'SCRAPER', target, at: run.started_at!, level, logger: `scraper.${run.source}`, message,
      fields: { ...(target ? { target_id: target } : {}), ...fields }, exception: null });
  add('INFO', 'poll_state_changed', undefined, { state: 'RUNNING' });
  const requested = run.counts.targets_requested, failed = run.counts.targets_failed;
  for (let index = 0; index < requested; index++) {
    const target = `demo-target-${index + 1}`;
    if (index < failed) add('WARNING', 'target_failed', target, { error_code: 'TARGET_UNAVAILABLE' });
    else add('INFO', 'target_completed', target, { item_count: Math.round(run.counts.items_published / Math.max(requested - failed, 1)) });
  }
  if (run.status === 'FAILED' && run.error) add('ERROR', 'poll_failed', undefined, { error_code: run.error.code });
  return lines;
}

/** Require a demo record with the live API's not-found code. */
function found<T>(value: T | undefined, code: string): T { if (value === undefined) throw new ApiError(code, 'Record not found.', [], undefined, 404); return value; }

const demo: RunLogsApi = {
  pipeline: async (runId, query) => pageOf(demoPipelineLines(found(demoSnapshot().pipelineRuns.find(run => run.id === runId), 'PIPELINE_RUN_NOT_FOUND')), query),
  scraper: async (runId, query) => pageOf(demoScraperLines(found(demoSnapshot().runs.find(run => run.id === runId), 'SCRAPER_RUN_NOT_FOUND')), query),
};

/** Select live or synthetic run logs; failures never fall back to demo. */
export function runLogsApi(mode: DataMode): RunLogsApi { return mode === 'demo' ? demo : live; }
