import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import type { QueueStatus, ScraperSummary } from '../../data/contracts';
import { demoSnapshot, resetDemo } from '../../data/demo-store';
import { scraperApi } from '../../data/scraper-api';
import { ConfigForm } from './config-form';
import { RunButton } from './run-button';

/** Queue status of a source with 634 seeds and 30 keywords. */
const queue = (patch: Partial<QueueStatus>): QueueStatus => ({ state: 'IDLE', waiting_for: null, paused_until: null, stopped_at: null, stop_reason: null, next_batch_at: null, target_delay_seconds: null,
  seeds: { active: 634, due: 12, crawled_last_day: 145, failing: 3 }, keywords: { active: 30, due: 0, crawled_last_day: 1, failing: 0 }, ...patch });

/** Mount the TikTok configuration tab with the given queue status. */
async function mountConfig(status: QueueStatus) {
  const api = scraperApi('demo'), summaries = await api.summaries();
  vi.spyOn(api, 'summaries').mockResolvedValue(summaries.map(item => item.source === 'tiktok' ? { ...item, queue: status } as ScraperSummary : item));
  render(<AppProviders><MemoryRouter><ConfigForm config={structuredClone(demoSnapshot().configs.find(config => config.source === 'tiktok')!)}/></MemoryRouter></AppProviders>);
  return within(await screen.findByRole('region', { name: 'Continuous crawling' }));
}

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'demo'); resetDemo(); });
afterEach(() => vi.restoreAllMocks());

describe('queue card', () => {
  it('replaces the run times with the queue state and target counts', async () => {
    const card = await mountConfig(queue({ state: 'WAITING', target_delay_seconds: 42.6 }));
    expect(card.getByText('Starting shortly')).toBeInTheDocument();
    expect(card.getByText(/about 43 s/)).toBeInTheDocument();
    expect(card.getByRole('row', { name: 'Seeds 634 12 145 3' })).toBeInTheDocument();
    expect(screen.queryByLabelText('First run each day')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Repeat every')).not.toBeInTheDocument();
    expect(card.queryByRole('button', { name: 'Resume crawling' })).not.toBeInTheDocument();
  });

  it('shows the search budget and a pause of keywords only', async () => {
    const card = await mountConfig(queue({ search_budget: { used: 41, limit: 90, reset_at: '2026-12-26T08:00:00Z' }, keywords_paused_until: '2026-12-26T05:00:00Z' }));
    expect(card.getByText('41 of 90')).toBeInTheDocument();
    expect(card.getByText(/Keywords rest because the platform blocked a search/)).toBeInTheDocument();
  });

  it('shows no budget for a source without one', async () => {
    const card = await mountConfig(queue({}));
    expect(card.queryByText('Keyword searches today')).not.toBeInTheDocument();
    expect(card.queryByText(/Keywords rest/)).not.toBeInTheDocument();
  });

  it('switches the source on or off through its schedule', async () => {
    const card = await mountConfig(queue({}));
    const before = demoSnapshot().configs.find(config => config.source === 'tiktok')!.schedule;
    await userEvent.setup().click(card.getByRole('switch', { name: 'Continuous crawling on' }));
    await waitFor(() => expect(demoSnapshot().configs.find(config => config.source === 'tiktok')!.schedule).toEqual({ ...before, is_enabled: !before.is_enabled }));
  });

  it('explains a stop and resumes only on request', async () => {
    const resume = vi.spyOn(scraperApi('demo'), 'resumeQueue');
    const card = await mountConfig(queue({ state: 'STOPPED', stop_reason: 'BLOCKED_REPEATEDLY' }));
    expect(card.getByText(/blocked several batches in a row/)).toBeInTheDocument();
    expect(resume).not.toHaveBeenCalled();
    await userEvent.setup().click(card.getByRole('button', { name: 'Resume crawling' }));
    expect(resume).toHaveBeenCalledWith('tiktok');
    expect(await screen.findByText(/Crawling resumed/)).toBeInTheDocument();
  });
});

describe('manual run of a queued source', () => {
  it('says that it crawls every active target at once', async () => {
    render(<AppProviders><MemoryRouter><RunButton source="tiktok" queue={queue({})}/></MemoryRouter></AppProviders>);
    await userEvent.setup().click(screen.getByRole('button', { name: 'Run now' }));
    expect(screen.getByText(/634 seeds and 30 keywords/)).toBeInTheDocument();
  });
});
