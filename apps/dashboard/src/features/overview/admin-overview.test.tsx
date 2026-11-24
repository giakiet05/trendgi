import { describe, expect, it } from 'vitest';
import type { Overview, OverviewRun } from '../../data/overview-api';
import { localDay } from '../../data/overview-api';
import type { PipelineSummary, ScraperSummary } from '../../data/contracts';
import { issuesOf } from './admin-overview';

const now = Date.parse('2026-11-24T10:00:00Z');
const run = (patch: Partial<OverviewRun>): OverviewRun => ({ type: 'scraper', id: 'run-0000aaaa', source: 'news', trigger: 'SCHEDULED', status: 'COMPLETED', health: 'HEALTHY',
  requested_at: '2026-11-24T08:00:00Z', started_at: '2026-11-24T08:00:00Z', finished_at: '2026-11-24T08:05:00Z', posts: 5, error: null, ...patch });
const overview = (runs: OverviewRun[]): Overview => ({ posts: { last_24h: 0, previous_24h: 0, last_7d: 0 }, posts_per_day: [], runs, generated_at: '2026-11-24T10:00:00Z' });

describe('needs attention', () => {
  it('lists failed and degraded runs of the last 24 hours with what their codes mean', () => {
    const issues = issuesOf(overview([
      run({ id: 'p-00000001', type: 'pipeline', kind: 'INGEST', source: undefined, status: 'FAILED', failed_step: 'EMBED_DOCUMENTS', error: { code: 'STEP_FAILED', message: 'modal' } }),
      run({ id: 's-00000002', source: 'tiktok', health: 'DEGRADED' }),
      run({ id: 's-00000003', status: 'FAILED', requested_at: '2026-11-22T08:00:00Z', error: { code: 'X', message: 'old' } }),
      run({ id: 's-00000004' }),
    ]), [], undefined, now);
    expect(issues.map(issue => issue.key)).toEqual(['p-00000001', 's-00000002']);
    expect(issues[0].title).toBe('Ingest run 00000001 failed at Embed documents');
    expect(issues[0].to).toBe('/admin/processing/runs/p-00000001?step=EMBED_DOCUMENTS');
    expect(issues[1].tone).toBe('amber');
  });

  it('adds unreachable services and events that expired before ingest', () => {
    const summaries = [{ source: 'threads', service_status: 'UNREACHABLE' } as ScraperSummary];
    const pipeline = { backlog: { available: true, pending: 0, expired: 12, partitions: [] } } as unknown as PipelineSummary;
    expect(issuesOf(overview([]), summaries, pipeline, now).map(issue => issue.key)).toEqual(['service-threads', 'expired']);
    expect(issuesOf(overview([]), [], undefined, now)).toEqual([]);
  });

  it('names local days in UTC+7', () => {
    expect(localDay(Date.parse('2026-11-23T18:00:00Z'))).toBe('2026-11-24');
    expect(localDay(Date.parse('2026-11-23T16:59:00Z'))).toBe('2026-11-23');
  });
});
