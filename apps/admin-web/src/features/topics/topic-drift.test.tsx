import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Topic, TopicAnalysisRecord, Trend } from '../../data/contracts';
import { scopeChanges } from './analysis-history';
import { TopicAtOpenNote } from '../trends/pages';
import { MemoryRouter } from 'react-router';
import { AbsorbedBadgeLink, countTopicsByLifecycle, filterTopics, inactiveTopicsLabel, topicLifecycle } from './pages';

/** A history record with only the fields that matter here. */
function record(scope: string | null, run: string): TopicAnalysisRecord {
  return { run_id: run, evaluated_at: '2026-11-03T04:00:00Z', reason: 'members changed', member_count: 40, name: 'Tin iPhone', summary: null, scope, coherence: 'MIXED', flagged: false, model: 'm' };
}

/** A trend opened on an EVENT topic. */
const trend = { id: 'tr', topic_id: 't', topic_at_open: { name: 'Ra mắt iPhone Duo', summary: null, scope: 'EVENT' } } as unknown as Trend;

describe('topic drift (plan v0.7)', () => {
  it('marks the analyses where the scope changed', () => {
    expect([...scopeChanges([record('EVENT', 'a'), record('EVENT', 'b'), record('GENERAL', 'c'), record('GENERAL', 'd')])]).toEqual([2]);
    expect(scopeChanges([]).size).toBe(0);
  });

  it('shows the topic at opening and warns when it drifted', () => {
    const topic = { id: 't', analysis: { scope: 'GENERAL' }, category_override: null } as unknown as Topic;
    render(<TopicAtOpenNote trend={trend} topic={topic}/>);
    expect(screen.getByText('Ra mắt iPhone Duo')).toBeTruthy();
    expect(screen.getByText('now')).toBeTruthy();
    expect(screen.getByText(/topic changed after this trend opened/)).toBeTruthy();
  });

  it('stays quiet when the scope did not change, and for trends opened before v0.7', () => {
    const same = { id: 't', analysis: { scope: 'EVENT' }, category_override: null } as unknown as Topic;
    const { container, rerender } = render(<TopicAtOpenNote trend={trend} topic={same}/>);
    expect(container.textContent).not.toContain('now');
    rerender(<TopicAtOpenNote trend={{ ...trend, topic_at_open: null }} topic={same}/>);
    expect(container.textContent).toBe('');
  });
});

/** A topic with only the fields the list filter reads. */
function listed(id: string, lifecycle: Topic['lifecycle_status']): Topic {
  return { id, name: id, keywords: [], sources: { news: 1 }, size: 1, observations: [], lifecycle_status: lifecycle } as unknown as Topic;
}

describe('topic lifecycle (plan v0.7 section 3.1)', () => {
  const topics = [listed('a', 'ACTIVE'), listed('d', 'DORMANT'), listed('x', 'ARCHIVED'), listed('old', null)];
  const ids = (activity: string | null) => filterTopics(topics, [], new URLSearchParams(activity ? { activity } : {})).map(topic => topic.id).sort();

  it('keeps one lifecycle status, counting topics without one as active', () => {
    expect(ids('ACTIVE')).toEqual(['a', 'old']);
    expect(ids('DORMANT')).toEqual(['d']);
    expect(ids('ALL')).toHaveLength(4);
    expect(ids(null)).toHaveLength(4);
    expect(topicLifecycle(listed('n', undefined))).toBe('ACTIVE');
  });
});

describe('topic counts by lifecycle (plan v0.8 V4)', () => {
  it('counts every status and treats topics without a status as active', () => {
    const topics = [{ lifecycle_status: 'ACTIVE' }, { lifecycle_status: null }, { lifecycle_status: 'DORMANT' },
      { lifecycle_status: 'ARCHIVED' }, { lifecycle_status: 'ARCHIVED' }] as unknown as Topic[];
    const counts = countTopicsByLifecycle(topics);
    expect(counts).toEqual({ ACTIVE: 2, DORMANT: 1, ARCHIVED: 2 });
    expect(inactiveTopicsLabel(counts)).toBe('1 dormant · 2 archived');
    expect(countTopicsByLifecycle([])).toEqual({ ACTIVE: 0, DORMANT: 0, ARCHIVED: 0 });
  });
});

describe('absorbed duplicate topics (plan v0.9.1 3.7)', () => {
  it('links a duplicate topic to the topic that took its posts', () => {
    const topic = { id: 'old', absorbed_into: { topic_id: 'kept', run_id: 'r2', share: 0.61 } } as unknown as Topic;
    render(<MemoryRouter><AbsorbedBadgeLink topic={topic}/></MemoryRouter>);
    const link = screen.getByRole('link');
    expect(link.getAttribute('href')).toBe('/admin/topics/kept');
    expect(link.getAttribute('title')).toContain('61%');
    expect(screen.getByText('Merged into another topic')).toBeTruthy();
  });

  it('renders nothing for a topic that was not absorbed', () => {
    const { container } = render(<MemoryRouter><AbsorbedBadgeLink topic={{ id: 't', absorbed_into: null } as unknown as Topic}/></MemoryRouter>);
    expect(container.textContent).toBe('');
  });
});
