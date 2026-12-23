import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setTopicDomain } from '../../data/analytics-api';
import { topicDomain } from '../../data/topics';
import { DomainBadge, domainLabel } from './domains';

describe('topic domain (ADR-0047)', () => {
  it('uses the override, then the domain fixed with the identity', () => {
    const override = { value: 'NEWS' as const, updated_at: '2026-12-06T01:00:00Z' };
    expect(topicDomain({ domain: 'DRAMA', domain_override: override })).toBe('NEWS');
    expect(topicDomain({ domain: 'DRAMA', domain_override: null })).toBe('DRAMA');
    expect(topicDomain({ domain: null, domain_override: null })).toBeNull();
  });

  it('labels domains and marks topics without one', () => {
    expect([domainLabel('SPORTS'), domainLabel(null), domainLabel('X')]).toEqual(['Sports', 'Unclassified', 'X']);
    const { rerender } = render(<DomainBadge domain="ECONOMY"/>);
    expect(screen.getByText('Economy & finance')).toBeTruthy();
    rerender(<DomainBadge domain={null}/>);
    expect(screen.getByText('Unclassified')).toBeTruthy();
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
