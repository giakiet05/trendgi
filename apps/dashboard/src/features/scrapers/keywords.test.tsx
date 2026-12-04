import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { demoSnapshot, resetDemo, updateDemo } from '../../data/demo-store';
import { ScraperDetailPage } from './pages';

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'demo'); resetDemo(); });

/** Open the keyword tab of one source on the demo provider. */
function mount(source = 'threads', extra = '') {
  render(<AppProviders><MemoryRouter initialEntries={[`/admin/scrapers/${source}?section=keywords${extra}`]}><Routes>
    <Route path="/admin/scrapers/:source" element={<ScraperDetailPage/>}/>
  </Routes></MemoryRouter></AppProviders>);
}

describe('keyword origin', () => {
  it('names the topic of a TOPIC keyword under the keyword, linking to the topic', async () => {
    const keyword = demoSnapshot().keywords.find(k => k.source === 'threads' && k.origin.type === 'TOPIC')!;
    const topic = demoSnapshot().topics.find(t => t.id === keyword.origin.topic_id)!;
    mount();
    const row = (await screen.findByRole('button', { name: keyword.query })).closest('tr')!;
    const link = within(row).getByRole('link', { name: topic.name_override || topic.analysis?.name || topic.name });
    expect(link).toHaveAttribute('href', `/admin/topics/${topic.id}`);
    expect(within(row).queryByText('View Topic')).not.toBeInTheDocument();
  });

  it('prefers the topic name stored at approval over the current one', async () => {
    const keyword = demoSnapshot().keywords.find(k => k.source === 'threads' && k.origin.type === 'TOPIC')!;
    updateDemo(state => { state.keywords = state.keywords.map(k => k.id === keyword.id ? { ...k, origin: { ...k.origin, topic_name: 'Name at approval' } } : k); });
    mount();
    const row = (await screen.findByRole('button', { name: keyword.query })).closest('tr')!;
    expect(within(row).getByRole('link', { name: 'Name at approval' })).toBeVisible();
  });

  it('archives a keyword into the Archive tab and restores it back with a fresh TTL', async () => {
    const user = userEvent.setup();
    const keyword = demoSnapshot().keywords.find(k => k.source === 'threads' && k.is_active)!;
    mount();
    const row = (await screen.findByRole('button', { name: keyword.query })).closest('tr')!;
    expect(screen.getByRole('columnheader', { name: 'TTL' })).toBeVisible();
    expect(screen.getByRole('columnheader', { name: 'Remaining' })).toBeVisible();
    await user.click(within(row).getByRole('button', { name: `Archive ${keyword.query}` }));
    expect(await screen.findByText(`Archived “${keyword.query}”.`)).toBeVisible();
    await user.click(screen.getByRole('tab', { name: 'Archive' }));
    const archivedRow = (await screen.findByText(keyword.query)).closest('tr')!;
    expect(within(archivedRow).getByText(/Deletes in/)).toBeVisible();
    await user.click(within(archivedRow).getByRole('button', { name: `Restore ${keyword.query}` }));
    expect(await screen.findByText(`Restored “${keyword.query}” with a fresh TTL.`)).toBeVisible();
    expect(demoSnapshot().keywords.find(k => k.id === keyword.id)?.archived_at).toBeNull();
    expect(demoSnapshot().keywords.find(k => k.id === keyword.id)?.is_active).toBe(true);
  });
});
