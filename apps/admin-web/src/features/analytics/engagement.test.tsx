import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';
import { AppProviders } from '../../app/context';
import type { EngagementSummary, Item } from '../../data/contracts';
import { demoList } from '../../data/demo-lists';
import { createDemoState } from '../../data/fixtures';
import { SpreadPanel } from '../topics/activity';
import { EngagementCell, EngagementPanel, TopCommentsPanel } from './engagement';
import { AnalyticsRows } from './list';

const sampleEngagement: EngagementSummary = {
  views_total: 160000,
  interactions_total: 1250,
  posts_total: 4,
  posts_with_metrics: 3,
  by_source: {
    tiktok: { posts: 2, posts_with_metrics: 2, views: 150000, interactions: 850 },
    youtube: { posts: 1, posts_with_metrics: 1, views: 10000, interactions: 400 },
    news: { posts: 1, posts_with_metrics: 0, views: null, interactions: null },
  },
  top_item_ids: ['item-top-1'],
};

const sampleItems: Item[] = [
  {
    id: 'item-top-1',
    source: 'youtube',
    title: 'Top engaged video',
    text: 'Detailed discussion',
    url: 'https://youtube.com/watch?v=abc',
    author: 'Channel A',
    published_at: '2026-12-06T08:00:00Z',
    collected_at: '2026-12-06T09:00:00Z',
    topic_id: 'topic-1',
    observations: [{ at: '2026-12-06T09:00:00Z', metrics: { views: 10000, likes: 350, comments: 50, shares: null } }],
    discovery: { method: 'SEED', target: 'yt', query: null },
    language: 'vi',
  },
];

describe('engagement display', () => {
  it('renders interactions and views in EngagementCell and em dash for News-only or missing', () => {
    const { rerender } = render(<EngagementCell engagement={sampleEngagement}/>);
    expect(screen.getByText(/1\.3k/i)).toBeTruthy();
    expect(screen.getByText(/160k views/i)).toBeTruthy();

    const newsOnly: EngagementSummary = {
      views_total: null,
      interactions_total: null,
      posts_total: 3,
      posts_with_metrics: 0,
      by_source: { news: { posts: 3, posts_with_metrics: 0, views: null, interactions: null } },
      top_item_ids: [],
    };
    rerender(<EngagementCell engagement={newsOnly}/>);
    expect(screen.getByText('—')).toBeTruthy();

    rerender(<EngagementCell engagement={null}/>);
    expect(screen.getByText('—')).toBeTruthy();
  });

  it('renders per-platform breakdown and top posts in EngagementPanel', () => {
    render(<MemoryRouter><EngagementPanel engagement={sampleEngagement} items={sampleItems}/></MemoryRouter>);
    expect(screen.getByText('Engagement')).toBeTruthy();
    expect(screen.getByText('By platform')).toBeTruthy();
    expect(screen.getByText('3 / 4')).toBeTruthy();
    expect(screen.getByText('Top engaged video')).toBeTruthy();
    expect(screen.getByText(/heavily dominated by TikTok views/)).toBeTruthy();
  });

  it('shows the Engagement column in the full trend list only', () => {
    const row = { ...demoList(createDemoState(), 'trends', new URLSearchParams(), 1).items[0], engagement: sampleEngagement };
    render(<AppProviders><MemoryRouter><AnalyticsRows collection="trends" rows={[row]}/></MemoryRouter></AppProviders>);
    expect(screen.getByText('Engagement')).toBeTruthy();
    expect(screen.getByText(/1\.3k/i)).toBeTruthy();
  });

  it('shows how a topic spreads without the obsolete Engagement change box', () => {
    render(<SpreadPanel dynamics={createDemoState().topics[2].dynamics}/>);
    expect(screen.getByText('How it spreads')).toBeTruthy();
    expect(screen.queryByText(/Engagement change/)).toBeNull();
  });

  it('renders anonymized top comments with platform badge and link to original post', () => {
    render(<TopCommentsPanel comments={[
      { id: 'c1', item_id: 'i1', source: 'youtube', text: 'Rất mong đợi tuyến metro hoạt động ổn định.', likes: 120, published_at: '2026-12-06T08:30:00Z', url: 'https://youtube.com/watch?v=abc' },
    ]}/>);
    expect(screen.getByText('Top comments')).toBeTruthy();
    expect(screen.getByText('Rất mong đợi tuyến metro hoạt động ổn định.')).toBeTruthy();
    expect(screen.getByText(/120 likes/)).toBeTruthy();
    expect(screen.getByText('Open original')).toBeTruthy();
  });
});
