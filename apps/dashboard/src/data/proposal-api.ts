import { v7 as uuid } from 'uuid';
import { ApiError, queryString, request, requestPage } from './client';
import { demoSnapshot, updateDemo } from './demo-store';
import { demoPage, type ListQuery } from './scraper-api';
import type { DataMode, KeywordProposal, KeywordSource, Page } from './contracts';

/** ProposalApi: the Processor proposes keywords from topics; admins decide them through the Backend. */
export interface ProposalApi {
  list(query: ListQuery, signal?: AbortSignal): Promise<Page<KeywordProposal>>;
  approve(id: string, sources: KeywordSource[], revision: number): Promise<KeywordProposal>;
  reject(id: string, revision: number): Promise<KeywordProposal>;
}

const root = '/api/v1/admin/keyword-proposals';

/** Read one success envelope's data. */
async function resource<T>(path: string, init?: RequestInit): Promise<T> { return (await request<T>(path, init)).data; }

const live: ProposalApi = {
  list: (query, signal) => requestPage(`${root}?${queryString(query)}`, signal),
  approve: (id, sources, revision) => resource(`${root}/${encodeURIComponent(id)}/approve`, { method: 'POST', body: JSON.stringify({ sources, expected_revision: revision }) }),
  reject: (id, revision) => resource(`${root}/${encodeURIComponent(id)}/reject`, { method: 'POST', body: JSON.stringify({ expected_revision: revision }) }),
};

/**
 * Apply one decision to a demo proposal with the server's rules: only PENDING proposals at the
 * expected revision change, and replaying the decision that produced `revision + 1` is a no-op.
 */
function decide(id: string, revision: number, status: 'APPROVED' | 'REJECTED', sources: KeywordSource[] = []): KeywordProposal {
  let result: KeywordProposal | undefined;
  updateDemo(state => {
    const proposal = state.proposals.find(entry => entry.id === id);
    if (!proposal) throw new ApiError('KEYWORD_PROPOSAL_NOT_FOUND', 'The keyword proposal was not found.', [], undefined, 404);
    if (proposal.revision === revision + 1 && proposal.status === status) { result = structuredClone(proposal); return; }
    if (proposal.revision !== revision || proposal.status !== 'PENDING') throw new ApiError('KEYWORD_PROPOSAL_CONFLICT', 'The keyword proposal was already decided or its revision has changed.', [], undefined, 409);
    const now = new Date().toISOString();
    proposal.keywords = sources.map(source => {
      const existing = state.keywords.find(keyword => keyword.source === source && keyword.query === proposal.query);
      if (existing) return { source, keyword_id: existing.id, created: false };
      const keyword = { id: uuid(), source, query: proposal.query, is_active: true, origin: { type: 'TOPIC' as const, topic_id: proposal.topic_id }, created_at: now, updated_at: now };
      state.keywords.push(keyword);
      return { source, keyword_id: keyword.id, created: true };
    });
    proposal.status = status;
    proposal.decided_at = now;
    proposal.revision += 1;
    result = structuredClone(proposal);
  });
  return result!;
}

const demo: ProposalApi = {
  list: async query => demoPage(demoSnapshot().proposals.filter(proposal => !query['filter[status]'] || proposal.status === query['filter[status]']), query, '-created_at'),
  approve: async (id, sources, revision) => {
    if (!sources.length) throw new ApiError('VALIDATION_FAILED', 'Choose at least one source.', [{ field: 'sources', message: 'must contain at least one source' }], undefined, 422);
    return decide(id, revision, 'APPROVED', sources);
  },
  reject: async (id, revision) => decide(id, revision, 'REJECTED'),
};

/** Select the live API in hybrid mode and synthetic data in demo mode; failures never fall back. */
export function proposalApi(mode: DataMode): ProposalApi { return mode === 'demo' ? demo : live; }
