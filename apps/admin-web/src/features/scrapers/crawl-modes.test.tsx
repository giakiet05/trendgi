import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import type { ScraperRun, SeedCrawl } from '../../data/contracts';
import { demoSnapshot, resetDemo, updateDemo } from '../../data/demo-store';
import { scraperApi } from '../../data/scraper-api';
import { applyToEach } from './bulk-actions';
import { ScraperDetailPage } from './pages';

/** Mount one source page at a tab. */
function mount(source: string, search = '') {
  render(<AppProviders><MemoryRouter initialEntries={[`/admin/scrapers/${source}${search}`]}><Routes><Route path="/admin/scrapers/:source" element={<ScraperDetailPage/>}/></Routes></MemoryRouter></AppProviders>);
}

/** Stored schedule of a demo source. */
const schedule = (source: string) => demoSnapshot().configs.find(config => config.source === source)!.schedule;

/** Crawl state of a seed crawled an hour ago. */
const crawl = (patch: Partial<SeedCrawl>): SeedCrawl => ({ last_attempt_at: new Date(Date.now() - 3_600_000).toISOString(), last_success_at: null, next_due_at: new Date(Date.now() + 7_200_000).toISOString(), interval_hours: 0, posts_per_day: null, latest_published_at: null, consecutive_failures: 0, last_error: null, dormant: false, ...patch });

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'demo'); resetDemo(); });
afterEach(() => vi.restoreAllMocks());

describe('crawl mode', () => {
  it('turns automatic crawling off on every switch and keeps the times and running runs', async () => {
    const user = userEvent.setup();
    updateDemo(state => { state.configs.find(config => config.source === 'tiktok')!.schedule.is_enabled = true; });
    const before = schedule('tiktok'), runs = demoSnapshot().runs;
    mount('tiktok');
    expect(await screen.findByRole('radio', { name: 'Fixed times' })).toBeChecked();
    await user.click(screen.getByRole('radio', { name: 'Continuous crawling' }));
    expect(await screen.findByRole('region', { name: 'Continuous crawling' })).toBeInTheDocument();
    expect(schedule('tiktok')).toEqual({ ...before, mode: 'QUEUE', is_enabled: false });
    await user.click(screen.getByRole('switch', { name: 'Continuous crawling on' }));
    await waitFor(() => expect(schedule('tiktok').is_enabled).toBe(true));
    expect(screen.queryByLabelText('First run each day')).not.toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'Fixed times' }));
    expect(await screen.findByText(/Each run crawls every active target at once/)).toBeInTheDocument();
    expect(await screen.findByLabelText('First run each day')).toHaveValue(before.anchor_time);
    expect(schedule('tiktok')).toEqual({ ...before, mode: 'SCHEDULE', is_enabled: false });
    expect(demoSnapshot().runs).toEqual(runs);
  });

  it('is not offered for News', async () => {
    mount('news');
    expect(await screen.findByLabelText('First run each day')).toBeInTheDocument();
    expect(screen.queryByRole('radiogroup', { name: 'Crawl mode' })).not.toBeInTheDocument();
  });
});

