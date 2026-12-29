import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { demoSnapshot, resetDemo, updateDemo } from '../../data/demo-store';
import { setAnalyticsNamespace } from '../../data/namespace';
import { proposalApi } from '../../data/proposal-api';
import { KeywordProposalsPage } from './page';
import { policyInput } from './policy';

/** Mount the page on the demo provider. */
function mount(path = '/admin/keyword-proposals') {
  render(<AppProviders><MemoryRouter initialEntries={[path]}><KeywordProposalsPage/></MemoryRouter></AppProviders>);
}

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'demo'); resetDemo(); vi.restoreAllMocks(); vi.unstubAllGlobals(); setAnalyticsNamespace(null); });

/** A pending proposal as the live backend renders it. */
function liveProposal(namespace: string | null) {
  return { id: '6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a10', topic_id: 't1', topic_name: 'Bão Yagi', query: 'bão yagi', status: 'PENDING',
    created_by_run_id: 'r1', namespace, created_at: '2026-12-01T00:00:00Z', revision: 0, decided_at: null, keywords: [], expired_reason: null, review: null };
}

/** Stub the live backend in dev mode; proposal lists answer with one proposal of the requested namespace. */
function devBackend() {
  const urls: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    urls.push(url);
    const namespace = new URL(url, 'http://dashboard').searchParams.get('filter[namespace]');
    const body = url.startsWith('/api/v1/admin/system/info') ? { success: true, data: { mode: 'dev', version: 'v0.9.0' }, meta: {} }
      : url.startsWith('/api/v1/admin/keyword-proposals?') ? { success: true, data: [liveProposal(namespace)], meta: { page: { number: 1, size: 20, total_items: 1, total_pages: 1 } } }
        : { success: true, data: {}, meta: {} };
    return new Response(JSON.stringify(body), { status: 200 });
  }));
  return urls;
}

