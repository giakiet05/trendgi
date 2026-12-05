import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { MemoryRouter } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { demoSnapshot, resetDemo } from '../../data/demo-store';
import { activeTopicQueries, TopicScraperKeywords } from './topic-keywords';
import type { Keyword } from '../../data/contracts';

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'demo'); resetDemo(); });

describe('topic scraper keywords', () => {
  it('lists the keywords of the topic on every source, with links to the scraper pages', async () => {
    const topicId = demoSnapshot().keywords.find(k => k.origin.type === 'TOPIC')!.origin.topic_id!;
    const own = demoSnapshot().keywords.filter(k => k.origin.topic_id === topicId);
    render(<AppProviders><MemoryRouter><TopicScraperKeywords topicId={topicId}/></MemoryRouter></AppProviders>);
    const rows = await screen.findAllByRole('row');
    expect(rows).toHaveLength(own.length + 1);
    expect(within(rows[1]).getByRole('link')).toHaveAttribute('href', expect.stringMatching(/^\/admin\/scrapers\/\w+\?section=keywords/));
  });

  it('groups active queries across sources, oldest first', () => {
    const keyword = (query: string, source: Keyword['source'], activated: string, active = true): Keyword => ({ id: `${query}-${source}`, source, query, is_active: active,
      origin: { type: 'TOPIC', topic_id: 't1' }, created_at: '2026-12-01T00:00:00Z', activated_at: activated, updated_at: activated });
    const grouped = activeTopicQueries([keyword('b', 'threads', '2026-12-03T00:00:00Z'), keyword('a', 'tiktok', '2026-12-02T00:00:00Z'),
      keyword('b', 'youtube', '2026-12-01T00:00:00Z'), keyword('c', 'threads', '2026-11-01T00:00:00Z', false)]);
    expect(grouped).toEqual([{ query: 'b', sources: ['threads', 'youtube'], since: '2026-12-01T00:00:00Z' }, { query: 'a', sources: ['tiktok'], since: '2026-12-02T00:00:00Z' }]);
  });
});
