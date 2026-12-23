import { describe, expect, it } from 'vitest';
import { applyActionPlan, reanalyzeTopicAction, renameTopicAction } from '../../data/analytics-api';
import { createDemoState } from '../../data/fixtures';
import { topicName } from '../../data/topics';

describe('rename and reanalyze', () => {
  it('builds the requests and shows the user name over the generated one', () => {
    const state = createDemoState(), topic = state.topics[0], base = `/api/v1/admin/analytics/topics/${encodeURIComponent(topic.id)}`;
    const rename = renameTopicAction(topic.id, '  Giá vàng  ');
    expect([rename.method, rename.path, rename.body]).toEqual(['PUT', `${base}/name`, { name: 'Giá vàng' }]);
    const renamed = applyActionPlan(state, rename);
    expect(topicName(renamed.topics[0])).toBe('Giá vàng');
    expect(renamed.topics[0].name).toBe(topic.name);
    expect(topicName(applyActionPlan(renamed, renameTopicAction(topic.id, null)).topics[0])).toBe(topicName(topic));
    const reanalyze = reanalyzeTopicAction(topic.id);
    expect(reanalyze.path).toBe(`${base}/reanalyze`);
    expect(applyActionPlan(state, reanalyze).topics[0].reanalyze_requested_at).toBeTruthy();
  });
});
