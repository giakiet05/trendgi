import { describe, expect, it } from 'vitest';
import { applyActionPlan, reanalyzeAction, renameAction } from '../../data/analytics-api';
import { createDemoState } from '../../data/fixtures';
import { topicTitle, trendTitle } from './parts';

describe('rename and reanalyze (v0.5 round 4)', () => {
  it('builds the requests and shows the user name over the generated one', () => {
    const state = createDemoState(), topic = state.topics[0], trend = state.trends[0];
    const rename = renameAction('topics', topic.id, '  Giá vàng  ');
    expect([rename.method, rename.path, rename.body]).toEqual(['PUT', `/api/v1/admin/analytics/topics/${encodeURIComponent(topic.id)}/name`, { name: 'Giá vàng' }]);
    const renamed = applyActionPlan(state, rename);
    expect(topicTitle(renamed.topics[0])).toBe('Giá vàng');
    const cleared = applyActionPlan(renamed, renameAction('topics', topic.id, null));
    expect(topicTitle(cleared.topics[0])).toBe(topicTitle(topic));
    const title = applyActionPlan(state, renameAction('trends', trend.id, 'Olympia chung kết'));
    expect(trendTitle(title.trends[0])).toBe('Olympia chung kết');
    const requested = applyActionPlan(state, reanalyzeAction('trends', trend.id));
    expect(requested.trends[0].reanalyze_requested_at).toBeTruthy();
    expect(reanalyzeAction('topics', topic.id).path).toBe(`/api/v1/admin/analytics/topics/${encodeURIComponent(topic.id)}/reanalyze`);
  });

  it('names a trend by its topic: a topic rename wins over every other name (plan v0.9.1 3.17)', () => {
    const state = createDemoState(), trend = { ...state.trends[0], title_override: 'Tiêu đề cũ', analysis: null };
    const topic = { ...state.topics[0], name_override: null };
    expect(trendTitle(trend, topic)).toBe('Tiêu đề cũ');
    expect(trendTitle({ ...trend, title_override: null, title: 'Concert BIGBANG tại Hà Nội' }, topic)).toBe(topic.analysis?.name ?? 'Concert BIGBANG tại Hà Nội');
    expect(trendTitle(trend, { ...topic, name_override: 'BIGBANG Hà Nội' })).toBe('BIGBANG Hà Nội');
  });
});
