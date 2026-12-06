import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';
import type { EngagementSummary, Item, Trend, TrendScore } from '../../data/contracts';
import { createDemoState } from '../../data/fixtures';
import { SpreadPanel } from '../trends/dynamics';
import { TrendTable } from '../trends/pages';
import { EngagementCell, EngagementPanel, ScoreBreakdownPanel, TopCommentsPanel } from './engagement';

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

describe('engagement display and TrendScore breakdown (v0.9.8 Part A)', () => {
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
    render(<MemoryRouter><EngagementPanel engagement={sampleEngagement} items={sampleItems} scope="trend"/></MemoryRouter>);
    expect(screen.getByText('Engagement')).toBeTruthy();
    expect(screen.getByText('By platform')).toBeTruthy();
    expect(screen.getByText('3 / 4')).toBeTruthy();
    expect(screen.getByText('Top engaged video')).toBeTruthy();
    expect(screen.getByText(/heavily dominated by TikTok views/)).toBeTruthy();
  });

  it('renders all five TrendScore components with weights and marks E as not measurable for News-only', () => {
    const score: TrendScore = {
      score: 64.2,
      burst: 0.8,
      velocity: 0.65,
      spread: 0.5,
      coverage: 0.2,
      engagement: null,
      weights: { burst: 0.3, velocity: 0.2, spread: 0.15, coverage: 0.15, engagement: 0.2 },
    };
    const newsOnly: EngagementSummary = {
      views_total: null,
      interactions_total: null,
      posts_total: 5,
      posts_with_metrics: 0,
      by_source: { news: { posts: 5, posts_with_metrics: 0, views: null, interactions: null } },
      top_item_ids: [],
    };
    render(<ScoreBreakdownPanel score={score} engagement={newsOnly}/>);
    expect(screen.getByText('TrendScore breakdown')).toBeTruthy();
    expect(screen.getByText('64')).toBeTruthy();
    expect(screen.getByText('Burst')).toBeTruthy();
    expect(screen.getByText('Velocity')).toBeTruthy();
    expect(screen.getByText('Spread')).toBeTruthy();
    expect(screen.getByText('Platform coverage')).toBeTruthy();
    expect(screen.getByText('Engagement')).toBeTruthy();
    expect(screen.getByText('Not measurable')).toBeTruthy();
    expect(screen.getByText(/News-only topics have no engagement metrics/)).toBeTruthy();
  });

  it('shows the Engagement column on the compact leaderboard TrendTable', () => {
    const demo = createDemoState();
    const trends: Trend[] = [{ ...demo.trends[0], engagement: sampleEngagement }];
    render(<MemoryRouter><TrendTable trends={trends} topics={demo.topics} compact/></MemoryRouter>);
    expect(screen.getByText('Engagement')).toBeTruthy();
    expect(screen.getByText(/1\.3k/i)).toBeTruthy();
  });

  it('omits the obsolete Engagement change box from SpreadPanel', () => {
    const trend = createDemoState().trends[2];
    render(<SpreadPanel dynamics={trend.dynamics}/>);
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
