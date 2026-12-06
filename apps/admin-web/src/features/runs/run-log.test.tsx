import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { PipelineRun, RunLogEntry, RunLogPage } from '../../data/contracts';
import { demoPipelineLines, pageOf } from '../../data/run-logs-api';
import type { QueryClient } from '@tanstack/react-query';
import { applyEvent } from '../../data/live-events';
import { LogViewer, RunLogPanel, targetProgress, useRunLog } from './run-log';

/** Build a log line with sensible defaults. */
function line(n: number, patch: Partial<RunLogEntry> = {}): RunLogEntry {
  return { id: `l${String(n).padStart(4, '0')}`, run_id: 'r', kind: 'PIPELINE', step: 'EMBED_DOCUMENTS', attempt: 1, at: '2026-11-23T10:00:00Z', level: 'INFO', message: `line ${n}`, exception: null, ...patch };
}

/** Render the hook behind a minimal panel. */
function Harness({ load, active }: { load: (after: string, limit: number, signal: AbortSignal) => Promise<RunLogPage>; active: boolean }) {
  const log = useRunLog(load, active, 'key', 'r');
  return <RunLogPanel title="Log" {...log} active={active}/>;
}

afterEach(() => { vi.useRealTimers(); });

describe('run log paging', () => {
  it('applies cursor, step, target, level and limit like the server', () => {
    const lines = [line(1), line(2, { level: 'WARNING' }), line(3, { step: 'ANALYZE_TOPICS', level: 'ERROR' }), line(4, { kind: 'SCRAPER', step: undefined, target: 'user' })];
    expect(pageOf(lines, {}).items.map(l => l.id)).toEqual(['l0001', 'l0002', 'l0003', 'l0004']);
    expect(pageOf(lines, { after: 'l0002' }).items.map(l => l.id)).toEqual(['l0003', 'l0004']);
    expect(pageOf(lines, { step: 'EMBED_DOCUMENTS', level: 'WARNING' }).items.map(l => l.id)).toEqual(['l0002']);
    expect(pageOf(lines, { target: 'user' }).items.map(l => l.id)).toEqual(['l0004']);
    expect(pageOf(lines, { limit: 1 })).toEqual({ items: [lines[0]], next: 'l0001' });
    expect(pageOf(lines, { after: 'l0004' })).toEqual({ items: [], next: 'l0004' });
  });

  it('synthesizes demo pipeline lines with a trace for failed attempts', () => {
    const run = { id: 'run', stages: [{ name: 'PROCESSING', steps: [{ name: 'EMBED_DOCUMENTS', status: 'FAILED', attempts: [
      { number: 1, job_id: 'j', status: 'FAILED', accepted_at: null, started_at: '2026-11-23T10:00:00Z', finished_at: '2026-11-23T10:01:00Z', progress: null, counts: null, error: { code: 'MODAL_UNAVAILABLE', message: 'encoder unreachable' } },
    ] }] }] } as unknown as PipelineRun;
    const lines = demoPipelineLines(run);
    expect(lines.map(l => [l.level, l.message])).toEqual([['INFO', 'job started'], ['ERROR', 'job failed']]);
    expect(lines[1].exception).toContain('encoder unreachable');
  });
});

describe('target progress', () => {
  it('marks targets done, failed with their code, or running', () => {
    const progress = targetProgress([
      line(1, { kind: 'SCRAPER', target: 'a', message: 'target_completed' }),
      line(2, { kind: 'SCRAPER', target: 'b', level: 'WARNING', message: 'target_failed', fields: { error_code: 'CHALLENGE_REQUIRED' } }),
      line(3, { kind: 'SCRAPER', target: undefined, fields: { target_id: 'c' }, message: 'feed_started' }),
      line(4, { kind: 'SCRAPER', target: 'd', level: 'WARNING', message: 'target_timed_out', fields: { error_code: 'TARGET_TIMEOUT' } }),
      line(5, { kind: 'SCRAPER', target: undefined, message: 'poll_state_changed' }),
    ]);
    expect(progress).toEqual([
      { target: 'a', status: 'DONE', code: null, lines: 1 },
      { target: 'b', status: 'FAILED', code: 'CHALLENGE_REQUIRED', lines: 1 },
      { target: 'c', status: 'RUNNING', code: null, lines: 1 },
      { target: 'd', status: 'FAILED', code: 'TARGET_TIMEOUT', lines: 1 },
    ]);
  });

  it('keeps a completed target done despite earlier warnings and shows their code', () => {
    const progress = targetProgress([
      line(1, { kind: 'SCRAPER', target: 'k', level: 'WARNING', message: 'video_failed', fields: { error_code: 'VIDEO_DATA_UNAVAILABLE' } }),
      line(2, { kind: 'SCRAPER', target: 'k', level: 'WARNING', message: 'details_partial', fields: { error_code: 'DETAILS_INCOMPLETE' } }),
      line(3, { kind: 'SCRAPER', target: 'k', message: 'target_completed' }),
    ]);
    expect(progress).toEqual([{ target: 'k', status: 'DONE', code: 'DETAILS_INCOMPLETE', lines: 3 }]);
  });

  it('lets the last terminal line win when a failed target is retried', () => {
    const retried = targetProgress([
      line(1, { kind: 'SCRAPER', target: 'r', level: 'WARNING', message: 'target_failed', fields: { error_code: 'EMPTY_RESULTS_OBSERVED' } }),
      line(2, { kind: 'SCRAPER', target: 'r', message: 'target_completed' }),
    ]);
    expect(retried[0].status).toBe('DONE');
    const failedAgain = targetProgress([
      line(1, { kind: 'SCRAPER', target: 'r', message: 'target_completed' }),
      line(2, { kind: 'SCRAPER', target: 'r', level: 'ERROR', message: 'collection_failed', fields: { error_code: 'BROWSER_FAILED' } }),
    ]);
    expect(failedAgain[0]).toMatchObject({ status: 'FAILED', code: 'BROWSER_FAILED' });
  });

  it('keeps a target with only warnings running until a terminal line arrives', () => {
    const progress = targetProgress([
      line(1, { kind: 'SCRAPER', target: 'w', level: 'WARNING', message: 'video_failed', fields: { error_code: 'VIDEO_DATA_UNAVAILABLE' } }),
    ]);
    expect(progress[0]).toMatchObject({ status: 'RUNNING', code: 'VIDEO_DATA_UNAVAILABLE' });
  });
});

