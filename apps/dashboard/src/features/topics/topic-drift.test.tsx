import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Topic, TopicAnalysisRecord, Trend } from '../../data/contracts';
import { scopeChanges } from './analysis-history';
import { TopicAtOpenNote } from '../trends/pages';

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
