import { v7 as uuid } from 'uuid';
import { ApiError, queryString, request, requestPage } from './client';
import { demoSnapshot, updateDemo } from './demo-store';
import { demoPage, type ListQuery } from './scraper-api';
import type { DataMode, KeywordPolicy, KeywordPolicyInput, KeywordProposal, KeywordSource, Page } from './contracts';

/** ProposalApi: the Processor proposes keywords from topics; admins decide them through the Backend. */
export interface ProposalApi {
  list(query: ListQuery, signal?: AbortSignal): Promise<Page<KeywordProposal>>;
  /**
   * Approve for the chosen sources. `replace` names active queries of the topic to turn off first (the admin's
   * choice when the topic is at its keyword cap); without it the server replaces the oldest ones.
   */
  approve(id: string, sources: KeywordSource[], revision: number, replace?: string[]): Promise<KeywordProposal>;
  reject(id: string, revision: number): Promise<KeywordProposal>;
  /** Move an expired (archived) live proposal back to PENDING with a fresh TTL. */
  restore(id: string, revision: number): Promise<KeywordProposal>;
  /** Read the keyword expiry and review policy. */
  policy(signal?: AbortSignal): Promise<KeywordPolicy>;
  /** Replace the policy with compare-and-set on its revision. */
  updatePolicy(input: KeywordPolicyInput, revision: number): Promise<KeywordPolicy>;
}

/** Defaults the server seeds (plan v0.9 3.13, 3.14); demo mode keeps its own copy in memory. */
export const defaultKeywordPolicy: KeywordPolicyInput = {
  proposal_ttl_hours: 24, expire_proposals_when_topic_inactive: true, keyword_ttl_hours: 24,
  user_keyword_default_ttl_hours: null, keyword_after_topic_inactive_hours: 24, keyword_max_empty_crawls: 4,
  action: 'ARCHIVE', keyword_archive_retention_days: 7, proposal_archive_retention_days: 7,
  renewal_min_natural_items: 3, max_keywords_per_topic: 3, max_topic_keywords: 30, sweep_enabled: true,
  auto_approve: false, auto_approve_min_score: 80, auto_approve_sources: ['threads', 'tiktok', 'youtube', 'facebook'],
};
let demoPolicy: Omit<KeywordPolicy, 'active_topic_keywords'> = { ...defaultKeywordPolicy, revision: 0, updated_at: new Date(0).toISOString() };

/** Demo policy with its topic keywords in use, counted like the server: one per query, whatever its sources. */
function demoPolicyView(): KeywordPolicy {
  const active = demoSnapshot().keywords.filter(keyword => keyword.is_active && keyword.origin.type === 'TOPIC');
  return { ...structuredClone(demoPolicy), active_topic_keywords: new Set(active.map(keyword => keyword.query)).size };
}

const root = '/api/v1/admin/keyword-proposals';

/** Read one success envelope's data. */
async function resource<T>(path: string, init?: RequestInit): Promise<T> { return (await request<T>(path, init)).data; }

const live: ProposalApi = {
  list: (query, signal) => requestPage(`${root}?${queryString(query)}`, signal),
  approve: (id, sources, revision, replace) => resource(`${root}/${encodeURIComponent(id)}/approve`, { method: 'POST', body: JSON.stringify({ sources, expected_revision: revision, ...(replace?.length ? { replace_queries: replace } : {}) }) }),
  reject: (id, revision) => resource(`${root}/${encodeURIComponent(id)}/reject`, { method: 'POST', body: JSON.stringify({ expected_revision: revision }) }),
  restore: (id, revision) => resource(`${root}/${encodeURIComponent(id)}/restore`, { method: 'POST', body: JSON.stringify({ expected_revision: revision }) }),
  policy: signal => resource(`${root}/policy`, { signal }),
  updatePolicy: (input, revision) => resource(`${root}/policy`, { method: 'PUT', body: JSON.stringify({ ...input, expected_revision: revision }) }),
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
      if (existing) {
        if (!existing.is_active) {
          existing.is_active = true;
          existing.activated_at = now;
          existing.archived_at = null;
          existing.disabled_at = null;
          existing.disabled_reason = null;
          existing.flagged_reason = null;
          existing.empty_crawls = 0;
          existing.updated_at = now;
          return { source, keyword_id: existing.id, created: false, reactivated: true };
        }
        return { source, keyword_id: existing.id, created: false, reactivated: false };
      }
      const keyword = { id: uuid(), source, query: proposal.query, is_active: true, activated_at: now, origin: { type: 'TOPIC' as const, topic_id: proposal.topic_id, topic_name: proposal.topic_name }, created_at: now, updated_at: now };
      state.keywords.push(keyword);
      return { source, keyword_id: keyword.id, created: true, reactivated: false };
    });
    proposal.status = status;
    proposal.decided_at = now;
    proposal.decided_by = 'ADMIN';
    proposal.revision += 1;
    result = structuredClone(proposal);
  });
  return result!;
}

