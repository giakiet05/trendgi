import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { TrendAnalysisRecord } from '../../data/contracts';
import { StoryTimelineList, buildTimelineEntries, selectVisibleEntries, stepHeadline, storyChanges } from './story-timeline';

function record(overrides: Partial<TrendAnalysisRecord> & { run_id: string }): TrendAnalysisRecord {
  return {
    evaluated_at: '2026-11-02T11:00:00Z',
    reason: 'new or changed',
    status: 'RISING',
    model_title: null,
    title: 'Locked title',
    summary: null,
    key_events: [],
    sentiment_choice: null,
    risk: null,
    on_story: null,
    model: 'gpt-6-luna',
    ...overrides,
  };
}

describe('storyChanges, stepHeadline, and visibility', () => {
  it('prefers model_title over locked title and falls back cleanly', () => {
    expect(stepHeadline(record({ run_id: 'r1', model_title: 'Anh Duc wins Olympia', title: '4 finalists' }))).toBe('Anh Duc wins Olympia');
    expect(stepHeadline(record({ run_id: 'r2', model_title: '  ', title: '4 finalists' }))).toBe('4 finalists');
    expect(stepHeadline(record({ run_id: 'r3', model_title: null, title: null }))).toBeNull();
  });

  it('shows the development line of topic-named analyses (plan v0.9.1 3.17)', () => {
    expect(stepHeadline(record({ run_id: 'r1', development: 'Anh Đức vô địch', model_title: null, title: 'Chung kết Đường lên đỉnh Olympia 2026' }))).toBe('Anh Đức vô địch');
    expect(stepHeadline(record({ run_id: 'r2', development: ' ', model_title: null, title: 'Chung kết Đường lên đỉnh Olympia 2026' }))).toBe('Chung kết Đường lên đỉnh Olympia 2026');
  });

  it('marks steps where the status or on_story alignment changed, not the headline', () => {
    const history = [
      record({ run_id: 'r1', status: 'CANDIDATE', development: '4 finalists enter Olympia', on_story: 'ON_STORY' }),
      record({ run_id: 'r2', status: 'CANDIDATE', development: 'Finalists rehearse', on_story: 'ON_STORY' }),
      record({ run_id: 'r3', status: 'PEAKED', development: 'Anh Duc wins Olympia', on_story: 'ON_STORY' }),
      record({ run_id: 'r4', status: 'PEAKED', development: 'Fans celebrate', on_story: 'DRIFTED' }),
      record({ run_id: 'r5', status: 'PEAKED', development: 'Hometown welcome', on_story: 'DRIFTED' }),
    ];
    expect(storyChanges(history)).toEqual([
      { onStoryChanged: false, statusChanged: false },
      { onStoryChanged: false, statusChanged: false },
      { onStoryChanged: false, statusChanged: true },
      { onStoryChanged: true, statusChanged: false },
      { onStoryChanged: false, statusChanged: false },
    ]);
    const entries = buildTimelineEntries(history);
    expect(entries.map(e => e.milestone)).toEqual([true, false, true, true, true]);
  });

  it('collapses middle entries when history exceeds six runs and respects newest/oldest order', () => {
    const history = Array.from({ length: 8 }, (_, i) => record({ run_id: `r${i + 1}`, model_title: `Step ${i + 1}` }));
    const entries = buildTimelineEntries(history);
    const newest = selectVisibleEntries(entries, 'newest', false);
    expect(newest.head.map(e => e.analysis.run_id)).toEqual(['r8', 'r7', 'r6', 'r5']);
    expect(newest.hiddenCount).toBe(3);
    expect(newest.tail.map(e => e.analysis.run_id)).toEqual(['r1']);

    const oldest = selectVisibleEntries(entries, 'oldest', false);
    expect(oldest.head.map(e => e.analysis.run_id)).toEqual(['r1']);
    expect(oldest.hiddenCount).toBe(3);
    expect(oldest.tail.map(e => e.analysis.run_id)).toEqual(['r5', 'r6', 'r7', 'r8']);
  });
});

describe('StoryTimelineList', () => {
  it('renders empty state when there is no history', () => {
    render(<StoryTimelineList analyses={[]}/>);
    expect(screen.getByText('No analysis history')).toBeTruthy();
  });

  it('renders milestones with change markers, compacts repeated steps, and expands hidden earlier analyses', () => {
    const history = Array.from({ length: 8 }, (_, i) => record({
      run_id: `r${i + 1}`,
      evaluated_at: `2026-11-0${i + 1}T05:00:00Z`,
      status: i === 0 ? 'CANDIDATE' : i === 7 ? 'PEAKED' : 'RISING',
      model_title: i === 7 ? 'Anh Duc wins Olympia championship' : 'Four finalists reach Olympia final',
      summary: `Summary for step ${i + 1}`,
      key_events: i === 7 ? ['Won laurel wreath', 'Scored 240 points'] : [],
      on_story: i === 7 ? 'DRIFTED' : 'ON_STORY',
      risk: 'LOW',
    }));
    render(<StoryTimelineList analyses={history}/>);
    expect(screen.getByText('Anh Duc wins Olympia championship')).toBeTruthy();
    expect(screen.queryByText('Headline updated')).toBeNull();
    expect(screen.getByText('Alignment changed')).toBeTruthy();
    expect(screen.getByText('Key events (2)')).toBeTruthy();
    const expandButton = screen.getByRole('button', { name: 'Show 3 earlier analyses' });
    fireEvent.click(expandButton);
    expect(screen.queryByRole('button', { name: 'Show 3 earlier analyses' })).toBeNull();
    expect(screen.getByText('Summary for step 3')).toBeTruthy();
    const collapseButton = screen.getByRole('button', { name: 'Collapse earlier analyses' });
    fireEvent.click(collapseButton);
    expect(screen.getByRole('button', { name: 'Show 3 earlier analyses' })).toBeTruthy();
  });
});
