import { beforeEach, describe, expect, it, vi } from 'vitest';
import { demoSnapshot, resetDemo, updateDemo } from './demo-store';
import { proposalApi } from './proposal-api';

beforeEach(() => { localStorage.clear(); resetDemo(); vi.restoreAllMocks(); });

describe('demo keyword proposal provider', () => {
  it('lists pending proposals only from coherent event topics', async () => {
    const page = await proposalApi('demo').list({ 'filter[status]': 'PENDING' }), state = demoSnapshot();
    expect(page.items.length).toBe(3);
    for (const proposal of state.proposals) {
      const topic = state.topics.find(t => t.id === proposal.topic_id)!;
      expect(topic.analysis).toMatchObject({ coherence: 'COHERENT', scope: 'EVENT', flagged: false });
      expect(proposal.topic_name).toBe(topic.analysis!.name);
    }
  });

  it('approves into active topic keywords, links existing ones and replays safely', async () => {
    const api = proposalApi('demo'), proposal = demoSnapshot().proposals.find(p => p.status === 'PENDING')!;
    updateDemo(state => { state.keywords.push({ id: 'existing-tiktok', source: 'tiktok', query: proposal.query, is_active: false, origin: { type: 'USER', topic_id: null }, created_at: state.updated_at, updated_at: state.updated_at }); });
    const approved = await api.approve(proposal.id, ['threads', 'tiktok'], 0);
    expect(approved).toMatchObject({ status: 'APPROVED', revision: 1 });
    expect(approved.keywords).toEqual([
      { source: 'threads', keyword_id: expect.any(String), created: true, reactivated: false },
      { source: 'tiktok', keyword_id: 'existing-tiktok', created: false, reactivated: true },
    ]);
    expect(demoSnapshot().keywords.find(k => k.id === 'existing-tiktok')?.is_active).toBe(true);
    const created = demoSnapshot().keywords.find(k => k.id === approved.keywords[0].keyword_id)!;
    expect(created).toMatchObject({ source: 'threads', query: proposal.query, is_active: true, origin: { type: 'TOPIC', topic_id: proposal.topic_id } });
    const before = demoSnapshot().keywords.length;
    expect((await api.approve(proposal.id, ['threads'], 0)).revision).toBe(1);
    expect(demoSnapshot().keywords.length).toBe(before);
    await expect(api.reject(proposal.id, 1)).rejects.toMatchObject({ code: 'KEYWORD_PROPOSAL_CONFLICT', status: 409 });
  });

  it('rejects with revision checks and requires a source to approve', async () => {
    const api = proposalApi('demo'), proposal = demoSnapshot().proposals.find(p => p.status === 'PENDING')!;
    await expect(api.approve(proposal.id, [], 0)).rejects.toMatchObject({ code: 'VALIDATION_FAILED' });
    await expect(api.reject(proposal.id, 2)).rejects.toMatchObject({ code: 'KEYWORD_PROPOSAL_CONFLICT' });
    expect(await api.reject(proposal.id, 0)).toMatchObject({ status: 'REJECTED', revision: 1, keywords: [] });
    await expect(api.reject('missing', 0)).rejects.toMatchObject({ code: 'KEYWORD_PROPOSAL_NOT_FOUND' });
  });

  it('sends the live contract', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ success: true, data: { id: 'p1' }, meta: {} }), { status: 200 }));
    await proposalApi('hybrid').approve('p1', ['youtube'], 3);
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe('/api/v1/admin/keyword-proposals/p1/approve');
    expect(JSON.parse(String(init?.body))).toEqual({ sources: ['youtube'], expected_revision: 3 });
    fetch.mockResolvedValue(new Response(JSON.stringify({ success: true, data: [], meta: { page: { number: 1, size: 20, total_items: 0, total_pages: 0 } } }), { status: 200 }));
    await proposalApi('hybrid').list({ 'filter[status]': 'PENDING', 'page[number]': 1 });
    expect(fetch.mock.calls[1][0]).toBe('/api/v1/admin/keyword-proposals?filter%5Bstatus%5D=PENDING&page%5Bnumber%5D=1');
  });
});
