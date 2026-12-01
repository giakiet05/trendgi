import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { demoSnapshot, resetDemo } from '../../data/demo-store';
import { proposalApi } from '../../data/proposal-api';
import { KeywordProposalsPage } from './page';

/** Mount the page on the demo provider. */
function mount(path = '/admin/keyword-proposals') {
  render(<AppProviders><MemoryRouter initialEntries={[path]}><KeywordProposalsPage/></MemoryRouter></AppProviders>);
}

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'demo'); resetDemo(); vi.restoreAllMocks(); });

describe('keyword proposals page', () => {
  it('lists pending proposals with topic links and approves the chosen sources', async () => {
    const user = userEvent.setup(), proposal = demoSnapshot().proposals.find(p => p.status === 'PENDING')!, approve = vi.spyOn(proposalApi('demo'), 'approve');
    mount();
    const row = (await screen.findByText(proposal.query)).closest('tr')!;
    expect(within(row).getByRole('link', { name: proposal.topic_name })).toHaveAttribute('href', `/admin/topics/${proposal.topic_id}`);
    await user.click(within(row).getByLabelText(`TikTok for ${proposal.query}`));
    await user.click(within(row).getByRole('button', { name: `Approve ${proposal.query}` }));
    await waitFor(() => expect(approve).toHaveBeenCalledWith(proposal.id, ['threads', 'youtube', 'facebook'], 0));
    expect(await screen.findByText(`Approved “${proposal.query}” for Threads, YouTube, Facebook.`)).toBeVisible();
    await waitFor(() => expect(screen.queryByText(proposal.query)).not.toBeInTheDocument());
  });

  it('preselects every keyword source, Facebook included', async () => {
    const user = userEvent.setup(), proposal = demoSnapshot().proposals.find(p => p.status === 'PENDING')!, approve = vi.spyOn(proposalApi('demo'), 'approve');
    mount();
    const row = (await screen.findByText(proposal.query)).closest('tr')!;
    expect(within(row).getByLabelText(`Facebook for ${proposal.query}`)).toBeChecked();
    await user.click(within(row).getByRole('button', { name: `Approve ${proposal.query}` }));
    await waitFor(() => expect(approve).toHaveBeenCalledWith(proposal.id, ['threads', 'tiktok', 'youtube', 'facebook'], 0));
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
    expect(screen.queryByText('Expiry policy')).not.toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Settings' }));
    expect(await screen.findByText('Expiry policy')).toBeVisible();
  });

  it('opens the Settings tab directly from the URL', async () => {
    mount('/admin/keyword-proposals?tab=settings');
    expect(await screen.findByRole('tab', { name: 'Settings', selected: true })).toBeVisible();
    expect(await screen.findByText('Expiry policy')).toBeVisible();
  });
});