describe('seed crawl tracking', () => {
  it('shows the last failure and turns off every matching seed after confirmation', async () => {
    const user = userEvent.setup();
    updateDemo(state => {
      const seeds = state.seeds.filter(seed => seed.source === 'threads');
      seeds.forEach((seed, index) => { seed.is_active = true; seed.crawl = index === 0 ? crawl({ consecutive_failures: 3, last_error: 'CONTENT_UNAVAILABLE' }) : crawl({ posts_per_day: 12, interval_hours: 24 }); });
    });
    const [broken, ...others] = demoSnapshot().seeds.filter(seed => seed.source === 'threads');
    expect(others.length).toBeGreaterThan(0);
    mount('threads', '?section=seeds');
    expect(await screen.findByText(/3 failures in a row/)).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'Next crawl' })).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText('Crawl result'), 'FAILING');
    await user.click(await screen.findByRole('button', { name: 'Disable all matching' }));
    const dialog = within(await screen.findByRole('dialog'));
    expect(dialog.getAllByRole('listitem')).toHaveLength(1);
    expect(demoSnapshot().seeds.find(seed => seed.id === broken.id)!.is_active).toBe(true);
    await user.click(dialog.getByRole('button', { name: 'Disable 1' }));
    expect(await screen.findByText('Disabled 1 seeds.')).toBeInTheDocument();
    expect(demoSnapshot().seeds.filter(seed => seed.source === 'threads' && !seed.is_active).map(seed => seed.id)).toEqual([broken.id]);
  });

  it('adds the next crawl once the queue crawls the source', async () => {
    updateDemo(state => {
      state.configs.find(config => config.source === 'threads')!.schedule.mode = 'QUEUE';
      state.seeds.filter(seed => seed.source === 'threads').forEach(seed => { seed.is_active = true; seed.crawl = crawl({ interval_hours: 12, posts_per_day: 25 }); });
    });
    mount('threads', '?section=seeds');
    expect(await screen.findByRole('columnheader', { name: 'Next crawl' })).toBeInTheDocument();
    expect(screen.getAllByText('every 12 h').length).toBeGreaterThan(0);
  });

  it('runs bulk requests in small groups and reports each failure', async () => {
    let running = 0, peak = 0;
    const outcome = await applyToEach(Array.from({ length: 35 }, (_, index) => index), async index => {
      peak = Math.max(peak, ++running);
      await Promise.resolve();
      running--;
      if (index === 20) throw new Error('stale');
    });
    expect(outcome).toMatchObject({ done: 34, failed: 1 });
    expect(peak).toBe(10);
  });
});

describe('run history', () => {
  it('sums runs by day and opens a day to its runs', async () => {
    const user = userEvent.setup();
    updateDemo(state => {
      const sample = state.runs.find(run => run.source === 'threads')!;
      const run = (id: string, patch: Partial<ScraperRun>): ScraperRun => ({ ...structuredClone(sample), id, source: 'youtube', status: 'COMPLETED', requested_at: '2026-12-24T17:00:00Z', started_at: '2026-12-24T17:00:00Z', finished_at: '2026-12-24T17:10:00Z', counts: { ...sample.counts, targets_requested: 25, targets_failed: 0, items_published: 100 }, trigger: 'MANUAL', ...patch });
      // 17:00 UTC is midnight in Vietnam: the last run belongs to the day before.
      state.runs = [run('run-a', {}), run('run-b', { status: 'FAILED', trigger: 'QUEUE' }), run('run-c', { requested_at: '2026-12-24T16:59:00Z' })];
    });
    const list = vi.spyOn(scraperApi('demo'), 'runs');
    mount('youtube', '?section=runs');
    const toggle = await screen.findByRole('button', { name: 'YouTube 25/12' });
    expect(screen.getByRole('button', { name: 'YouTube 24/12' })).toBeInTheDocument();
    const row = within(toggle.closest('tr')!);
    expect(row.getByText('1 completed').parentElement).toHaveTextContent('1 completed 1 failed');
    expect(row.getByText('1 manual').parentElement).toHaveTextContent('1 manual 1 continuous crawling');
    expect(within(screen.getByRole('button', { name: 'YouTube 24/12' }).closest('tr')!).queryByText(/manual/)).not.toBeInTheDocument();
    expect(row.getByText('200')).toBeInTheDocument();
    expect(row.getByText('20 min 0 s')).toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
    await user.click(toggle);
    await waitFor(() => expect(document.querySelectorAll('.day-runs tbody tr')).toHaveLength(2));
    await user.selectOptions(screen.getByLabelText('Show'), 'runs');
    await waitFor(() => expect(document.querySelectorAll('.record-row')).toHaveLength(3));
    expect(screen.getByLabelText('Sort by')).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText('Trigger'), 'QUEUE');
    await waitFor(() => expect(document.querySelectorAll('.record-row')).toHaveLength(1));
    expect(document.querySelector('.record-row')).toHaveTextContent('Continuous crawling');
  });
});
