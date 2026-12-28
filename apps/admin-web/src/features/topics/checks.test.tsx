import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { applyActionPlan, reinstateTopicAction } from '../../data/analytics-api';
import type { TopicCheck } from '../../data/contracts';
import { createDemoState } from '../../data/fixtures';
import { AppProviders } from '../../app/context';
import { CheckRows, likeliestAnswer, RemovedNotice } from './checks';

const check = (values: Partial<TopicCheck>): TopicCheck => ({ id: 'c', kind: 'MATTER', at: '2026-11-04T05:00:00Z', outcome: 'KEPT', signals: ['SCHEDULED'], probabilities: null, sampled: null, posts: null,
  similarity: null, shared: null, other: null, survivor: true, undone_at: null, ...values });

afterEach(() => { vi.unstubAllGlobals(); });

describe('topic checks', () => {
  it('shows the question, the result and the likeliest answer', () => {
    render(<MemoryRouter><CheckRows checks={[
      check({ id: 'a', outcome: 'REMOVED', signals: ['CLUSTER_DROPPED'], probabilities: { MORE_THAN_HALF: .02, THIRD_TO_HALF: .05, UNDER_THIRD: .93 }, sampled: 30, posts: 657 }),
      check({ id: 'b', kind: 'PAIR', outcome: 'MERGED', signals: [], probabilities: { SAME: .88, PART: .1, DIFFERENT: .02 }, similarity: .91, shared: .4, other: { id: 't2', name: 'Story two' }, undone_at: '2026-11-05T05:00:00Z' }),
    ]}/></MemoryRouter>);
    const [matter, pair] = screen.getAllByRole('row').slice(1);
    expect(matter).toHaveTextContent('Taken down');
    expect(matter).toHaveTextContent('under a third on topic (93%)');
    expect(matter).toHaveTextContent('Its main cluster was dropped 30 of 657 posts read');
    expect(pair).toHaveTextContent('same story (88%)');
    expect(pair).toHaveTextContent('91% alike 40% of posts in common');
    expect(pair).toHaveTextContent('Undone');
    expect(screen.getByRole('link', { name: 'Story two' })).toHaveAttribute('href', '/admin/topics/t2');
  });

  it('tells which topic is part of which from the page it is shown on', () => {
    const merged = { kind: 'PAIR' as const, outcome: 'MERGED' as const, signals: [], probabilities: { SAME: .1, FIRST_IN_SECOND: 0, SECOND_IN_FIRST: .85, DIFFERENT: .05 }, other: { id: 't2', name: 'Story two' } };
    render(<MemoryRouter><CheckRows checks={[check({ ...merged, id: 'a', survivor: true }), check({ ...merged, id: 'b', survivor: false })]}/></MemoryRouter>);
    const [kept, gone] = screen.getAllByRole('row').slice(1);
    expect(kept).toHaveTextContent('the other is part of this topic (85%)');
    expect(gone).toHaveTextContent('this topic is part of the other (85%)');
  });

  it('labels a check raised by the names, asked or not, merged or held', () => {
    const named = { kind: 'NAME' as const, signals: ['IDENTICAL_NAME'], probabilities: {}, other: { id: 't2', name: 'Story two' } };
    render(<MemoryRouter><CheckRows checks={[check({ ...named, id: 'a', outcome: 'MERGED' }), check({ ...named, id: 'b', outcome: 'HELD', signals: [], probabilities: { SAME: .9 } })]}/></MemoryRouter>);
    const [merged, held] = screen.getAllByRole('row').slice(1);
    expect(merged).toHaveTextContent('Same story by name as Story two');
    expect(merged).toHaveTextContent('Both have the same name');
    expect(held).toHaveTextContent('Not merged: an admin edited one of them');
  });

  it('copes with a check the LLM did not answer and an empty history', () => {
    expect(likeliestAnswer(check({ outcome: 'FAILED' }))).toBeNull();
    render(<MemoryRouter><CheckRows checks={[]}/></MemoryRouter>);
    expect(screen.getByText('Not checked yet')).toBeInTheDocument();
  });
});

describe('a topic the review step took down', () => {
  const view = (removed: Parameters<typeof RemovedNotice>[0]['topic']['removed']) => render(<AppProviders><MemoryRouter><RemovedNotice topic={{ id: 't1', removed }}/></MemoryRouter></AppProviders>);

  it('links to the topic it was merged into and offers to bring it back', async () => {
    view({ reason: 'DUPLICATE', into: 't2', at: '2026-11-04T05:00:00Z' });
    expect(screen.getByRole('link', { name: 'Open the other topic' })).toHaveAttribute('href', '/admin/topics/t2');
    const fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ success: true, data: null, meta: {} })));
    vi.stubGlobal('fetch', fetchMock);
    await userEvent.click(screen.getByRole('button', { name: /Bring back/ }));
    await waitFor(() => expect(fetchMock.mock.calls.map(([url, init]) => [url, init?.method])).toContainEqual(['/api/v1/admin/analytics/topics/t1/reinstate', 'POST']));
  });

  it('shows nothing for a topic that is still up, and clears the mark when brought back', () => {
    const { container } = view(null);
    expect(container).toBeEmptyDOMElement();
    const state = createDemoState(), topic = state.topics[0], plan = reinstateTopicAction(topic.id);
    topic.removed = { reason: 'OFF_MATTER', into: null, at: '2026-11-04T05:00:00Z' };
    expect(plan.path).toBe(`/api/v1/admin/analytics/topics/${topic.id}/reinstate`);
    expect(applyActionPlan(state, plan).topics[0].removed).toBeNull();
  });
});
