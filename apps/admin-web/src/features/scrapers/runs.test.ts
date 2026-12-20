import { describe, expect, it } from 'vitest';
import type { ScraperRun } from '../../data/contracts';
import { runElapsed } from './runs';

/** Build a minimal ScraperRun fixture for duration formatting tests. */
function makeRun(overrides: Partial<ScraperRun>): ScraperRun {
  return {
    id: '01a29100-0000-7000-8000-000000000001',
    command_id: '01a29100-0000-7000-8000-000000000002',
    scraper_poll_id: '01a29100-0000-7000-8000-000000000003',
    source: 'threads',
    trigger: 'MANUAL',
    status: 'RUNNING',
    health_status: null,
    config_revision: 1,
    requested_at: '2026-12-20T04:00:00Z',
    started_at: '2026-12-20T04:00:00Z',
    finished_at: null,
    paused_at: null,
    paused_duration_ms: 0,
    counts: { targets_requested: 10, targets_failed: 0, items_published: 5 },
    error: null,
    ...overrides,
  };
}

describe('runElapsed', () => {
  it('freezes duration at paused_at while PAUSED regardless of current clock', () => {
    const run = makeRun({
      status: 'PAUSED',
      started_at: '2026-12-20T04:00:00Z',
      paused_at: '2026-12-20T04:01:30Z',
      paused_duration_ms: 10_000,
    });
    const early = Date.parse('2026-12-20T04:02:00Z');
    const muchLater = Date.parse('2026-12-20T05:00:00Z');
    // 90s elapsed before pause minus 10s previous pause = 80s (1 min 20 s).
    expect(runElapsed(run, early)).toBe('1 min 20 s');
    expect(runElapsed(run, muchLater)).toBe('1 min 20 s');
  });

  it('subtracts accumulated paused_duration_ms when RUNNING or COMPLETED', () => {
    const running = makeRun({
      status: 'RUNNING',
      started_at: '2026-12-20T04:00:00Z',
      paused_duration_ms: 30_000,
    });
    expect(runElapsed(running, Date.parse('2026-12-20T04:01:00Z'))).toBe('30 s');

    const completed = makeRun({
      status: 'COMPLETED',
      started_at: '2026-12-20T04:00:00Z',
      finished_at: '2026-12-20T04:02:00Z',
      paused_duration_ms: 45_000,
    });
    expect(runElapsed(completed)).toBe('1 min 15 s');
  });
});
