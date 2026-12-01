import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { demoSnapshot, resetDemo, updateDemo } from '../../data/demo-store';
import { ScraperDetailPage } from './pages';

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'demo'); resetDemo(); });

/** Open the keyword tab of one source on the demo provider. */
function mount(source = 'threads') {
  render(<AppProviders><MemoryRouter initialEntries={[`/admin/scrapers/${source}?section=keywords`]}><Routes>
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
});
