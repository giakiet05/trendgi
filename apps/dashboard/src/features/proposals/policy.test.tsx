import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';
import { MemoryRouter } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { resetDemo } from '../../data/demo-store';
import { proposalApi } from '../../data/proposal-api';
import { archiveRetentionRemaining, formatRemaining, keywordLifecycleLines, keywordTtlInfo, proposalTtlInfo } from '../scrapers/keyword-lifecycle';
import type { Keyword } from '../../data/contracts';
import { KeywordPolicyPanel } from './policy';

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'demo'); resetDemo(); });

describe('keyword expiry policy', () => {
  it('edits and saves the policy with its revision', async () => {
    const user = userEvent.setup(), before = await proposalApi('demo').policy();
    render(<AppProviders><MemoryRouter><KeywordPolicyPanel/></MemoryRouter></AppProviders>);
    const ttl = await screen.findByLabelText(/Topic keyword TTL/);
    await user.clear(ttl);
    await user.type(ttl, '48');
    await user.selectOptions(screen.getByLabelText(/Action when a keyword expires/), 'NOTIFY');
    await user.click(screen.getByLabelText(/Enable LLM auto-approve for live proposals/));
    const minScore = screen.getByLabelText(/Auto-approve minimum LLM score/);
    await user.clear(minScore);
    await user.type(minScore, '85');
    await user.click(screen.getByRole('button', { name: /Save policy/ }));
    expect(await screen.findByText('Policy saved.')).toBeVisible();
    await waitFor(async () => {
      const after = await proposalApi('demo').policy();
      expect([after.keyword_ttl_hours, after.action, after.auto_approve, after.auto_approve_min_score, after.revision]).toEqual([48, 'NOTIFY', true, 85, before.revision + 1]);
    });
  });

  it('computes TTL, remaining countdown and archive retention labels', () => {
    const now = new Date('2026-12-02T12:00:00Z');
    expect(formatRemaining('2026-12-02T14:30:00Z', now)).toBe('2h 30m left');
    expect(formatRemaining('2026-12-04T15:00:00Z', now)).toBe('2d 3h left');
    expect(formatRemaining('2026-12-02T11:59:00Z', now)).toBe('Expired');
    expect(proposalTtlInfo({ status: 'PENDING', created_at: '2026-12-02T00:00:00Z' }, { proposal_ttl_hours: 24 }, now))
      .toMatchObject({ ttl: '24h', remaining: '12h left' });
    expect(keywordTtlInfo({
      origin: { type: 'TOPIC', topic_id: 't1' }, is_active: true, created_at: '2026-12-01T00:00:00Z', activated_at: '2026-12-02T06:00:00Z',
    }, { keyword_ttl_hours: 24 }, now)).toMatchObject({ ttl: '24h', remaining: '18h left' });
    expect(keywordTtlInfo({
      origin: { type: 'USER', topic_id: null }, is_active: true, created_at: '2026-12-01T00:00:00Z', expires_at: null,
    }, { keyword_ttl_hours: 24 }, now)).toMatchObject({ ttl: 'No expiry', remaining: '—' });
    expect(archiveRetentionRemaining('2026-12-01T12:00:00Z', 7, now)).toBe('Deletes in 6d');
    expect(archiveRetentionRemaining('2026-12-01T12:00:00Z', 0, now)).toBe('Kept indefinitely');
  });

  it('explains why the sweep stopped or flagged a keyword', () => {
    const base: Keyword = { id: 'k', source: 'tiktok', query: 'ecco', is_active: false, origin: { type: 'TOPIC', topic_id: 't' },
      created_at: '2026-11-30T00:00:00Z', updated_at: '2026-11-30T00:00:00Z' };
    expect(keywordLifecycleLines({ ...base, disabled_reason: 'EMPTY_CRAWLS', empty_crawls: 4, items_into_topic: 2 }))
      .toEqual(['Stopped: recent crawls found nothing for its topic', '2 items into topic · 4 empty crawls in a row']);
    expect(keywordLifecycleLines({ ...base, is_active: true, flagged_reason: 'TTL' })).toEqual(['Flagged: time to live reached']);
    expect(keywordLifecycleLines({ ...base, is_active: true, origin: { type: 'USER', topic_id: null } })).toEqual([]);
  });
});

describe('LLM-assisted review', () => {
  it('lists reviewed pending proposals best score first with the LLM reason', async () => {
    const { updateDemo, demoSnapshot } = await import('../../data/demo-store');
    const { KeywordProposalsPage } = await import('./page');
    const pending = demoSnapshot().proposals.filter(proposal => proposal.status === 'PENDING');
    const last = pending[pending.length - 1];
    updateDemo(state => {
      const target = state.proposals.find(proposal => proposal.id === last.id)!;
      target.review = { decision: 'APPROVE', score: 88, reason: 'Cụ thể và mới.', flags: { specific: true, novel: true, searchable: true, safe: true }, model: 'gpt-6-luna' };
    });
    render(<AppProviders><MemoryRouter initialEntries={['/admin/keyword-proposals']}><KeywordProposalsPage/></MemoryRouter></AppProviders>);
    expect(await screen.findByText('LLM suggests approve · 88')).toBeVisible();
    const rows = screen.getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent(last.query);
    expect(rows[0]).toHaveTextContent('Cụ thể và mới.');
  });

  it('marks proposals approved by LLM with an Approved by LLM badge', async () => {
    const { updateDemo, demoSnapshot } = await import('../../data/demo-store');
    const { KeywordProposalsPage } = await import('./page');
    const targetId = demoSnapshot().proposals[0].id;
    updateDemo(state => {
      const target = state.proposals.find(proposal => proposal.id === targetId)!;
      target.status = 'APPROVED';
      target.decided_at = '2026-12-03T01:00:00Z';
      target.decided_by = 'LLM';
    });
    render(<AppProviders><MemoryRouter initialEntries={['/admin/keyword-proposals?status=APPROVED']}><KeywordProposalsPage/></MemoryRouter></AppProviders>);
    expect(await screen.findByText('Approved by LLM')).toBeVisible();
  });
});

describe('document parts', () => {
  it('lists non-empty parts in compose order with hashtags last', async () => {
    const { documentPartRows } = await import('../pipeline/documents');
    expect(documentPartRows({ title: 'Giá vàng', text: null, transcript: 'lời', ocr: '', hashtags: ['#vang', '#sjc'] }))
      .toEqual([{ part: 'title', text: 'Giá vàng' }, { part: 'transcript', text: 'lời' }, { part: 'tags', text: '#vang #sjc' }]);
  });
});
