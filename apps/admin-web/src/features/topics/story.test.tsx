import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ComponentProps } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { StoryEvent, Trend } from '../../data/contracts';
import { AppProviders } from '../../app/context';
import { applyActionPlan, deleteEventAction, editEventAction, restoreEventAction } from '../../data/analytics-api';
import { demoSnapshot } from '../../data/demo-store';
import { createDemoState } from '../../data/fixtures';
import { trendStatusText } from '../analytics/list';
import { trendBands } from './activity';
import { buildStory, dayText, groupByDay, StoryPanel, SuggestedActions } from './story';

const event = (text: string, date: string | null, run: string, seen: string): StoryEvent => ({ id: `${run}-${text}`, text, date, major: false, first_seen_run_id: run, first_seen_at: seen, original: null });
/** Render the panel of a topic with the app's providers. */
const panel = (topic: ComponentProps<typeof StoryPanel>['topic'], trends: Trend[] = []) => <AppProviders><MemoryRouter><StoryPanel topic={topic} trends={trends}/></MemoryRouter></AppProviders>;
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

  it('shows the newest first and can be reversed', async () => {
    const state = createDemoState(), topic = state.topics[0];
    render(panel(topic, state.trends.filter(entry => entry.topic_id === topic.id)));
    const texts = () => [...document.querySelectorAll('.development-row')].map(item => item.textContent);
    const newest = texts();
    await userEvent.click(screen.getByRole('button', { name: 'Newest first' }));
    expect(texts()).toEqual([...newest].reverse());
    expect(dayText('2026-11-03')).toBe('03/11/2026');
  });

  it('gathers a Vietnamese day, major developments first and trend changes last', () => {
    const late = event('late', '2026-11-03', 'r1', '2026-11-05T00:00:00Z'), major = { ...event('major', '2026-11-03', 'r1', '2026-11-05T00:00:00Z'), major: true };
    // 17:30 UTC is already the next day in Vietnam; an undated development sits on the day it was recorded.
    const days = groupByDay(buildStory([late, major, event('undated', null, 'r1', '2026-11-03T18:00:00Z')], [trend('a', '2026-11-02T17:30:00Z', null)]));
    expect(days.map(({ day, entries }) => [day, entries.map(entry => entry.kind === 'event' ? entry.event.text : entry.kind)])).toEqual([
      ['2026-11-03', ['major', 'late', 'opened']], ['2026-11-04', ['undated']]]);
  });

  it('shows every development of a busy day at once, major ones in bold', () => {
    const at = '2026-11-05T00:00:00Z', texts = ['a', 'b', 'c', 'd'];
    const events = texts.map(text => ({ ...event(text, '2026-11-03', 'r1', at), major: text === 'b' }));
    render(panel({ ...createDemoState().topics[0], events }));
    for (const text of texts) expect(screen.getByText(text).tagName).toBe(text === 'b' ? 'STRONG' : 'P');
  });
});

describe('editing a timeline', () => {
  beforeEach(() => { localStorage.setItem('thesis.dashboard.mode', 'demo'); });
  afterEach(() => { localStorage.clear(); });

  it('builds the requests, keeps the recorded version and takes changes back one at a time', () => {
    const state = createDemoState(), topic = state.topics[0], [first] = topic.events, base = `/api/v1/admin/analytics/topics/${topic.id}/events/${first.id}`;
    const value = { date: null, text: ' Đã sửa ', major: false }, edit = editEventAction(topic.id, first, value);
    expect([edit.method, edit.path, edit.body]).toEqual(['PUT', base, { date: null, text: 'Đã sửa', major: false }]);
    const edited = applyActionPlan(state, edit), shown = edited.topics[0].events[0];
    expect(shown).toMatchObject({ text: 'Đã sửa', date: null, original: { text: first.text, date: first.date, major: true } });
    expect(edited.topics[0].events.slice(1)).toEqual(topic.events.slice(1));
    const same = editEventAction(topic.id, shown, { date: first.date, text: first.text, major: first.major });
    expect(applyActionPlan(edited, same).topics[0].events[0].original).toBeNull();
    const remove = deleteEventAction(topic.id, shown), gone = applyActionPlan(edited, remove);
    expect([remove.method, remove.path, gone.topics[0].events.length, gone.topics[0].deleted_events]).toEqual(['DELETE', base, topic.events.length - 1, [shown]]);
    const restore = restoreEventAction(topic.id, shown), back = applyActionPlan(gone, restore);
    expect([restore.method, restore.path, back.topics[0].deleted_events]).toEqual(['POST', `${base}/restore`, []]);
    expect(back.topics[0].events).toContainEqual(shown);
    expect(applyActionPlan(edited, restore).topics[0].events[0]).toEqual(first);
  });

  it('saves an edit from the dialog, then warns that the summary is older', async () => {
    const topic = demoSnapshot().topics[0], user = userEvent.setup();
    render(panel(topic));
    await user.click(screen.getAllByRole('button', { name: 'Edit development' })[0]);
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    const text = screen.getByLabelText('What happened');
    await user.clear(text);
    await user.type(text, 'Đã sửa tay');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText(/may still tell the old version/)).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(demoSnapshot().topics[0].events.map(entry => entry.text)).toContain('Đã sửa tay');
  });

  it('lists deleted developments apart and restores them', async () => {
    const topic = demoSnapshot().topics[1], [first, ...rest] = topic.events, user = userEvent.setup();
    const { rerender } = render(panel(topic));
    // The timeline shows the newest first, so the oldest development is the last one.
    await user.click(screen.getAllByRole('button', { name: 'Delete development' }).at(-1)!);
    await screen.findByText(/may still tell the old version/);
    const after = demoSnapshot().topics[1];
    expect([after.events, after.deleted_events]).toEqual([rest, [first]]);
    rerender(panel(after));
    await user.click(screen.getByRole('button', { name: 'Restore' }));
    await waitFor(() => expect(demoSnapshot().topics[1].deleted_events).toEqual([]));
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