/**
 * Apply the per-topic keyword cap like the server before a demo approval: turn off the chosen active queries of
 * the proposal's topic, then the oldest ones while the topic would still exceed `max_keywords_per_topic`.
 */
function replaceTopicQueries(proposal: KeywordProposal, chosen: string[]) {
  updateDemo(state => {
    const own = state.keywords.filter(keyword => keyword.is_active && keyword.origin.topic_id === proposal.topic_id);
    if (own.some(keyword => keyword.query === proposal.query)) return;
    const since = (query: string) => Math.min(...own.filter(keyword => keyword.query === query).map(keyword => Date.parse(keyword.activated_at ?? keyword.created_at)));
    const queries = [...new Set(own.map(keyword => keyword.query))].sort((a, b) => since(a) - since(b) || a.localeCompare(b));
    const unknown = chosen.find(query => !queries.includes(query));
    if (unknown) throw new ApiError('VALIDATION_FAILED', 'Choose active keywords of this topic.', [{ field: 'replace_queries', message: `"${unknown}" is not an active keyword of this topic` }], undefined, 422);
    const replaced = queries.filter(query => chosen.includes(query));
    for (const query of queries) if (queries.length - replaced.length >= demoPolicy.max_keywords_per_topic && !replaced.includes(query)) replaced.push(query);
    const now = new Date().toISOString();
    for (const keyword of own) if (replaced.includes(keyword.query)) Object.assign(keyword, { is_active: false, archived_at: now, disabled_at: now, disabled_reason: 'REPLACED', flagged_reason: null, updated_at: now });
  });
}

const demo: ProposalApi = {
  list: async query => {
    // Like the server: without `filter[namespace]` only live proposals (no namespace) are listed (ADR-0038).
    const namespace = query['filter[namespace]'] || null;
    const items = demoSnapshot().proposals.filter(proposal => (proposal.namespace ?? null) === namespace && (!query['filter[status]'] || proposal.status === query['filter[status]']));
    if (query.sort !== '-review_score') return demoPage(items, query, '-created_at');
    // Highest LLM score first, unreviewed last, then newest first (the server's order).
    const ranked = [...items].sort((a, b) => (b.review?.score ?? -1) - (a.review?.score ?? -1) || b.created_at.localeCompare(a.created_at));
    const number = Math.max(1, Number(query['page[number]']) || 1), size = Math.max(1, Math.min(100, Number(query['page[size]']) || 20));
    return { items: ranked.slice((number - 1) * size, number * size), page: { number, size, total_items: ranked.length, total_pages: Math.ceil(ranked.length / size) } };
  },
  approve: async (id, sources, revision, replace = []) => {
    if (!sources.length) throw new ApiError('VALIDATION_FAILED', 'Choose at least one source.', [{ field: 'sources', message: 'must contain at least one source' }], undefined, 422);
    const proposal = demoSnapshot().proposals.find(entry => entry.id === id);
    if (proposal?.status === 'PENDING' && proposal.revision === revision) replaceTopicQueries(proposal, replace);
    return decide(id, revision, 'APPROVED', sources);
  },
  reject: async (id, revision) => decide(id, revision, 'REJECTED'),
  restore: async (id, revision) => {
    let result: KeywordProposal | undefined;
    updateDemo(state => {
      const proposal = state.proposals.find(entry => entry.id === id);
      if (!proposal) throw new ApiError('KEYWORD_PROPOSAL_NOT_FOUND', 'The keyword proposal was not found.', [], undefined, 404);
      if (proposal.revision === revision + 1 && proposal.status === 'PENDING') { result = structuredClone(proposal); return; }
      if (proposal.revision !== revision || proposal.status !== 'EXPIRED') throw new ApiError('KEYWORD_PROPOSAL_CONFLICT', 'The keyword proposal cannot be restored.', [], undefined, 409);
      proposal.status = 'PENDING';
      proposal.decided_at = null;
      proposal.expired_reason = null;
      proposal.restored_at = new Date().toISOString();
      proposal.revision += 1;
      result = structuredClone(proposal);
    });
    return result!;
  },
  policy: async () => demoPolicyView(),
  updatePolicy: async (input, revision) => {
    if (revision !== demoPolicy.revision) throw new ApiError('KEYWORD_PROPOSAL_CONFLICT', 'The keyword policy changed; reload and try again.', [], undefined, 409);
    demoPolicy = { ...input, revision: revision + 1, updated_at: new Date().toISOString() };
    return demoPolicyView();
  },
};

/** Select the live API in hybrid mode and synthetic data in demo mode; failures never fall back. */
export function proposalApi(mode: DataMode): ProposalApi { return mode === 'demo' ? demo : live; }
