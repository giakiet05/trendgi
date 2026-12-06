import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setTopicDomain } from '../../data/analytics-api';
import type { Topic, Trend } from '../../data/contracts';
import { filterTopics } from '../topics/pages';
import { filterTrends } from '../trends/pages';
import { DomainBadge, domainLabel, matchesDomain, topicDomain, UNCLASSIFIED_DOMAIN } from './domains';
import { topicCategory } from './parts';

/** A listed topic with only the fields the domain logic and list filters read. */
function topic(id: string, fields: Partial<Topic> = {}): Topic {
  return { id, name: id, keywords: [], sources: { news: 1 }, size: 1, observations: [], lifecycle_status: 'ACTIVE',
    analysis: { name: id, summary: null, coherence: 'COHERENT', coherence_probabilities: {}, scope: 'EVENT', flagged: false, model: 'm', analyzed_at: '2026-12-06T00:00:00Z' },
    category_override: null, domain_override: null, ...fields } as Topic;
}

const analysis = (scope: string, domain: string | null, flagged = false) =>
  ({ name: 'x', summary: null, coherence: 'COHERENT', coherence_probabilities: {}, scope, domain, flagged, model: 'm', analyzed_at: '2026-12-06T00:00:00Z' }) as Topic['analysis'];

/** Fixture of plan v0.9.1 3.13: labelled, overridden, intersecting, unclassified (legacy) and noise topics. */
const fixture = [
  topic('gold', { analysis: analysis('GENERAL', 'ECONOMY') }),
  // Intersecting case: a celebrity arrested is NEWS by rule 1 even though the LLM said DRAMA; the override wins.
  topic('arrest', { analysis: analysis('EVENT', 'DRAMA'), domain_override: { value: 'NEWS', updated_at: '2026-12-06T01:00:00Z' } }),
  topic('quarrel', { analysis: analysis('EVENT', 'DRAMA') }),
  topic('legacy', { analysis: analysis('EVENT', null) }),
  topic('unanalyzed', { analysis: null }),
  topic('ads', { analysis: analysis('NOISE', 'LIFESTYLE') }),
  topic('incoherent', { analysis: analysis('EVENT', 'SPORTS', true) }),
  topic('rescued', { analysis: analysis('NOISE', 'TECH'), category_override: { value: 'EVENT', updated_at: '2026-12-06T02:00:00Z' } }),
];

describe('topic domain (plan v0.9.1 3.13, ADR-0047)', () => {
  it('uses the override, then the LLM answer, and drops it while the topic is NOISE', () => {
    const byId = Object.fromEntries(fixture.map(entry => [entry.id, topicDomain(entry)]));
    expect(byId).toEqual({ gold: 'ECONOMY', arrest: 'NEWS', quarrel: 'DRAMA', legacy: null, unanalyzed: null, ads: null, incoherent: null, rescued: 'TECH' });
  });

  it('filters topic lists by domain, with legacy and unanalyzed topics under Unclassified', () => {
    const ids = (domain: string) => filterTopics(fixture, [], new URLSearchParams({ domain })).map(entry => entry.id).sort();
    expect(ids('NEWS')).toEqual(['arrest']);
    expect(ids('DRAMA')).toEqual(['quarrel']);
    expect(ids('TECH')).toEqual(['rescued']);
    expect(ids('LIFESTYLE')).toEqual([]);
    expect(ids(UNCLASSIFIED_DOMAIN)).toEqual(['legacy', 'unanalyzed']);
    expect(filterTopics(fixture, [], new URLSearchParams())).toHaveLength(fixture.length);
  });

  it('filters trends by the current domain of their topic', () => {
    const trends = [{ id: 't-gold', topic_id: 'gold' }, { id: 't-arrest', topic_id: 'arrest' }, { id: 't-gone', topic_id: 'missing' }]
      .map(entry => ({ ...entry, title: entry.id, status: 'RISING', observations: [], updated_at: '2026-12-06T00:00:00Z', analysis: null }) as unknown as Trend);
    const ids = (domain: string) => filterTrends(trends, [], new URLSearchParams({ domain }), fixture).map(entry => entry.id);
    expect(ids('ECONOMY')).toEqual(['t-gold']);
    expect(ids('NEWS')).toEqual(['t-arrest']);
    expect(ids('DRAMA')).toEqual([]);
    expect(filterTrends(trends, [], new URLSearchParams(), fixture)).toHaveLength(3);
    expect(matchesDomain(undefined, 'NEWS')).toBe(false);
  });

  it('never changes the category when the domain changes', () => {
    const arrest = fixture[1];
    const reset: Topic = { ...arrest, domain_override: null };
    expect(topicCategory(arrest)).toBe(topicCategory(reset));
  });

  it('labels domains and shows no badge on noise topics', () => {
    expect([domainLabel('SPORTS'), domainLabel(null), domainLabel('X')]).toEqual(['Sports', 'Unclassified', 'X']);
    const { container, rerender } = render(<DomainBadge topic={fixture[0]}/>);
    expect(screen.getByText('Economy & finance')).toBeTruthy();
    rerender(<DomainBadge topic={fixture[3]}/>);
    expect(screen.getByText('Unclassified')).toBeTruthy();
    rerender(<DomainBadge topic={fixture[5]}/>);
    expect(container.textContent).toBe('');
  });
});

describe('domain override request', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('sends PATCH /topics/:id/domain and returns the stored override', async () => {
    const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () => new Response(JSON.stringify({ success: true, meta: {},
      data: { topic_id: 'a/b', domain_override: { value: 'DRAMA', updated_at: '2026-12-06T00:00:00Z' } } }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);
    const override = await setTopicDomain('hybrid', 'a/b', 'DRAMA');
    expect(override?.value).toBe('DRAMA');
    const [url, init] = fetchMock.mock.calls[0];
    expect([url, init?.method, init?.body]).toEqual(['/api/v1/admin/analytics/topics/a%2Fb/domain', 'PATCH', JSON.stringify({ domain: 'DRAMA' })]);
  });
});