describe('run log panel', () => {
  it('reads all pages, reads on when the server announces lines and stops once finished', async () => {
    const client = { invalidateQueries: vi.fn() } as unknown as QueryClient;
    const announce = () => act(async () => { applyEvent(client, { type: 'run.log', id: 'r' }); });
    const full = Array.from({ length: 500 }, (_, i) => line(i + 1));
    const load = vi.fn(async (after: string): Promise<RunLogPage> => {
      if (after === '') return { items: full, next: 'l0500' };
      if (after === 'l0500' && load.mock.calls.length === 2) return { items: [], next: 'l0500' };
      if (after === 'l0500') return { items: [line(501, { level: 'ERROR', message: 'job failed', exception: 'Traceback: boom' })], next: 'l0501' };
      return { items: [], next: after };
    });
    const { rerender } = render(<Harness load={load} active/>);
    await waitFor(() => expect(load).toHaveBeenCalledTimes(2));
    expect(load.mock.calls.map(call => call[0])).toEqual(['', 'l0500']);
    await announce();
    await waitFor(() => expect(screen.getByText('job failed')).toBeTruthy());
    expect(screen.getByText('Stack trace')).toBeTruthy();
    applyEvent(client, { type: 'run.log', id: 'another-run' });
    rerender(<Harness load={load} active={false}/>);
    await waitFor(() => expect(screen.getByText('1 error')).toBeTruthy());
    const calls = load.mock.calls.length;
    await announce();
    expect(load.mock.calls.length).toBe(calls);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'ERROR' } });
    expect(screen.queryByText('line 1')).toBeNull();
    expect(screen.getByText('job failed')).toBeTruthy();
  }, 20_000);

  it('says when a finished run stored no lines', async () => {
    render(<Harness load={async () => ({ items: [], next: '' })} active={false}/>);
    await waitFor(() => expect(screen.getByText('No log lines yet')).toBeTruthy());
  });
});

describe('log viewer', () => {
  const lines = [line(1, { message: 'job started' }), line(2, { message: 'umap fit', fields: { epochs: 200 } }), line(3, { attempt: 2, message: 'job started' }),
    line(4, { attempt: 2, level: 'ERROR', message: 'job failed', fields: { reason: 'STEP_FAILED' } })];
  const byAttempt = (entry: RunLogEntry) => ({ key: String(entry.attempt), title: `Attempt ${entry.attempt}` });

  it('keeps line numbers while searching and highlights the match', () => {
    const { container } = render(<LogViewer lines={lines} error={null} loading={false} active={false} fileName="run"/>);
    fireEvent.change(screen.getByLabelText('Search log'), { target: { value: 'EPOCHS' } });
    const rows = container.querySelectorAll('.log-row');
    expect(rows).toHaveLength(1);
    expect(rows[0].querySelector('.log-no')?.textContent).toBe('2');
    expect(rows[0].querySelector('mark')?.textContent).toBe('epochs');
    expect(screen.getByText('1 match')).toBeTruthy();
  });

  it('groups lines by attempt, collapses a group and filters by level', () => {
    const { container } = render(<LogViewer lines={lines} error={null} loading={false} active={false} fileName="run" groupOf={byAttempt}/>);
    expect(screen.getByText('1 error')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Attempt 1/ }));
    expect(screen.getByRole('button', { name: /Attempt 1/ }).getAttribute('aria-expanded')).toBe('false');
    expect([...container.querySelectorAll('.log-message')].map(el => el.textContent)).toEqual(['job started', 'job failed reason=STEP_FAILED']);
    fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'ERROR' } });
    expect([...container.querySelectorAll('.log-no')].map(el => el.textContent)).toEqual(['4']);
  });

  it('says why the log is empty', () => {
    render(<LogViewer lines={[]} error={null} loading={false} active={false} fileName="run" emptyText="Not started yet."/>);
    expect(screen.getByText('Not started yet.')).toBeTruthy();
  });
});
