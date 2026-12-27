import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';
import type { StoryEvent, Trend } from '../../data/contracts';
import { createDemoState } from '../../data/fixtures';
import { trendStatusText } from '../analytics/list';
import { trendBands } from './activity';
import { buildStory, dayText, foldStory, StoryPanel, SuggestedActions } from './story';

const event = (text: string, date: string | null, run: string, seen: string): StoryEvent => ({ text, date, major: false, first_seen_run_id: run, first_seen_at: seen });
const trend = (id: string, started_at: string, ended_at: string | null): Pick<Trend, 'id' | 'status' | 'started_at' | 'ended_at'> => ({ id, status: ended_at ? 'ENDED' : 'RISING', started_at, ended_at });

describe('story of a topic', () => {
  it('orders developments by their own Vietnamese day and mixes in both trends', () => {
    const story = buildStory([event('second', '2026-11-03', 'r1', '2026-11-05T00:00:00Z'), event('undated', null, 'r2', '2026-11-06T00:00:00Z')],
      [trend('a', '2026-11-01T00:00:00Z', '2026-11-04T00:00:00Z'), trend('b', '2026-11-07T00:00:00Z', null)]);
    expect(story.map(entry => entry.kind === 'event' ? entry.event.text : `${entry.kind} ${entry.trend.id}`)).toEqual(['opened a', 'second', 'ended a', 'undated', 'opened b']);
    // Midnight in Vietnam is 17:00 UTC of the day before.
    expect(new Date(story[1].at).toISOString()).toBe('2026-11-02T17:00:00.000Z');
  });

  it('marks only what the latest of several analyses added as new', () => {
    const fresh = (events: StoryEvent[]) => buildStory(events, []).map(entry => entry.kind === 'event' && entry.isNew);
    expect(fresh([event('a', '2026-11-01', 'r1', '2026-11-01T06:00:00Z'), event('b', '2026-11-02', 'r2', '2026-11-02T06:00:00Z')])).toEqual([false, true]);
    expect(fresh([event('a', '2026-11-01', 'r1', '2026-11-01T06:00:00Z')])).toEqual([false]);
  });

  it('folds a busy day to its major developments, or to two', () => {
    const at = '2026-11-05T00:00:00Z', major = (text: string, day: string) => ({ ...event(text, day, 'r1', at), major: true });
    const story = buildStory([event('a', '2026-11-03', 'r1', at), major('b', '2026-11-03'), event('c', '2026-11-04', 'r1', at), event('d', '2026-11-04', 'r1', at), event('e', '2026-11-04', 'r1', at)], [trend('x', at, null)]);
    const lines = (open: string[]) => foldStory(story, new Set(open)).map(line => line.kind === 'event' ? line.event.text : line.kind === 'more' ? `${line.count} more ${line.day}` : line.kind);
    expect(lines([])).toEqual(['b', '1 more 2026-11-03', 'c', 'd', '1 more 2026-11-04', 'opened']);
    expect(lines(['2026-11-03', '2026-11-04'])).toEqual(['a', 'b', 'c', 'd', 'e', 'opened']);
  });

  it('shows the newest first and can be reversed', async () => {
    const state = createDemoState(), topic = state.topics[0];
    render(<MemoryRouter><StoryPanel topic={topic} trends={state.trends.filter(entry => entry.topic_id === topic.id)}/></MemoryRouter>);
    const texts = () => screen.getAllByRole('listitem').map(item => item.textContent);
    const newest = texts();
    await userEvent.click(screen.getByRole('button', { name: 'Newest first' }));
    expect(texts()).toEqual([...newest].reverse());
    expect(dayText('2026-11-03')).toBe('03/11/2026');
  });
});

describe('trend shading', () => {
  it('joins runs of one trend and direction, and splits on direction, gap and trend', () => {
    const run = (trend_id: string | null, trend_status: Trend['status'] | null) => ({ trend_id, trend_status });
    expect(trendBands([run('a', 'RISING'), run('a', 'RISING'), run('a', 'FALLING'), run('a', 'ENDED'), run(null, null), run('b', 'RISING')])).toEqual([
      { trend: 'a', status: 'RISING', x1: 0, x2: 1.5 }, { trend: 'a', status: 'FALLING', x1: 1.5, x2: 2.5 }, { trend: 'b', status: 'RISING', x1: 4.5, x2: 5 }]);
    expect(trendBands([])).toEqual([]);
  });

  it('calls a trend just ended for three days', () => {
    const now = Date.parse('2026-11-10T00:00:00Z');
    expect(trendStatusText({ status: 'ENDED', ended_at: '2026-11-07T00:00:00Z' }, now)).toBe('Just ended');
    expect(trendStatusText({ status: 'ENDED', ended_at: '2026-11-06T23:59:59Z' }, now)).toBe('Ended');
    expect(trendStatusText({ status: 'RISING', ended_at: null }, now)).toBe('Rising');
  });
});

describe('suggested actions', () => {
  const analysis = { marketing: { stance: 'RIDE' as const, rationale: 'Safe for brands.', actions: ['Create a short video.'] }, social_management: { stance: 'MONITOR' as const, rationale: 'Low risk.', actions: ['Verify quiz answers.'] } };

  it('shows one tab per audience, with labels and no percentages', async () => {
    const { container } = render(<SuggestedActions analysis={analysis}/>);
    expect(screen.getByRole('tab', { name: 'Marketing' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('Create a short video.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: 'Social management' }));
    expect(screen.getByText('Low risk.')).toBeInTheDocument();
    expect(screen.queryByText('Safe for brands.')).not.toBeInTheDocument();
    expect(container.textContent).not.toMatch(/%|confidence/);
  });

  it('renders nothing before the topic was written', () => {
    const { container } = render(<SuggestedActions analysis={{ marketing: null, social_management: null }}/>);
    expect(container).toBeEmptyDOMElement();
  });
});