describe('keyword proposals page', () => {
  it('lists pending proposals with topic links and approves the chosen sources', async () => {
    const user = userEvent.setup(), proposal = demoSnapshot().proposals.find(p => p.status === 'PENDING')!, approve = vi.spyOn(proposalApi('demo'), 'approve');
    mount();
    const row = (await screen.findByText(proposal.query)).closest('tr')!;
    expect(within(row).getByRole('link', { name: proposal.topic_name })).toHaveAttribute('href', `/admin/topics/${proposal.topic_id}`);
    await user.click(within(row).getByLabelText(`TikTok for ${proposal.query}`));
    await user.click(within(row).getByRole('button', { name: `Approve ${proposal.query}` }));
    await waitFor(() => expect(approve).toHaveBeenCalledWith(proposal.id, ['threads', 'youtube', 'facebook'], 0, []));
    expect(await screen.findByText(`Approved “${proposal.query}” for Threads, YouTube, Facebook.`)).toBeVisible();
    await waitFor(() => expect(screen.queryByText(proposal.query)).not.toBeInTheDocument());
  });

  it('preselects every keyword source, Facebook included', async () => {
    const user = userEvent.setup(), proposal = demoSnapshot().proposals.find(p => p.status === 'PENDING')!, approve = vi.spyOn(proposalApi('demo'), 'approve');
    mount();
    const row = (await screen.findByText(proposal.query)).closest('tr')!;
    expect(within(row).getByLabelText(`Facebook for ${proposal.query}`)).toBeChecked();
    await user.click(within(row).getByRole('button', { name: `Approve ${proposal.query}` }));
    await waitFor(() => expect(approve).toHaveBeenCalledWith(proposal.id, ['threads', 'tiktok', 'youtube', 'facebook'], 0, []));
  });

  it('asks which keyword to replace when the topic is at its cap, preselecting the oldest', async () => {
    const user = userEvent.setup(), proposal = demoSnapshot().proposals.find(p => p.status === 'PENDING')!, approve = vi.spyOn(proposalApi('demo'), 'approve');
    const at = (hoursAgo: number) => new Date(Date.now() - hoursAgo * 3_600_000).toISOString();
    updateDemo(state => {
      state.keywords.push(...[['cũ nhất', 30], ['giữa', 20], ['mới nhất', 10]].map(([query, hoursAgo], index) => ({
        id: `00000000-0000-7000-8000-00000000000${index}`, source: 'threads' as const, query: String(query), is_active: true,
        origin: { type: 'TOPIC' as const, topic_id: proposal.topic_id, topic_name: proposal.topic_name }, created_at: at(Number(hoursAgo)), activated_at: at(Number(hoursAgo)), updated_at: at(1) })));
    });
    mount();
    const row = (await screen.findByText(proposal.query)).closest('tr')!;
    await user.click(within(row).getByRole('button', { name: `Approve ${proposal.query}` }));
    const dialog = await screen.findByRole('dialog', { name: 'Topic is at its keyword limit' });
    expect(within(dialog).getByRole('checkbox', { name: /cũ nhất/ })).toBeChecked();
    await user.click(within(dialog).getByRole('checkbox', { name: /cũ nhất/ }));
    expect(within(dialog).getByRole('button', { name: 'Replace and approve' })).toBeDisabled();
    await user.click(within(dialog).getByRole('checkbox', { name: /mới nhất/ }));
    await user.click(within(dialog).getByRole('button', { name: 'Replace and approve' }));
    await waitFor(() => expect(approve).toHaveBeenCalledWith(proposal.id, ['threads', 'tiktok', 'youtube', 'facebook'], 0, ['mới nhất']));
    const keywords = demoSnapshot().keywords;
    expect(keywords.find(k => k.query === 'mới nhất')?.disabled_reason).toBe('REPLACED');
    expect(keywords.find(k => k.query === 'cũ nhất')?.is_active).toBe(true);
  });

  it('says when every topic keyword slot is in use and stays quiet while there is room', async () => {
    const before = await proposalApi('demo').policy(), used = before.active_topic_keywords, input = policyInput(before);
    const topicId = demoSnapshot().proposals[0].topic_id, now = new Date().toISOString();
    updateDemo(state => { state.keywords.push(...(['threads', 'tiktok'] as const).map((source, index) => ({
      id: `00000000-0000-7000-8000-00000000010${index}`, source, query: 'keyword lấp chỗ', is_active: true,
      origin: { type: 'TOPIC' as const, topic_id: topicId, topic_name: 'x' }, created_at: now, activated_at: now, updated_at: now }))); });
    const roomy = await proposalApi('demo').updatePolicy({ ...input, max_keywords_per_topic: 1, max_topic_keywords: used + 2, auto_approve: true }, before.revision);
    expect(roomy.active_topic_keywords).toBe(used + 1);
    mount();
    await screen.findAllByRole('button', { name: /^Approve / });
    expect(screen.queryByText(/topic keywords in use/)).not.toBeInTheDocument();
    const full = await proposalApi('demo').updatePolicy({ ...input, max_keywords_per_topic: 1, max_topic_keywords: used + 1, auto_approve: true }, roomy.revision);
    await queryClient.invalidateQueries({ queryKey: ['keyword-policy', 'demo'] });
    expect(await screen.findByText(`${used + 1}/${used + 1} topic keywords in use.`)).toBeVisible();
    expect(screen.getByText(/LLM auto-approve is paused/)).toBeVisible();
    expect(screen.getByRole('link', { name: 'Change the limit in Settings' })).toHaveAttribute('href', expect.stringContaining('tab=settings'));
    await proposalApi('demo').updatePolicy(input, full.revision);
  });

  it('disables approval without a source and rejects a proposal', async () => {
    const user = userEvent.setup(), proposal = demoSnapshot().proposals.find(p => p.status === 'PENDING')!;
    mount();
    const row = (await screen.findByText(proposal.query)).closest('tr')!;
    for (const name of ['Threads', 'TikTok', 'YouTube', 'Facebook']) await user.click(within(row).getByLabelText(`${name} for ${proposal.query}`));
    expect(within(row).getByRole('button', { name: `Approve ${proposal.query}` })).toBeDisabled();
    await user.click(within(row).getByRole('button', { name: `Reject ${proposal.query}` }));
    expect(await screen.findByText(`Rejected “${proposal.query}”. It will not be proposed again.`)).toBeVisible();
    expect(demoSnapshot().proposals.find(p => p.id === proposal.id)?.status).toBe('REJECTED');
  });

  it('shows decided proposals with their outcome', async () => {
    mount('/admin/keyword-proposals?status=ALL');
    const rejected = demoSnapshot().proposals.find(p => p.status === 'REJECTED')!;
    const row = (await screen.findByText(rejected.query)).closest('tr')!;
    expect(within(row).getByText('Rejected')).toBeVisible();
    expect(within(row).queryByRole('button', { name: /Approve/ })).not.toBeInTheDocument();
  });

  it('keeps the expiry policy in the Settings tab, opened from ?tab=settings', async () => {
    const user = userEvent.setup();
    mount();
    await screen.findByRole('tab', { name: 'Proposals', selected: true });
    expect(screen.queryByText('Expiry & archive policy')).not.toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Settings' }));
    expect(await screen.findByText('Expiry & archive policy')).toBeVisible();
  });

  it('opens the Settings tab directly from the URL', async () => {
    mount('/admin/keyword-proposals?tab=settings');
    expect(await screen.findByRole('tab', { name: 'Settings', selected: true })).toBeVisible();
    expect(await screen.findByText('Expiry & archive policy')).toBeVisible();
  });

  it('shows expired proposals in the Archive tab and restores one to Pending', async () => {
    const user = userEvent.setup();
    const { updateDemo } = await import('../../data/demo-store');
    updateDemo(state => {
      state.proposals.push({
        id: '6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a99', topic_id: 't1', topic_name: 'Sự kiện cũ', query: 'sự kiện cũ',
        status: 'EXPIRED', created_by_run_id: 'r1', namespace: null,
        created_at: new Date(Date.now() - 48 * 3_600_000).toISOString(), revision: 1,
        decided_at: new Date(Date.now() - 24 * 3_600_000).toISOString(), keywords: [], expired_reason: 'TTL', review: null,
      });
    });
    mount('/admin/keyword-proposals?tab=archive');
    expect(await screen.findByRole('tab', { name: 'Archive', selected: true })).toBeVisible();
    const row = (await screen.findByText('sự kiện cũ')).closest('tr')!;
    expect(within(row).getByText(/Deletes in/)).toBeVisible();
    await user.click(within(row).getByRole('button', { name: 'Restore sự kiện cũ' }));
    expect(await screen.findByText('Restored “sự kiện cũ” to Pending with a fresh TTL.')).toBeVisible();
    expect(demoSnapshot().proposals.find(p => p.query === 'sự kiện cũ')?.status).toBe('PENDING');
  });

  it('lists only live proposals by default and lets admins decide them', async () => {
    localStorage.setItem('thesis.dashboard.mode', 'hybrid');
    const urls = devBackend();
    mount();
    const row = (await screen.findByText('bão yagi')).closest('tr')!;
    expect(within(row).getByRole('button', { name: 'Approve bão yagi' })).toBeVisible();
    expect(urls.find(url => url.startsWith('/api/v1/admin/keyword-proposals?'))).not.toContain('filter%5Bnamespace%5D');
  });

  it('shows the proposals of the selected backtest series read-only', async () => {
    localStorage.setItem('thesis.dashboard.mode', 'hybrid');
    const urls = devBackend();
    setAnalyticsNamespace('bt-66k-v08-episode');
    mount();
    expect(await screen.findByText(/These proposals are read-only/)).toBeVisible();
    await waitFor(() => expect(urls.some(url => url.includes('filter%5Bnamespace%5D=bt-66k-v08-episode'))).toBe(true));
    const row = (await screen.findByText('bão yagi')).closest('tr')!;
    expect(within(row).queryByRole('button', { name: /Approve|Reject/ })).not.toBeInTheDocument();
    expect(within(row).queryByRole('checkbox')).not.toBeInTheDocument();
    expect(within(row).getByText('Pending')).toBeVisible();
  });
});
