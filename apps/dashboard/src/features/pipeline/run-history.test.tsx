import { describe, expect, it } from 'vitest';
import type { AnalyticsReset, PipelineRun } from '../../data/contracts';
import { withResets } from './pages';

const run = (id: string, requested: string) => ({ id, requested_at: requested }) as PipelineRun;
const reset = (id: string, at: string): AnalyticsReset => ({ id, at, include_backtests: false, deleted: {} });
const order = (rows: ReturnType<typeof withResets>) => rows.map(row => ('reset' in row ? `reset:${row.reset.id}` : row.run.id));

describe('reset markers in the run history', () => {
  const runs = [run('r3', '2026-11-24T10:00:00Z'), run('r2', '2026-11-24T08:00:00Z'), run('r1', '2026-11-24T06:00:00Z')];

  it('places each reset right above the first run requested before it', () => {
    expect(order(withResets(runs, [reset('a', '2026-11-24T07:00:00Z'), reset('b', '2026-11-24T09:00:00Z')], true)))
      .toEqual(['r3', 'reset:b', 'r2', 'reset:a', 'r1']);
  });

  it('shows resets newer than every run on the first page only, and leaves older ones for later pages', () => {
    const newer = reset('new', '2026-11-24T11:00:00Z'), older = reset('old', '2026-11-24T05:00:00Z');
    expect(order(withResets(runs, [newer, older], true))).toEqual(['reset:new', 'r3', 'r2', 'r1']);
    expect(order(withResets(runs, [newer], false))).toEqual(['r3', 'r2', 'r1']);
  });
});
