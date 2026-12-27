import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router';
import { AppProviders } from '../../app/context';
import type { QueueStatus, ScraperSummary } from '../../data/contracts';
import { ScraperCards, ScraperTable } from './tiles';

const summary = (patch: Partial<ScraperSummary>): ScraperSummary => ({ source: 'news', is_configured: true, is_enabled: true, revision: 7, service_status: 'READY',
  schedule: { is_enabled: true, timezone: 'Asia/Ho_Chi_Minh', anchor_time: '00:00', interval_minutes: 360 }, next_run_at: '2026-11-24T11:00:00Z',
  last_run: { id: 'run-1', command_id: 'c', scraper_poll_id: null, source: 'news', trigger: 'SCHEDULED', status: 'COMPLETED', health_status: 'HEALTHY', config_revision: 7,
    requested_at: '2026-11-24T05:00:00Z', started_at: '2026-11-24T05:00:00Z', finished_at: '2026-11-24T05:06:00Z', counts: { targets_requested: 38, targets_failed: 2, items_published: 412 }, error: null },
  ...patch } as ScraperSummary);

/** Queue status with five seeds and two keywords due. */
const queue = (patch: Partial<QueueStatus>): QueueStatus => ({ state: 'IDLE', waiting_for: null, paused_until: null, stopped_at: null, stop_reason: null, next_batch_at: null, target_delay_seconds: null,
  seeds: { active: 100, due: 5, crawled_last_day: 40, failing: 1 }, keywords: { active: 10, due: 2, crawled_last_day: 8, failing: 0 }, ...patch });

/** Render tiles inside the providers and a router. */
function renderCards(items: ScraperSummary[]) {
  render(<AppProviders><MemoryRouter><ScraperCards items={items}/></MemoryRouter></AppProviders>);
}

describe('source tiles', () => {
  it('writes every signal out instead of icons', () => {
    renderCards([summary({})]);
    expect(screen.getByText('Online')).toBeTruthy();
    expect(screen.getByText('Enabled')).toBeTruthy();
    expect(screen.getByText(/rev 7/)).toBeTruthy();
    expect(screen.getByText('36 ok')).toBeTruthy();
    expect(screen.getByText(/2 failed/)).toBeTruthy();
    expect(screen.getByText(/every 6 h/)).toBeTruthy();
    expect(screen.getByText('412')).toBeTruthy();
  });

  it('does not count targets a stopped run never reached as ok', () => {
    renderCards([summary({ last_run: { ...summary({}).last_run!, counts: { targets_requested: 38, targets_failed: 2, targets_not_attempted: 30, items_published: 9 } } })]);
    expect(screen.getByText('6 ok')).toBeTruthy();
    expect(screen.getByText('2 failed').parentElement).toHaveTextContent('2 failed 30 not run');
  });

  it('shows the queue instead of the ignored interval', () => {
    const next = new Date(Date.now() + 5 * 60_000 + 5_000).toISOString();
    renderCards([summary({ source: 'youtube', queue: queue({ state: 'IDLE', next_batch_at: next }), next_run_at: next })]);
    expect(screen.getByText('in 5 min')).toBeTruthy();
    expect(screen.getByText(/7 due now/)).toBeTruthy();
    expect(screen.queryByText(/every/)).toBeNull();
  });

  it('names the source a batch waits for and flags a stopped source', () => {
    renderCards([summary({ source: 'facebook', queue: queue({ state: 'WAITING', waiting_for: 'threads' }) }), summary({ source: 'tiktok', queue: queue({ state: 'STOPPED', stop_reason: 'BLOCKED_REPEATEDLY' }) })]);
    expect(screen.getByText('Waiting for Threads')).toBeTruthy();
    expect(screen.getByText('Crawling stopped')).toBeTruthy();
  });

  it('shows only the total while a run is active', () => {
    renderCards([summary({ last_run: { ...summary({}).last_run!, status: 'RUNNING', finished_at: null } })]);
    expect(screen.getByText('38 in total')).toBeTruthy();
    expect(screen.queryByText('36 ok')).toBeNull();
  });

  it('says when the schedule is off and when a run is in progress', () => {
    renderCards([summary({ next_run_at: null, last_run: { ...summary({}).last_run!, status: 'RUNNING', finished_at: null, health_status: null } })]);
    expect(screen.getByText(/schedule off/)).toBeTruthy();
    expect(screen.getByText('Current run')).toBeTruthy();
    expect(screen.getByText('posts so far')).toBeTruthy();
  });
});

describe('source table', () => {
  it('shows one row per source with every column and opens the source on click', () => {
    render(<AppProviders><MemoryRouter initialEntries={['/admin/scrapers']}><Routes>
      <Route path="/admin/scrapers" element={<ScraperTable items={[summary({}), summary({ source: 'threads', is_enabled: false, last_run: null, next_run_at: null })]}/>}/>
      <Route path="/admin/scrapers/:source" element={<p>detail page</p>}/>
    </Routes></MemoryRouter></AppProviders>);
    const rows = screen.getAllByRole('row').slice(1);
    expect(rows).toHaveLength(2);
    const news = within(rows[0]);
    expect(news.getByText('Online')).toBeTruthy();
    expect(news.getByText('rev 7')).toBeTruthy();
    expect(news.getByText('412')).toBeTruthy();
    expect(news.getByText('36 ok')).toBeTruthy();
    expect(news.getByText('2 failed')).toBeTruthy();
    expect(news.getByText('every 6 h')).toBeTruthy();
    const threads = within(rows[1]);
    expect(threads.getAllByText('Disabled')).toHaveLength(2);
    expect(threads.getByText('No run yet')).toBeTruthy();
    expect(threads.getByText('schedule off')).toBeTruthy();
    fireEvent.click(rows[1].querySelector('td:nth-child(2)')!);
    expect(screen.getByText('detail page')).toBeTruthy();
  });
});
