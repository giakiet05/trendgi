import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router';
import { AppProviders } from '../../app/context';
import type { ScraperSummary } from '../../data/contracts';
import { ScraperCards, ScraperTable } from './tiles';

const summary = (patch: Partial<ScraperSummary>): ScraperSummary => ({ source: 'news', is_configured: true, is_enabled: true, revision: 7, service_status: 'READY',
  schedule: { is_enabled: true, timezone: 'Asia/Ho_Chi_Minh', anchor_time: '00:00', interval_minutes: 360 }, next_run_at: '2026-11-24T11:00:00Z',
  last_run: { id: 'run-1', command_id: 'c', scraper_poll_id: null, source: 'news', trigger: 'SCHEDULED', status: 'COMPLETED', health_status: 'HEALTHY', config_revision: 7,
    requested_at: '2026-11-24T05:00:00Z', started_at: '2026-11-24T05:00:00Z', finished_at: '2026-11-24T05:06:00Z', counts: { targets_requested: 38, targets_failed: 2, items_published: 412 }, error: null },
  ...patch } as ScraperSummary);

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
