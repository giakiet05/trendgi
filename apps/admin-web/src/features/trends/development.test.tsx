import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { StoryEvent, TrendAnalysisRecord, TrendObservation } from '../../data/contracts';
import { DevelopmentList, buildDevelopment, dayText } from './development';

function analysis(run_id: string, evaluated_at: string, status: string, development: string): TrendAnalysisRecord {
  return { run_id, evaluated_at, reason: 'new or changed', status, model_title: null, title: 'ECCO Việt Nam giải thể nhà máy Bàu Bàng', development,
    summary: null, key_events: [], sentiment_choice: null, risk: null, on_story: null, model: null };
}

function event(date: string | null, text: string, first_seen_run_id: string, first_seen_at: string): StoryEvent {
  return { date, text, first_seen_run_id, first_seen_at };
}

function observation(at: string, status: TrendObservation['status']): TrendObservation {
  return { at, status, items: 10, sources: {}, reasons: [] };
}

// 12:00 and 18:00 UTC+7 on 3/11 are 05:00 and 11:00 UTC.
const ANALYSES = [analysis('run-1', '2026-11-03T05:00:00Z', 'CANDIDATE', 'Hơn 1.600 lao động bị ảnh hưởng'),
  analysis('run-2', '2026-11-03T11:00:00Z', 'RISING', 'Doanh nghiệp đến tuyển dụng công nhân')];
const EVENTS = [
  event('2026-11-02', 'ECCO thông báo giải thể nhà máy Bàu Bàng.', 'run-1', '2026-11-03T05:00:00Z'),
  event('2026-11-03', 'Báo chí đưa tin hơn 1.600 lao động bị ảnh hưởng.', 'run-1', '2026-11-03T05:00:00Z'),
  event('2026-11-03', 'Ít nhất 12 doanh nghiệp đến tuyển dụng.', 'run-2', '2026-11-03T11:00:00Z'),
  event(null, 'Cơ quan chức năng kết nối việc làm.', 'run-2', '2026-11-03T11:00:00Z'),
];

describe('buildDevelopment', () => {
  it('orders events by day, never before the analysis preceding the one that recorded them', () => {
    const entries = buildDevelopment(EVENTS, ANALYSES);
    expect(entries.map(entry => entry.kind === 'event' ? entry.text : entry.kind === 'analysis' ? `#${entry.number}` : entry.status)).toEqual([
      'ECCO thông báo giải thể nhà máy Bàu Bàng.',
      'Báo chí đưa tin hơn 1.600 lao động bị ảnh hưởng.',
      '#1',
      'Ít nhất 12 doanh nghiệp đến tuyển dụng.',
      'Cơ quan chức năng kết nối việc làm.',
      '#2',
    ]);
  });

  it('marks only events of the latest analysis as new, and none when there is a single analysis', () => {
    const entries = buildDevelopment(EVENTS, ANALYSES).filter(entry => entry.kind === 'event');
    expect(entries.map(entry => entry.kind === 'event' && entry.isNew)).toEqual([false, false, true, true]);
    const single = buildDevelopment(EVENTS.slice(0, 2), ANALYSES.slice(0, 1)).filter(entry => entry.kind === 'event');
    expect(single.every(entry => entry.kind === 'event' && !entry.isNew)).toBe(true);
  });

  it('adds status changes from detection only when no analysis was made then', () => {
    const observations = [observation('2026-11-03T05:00:00Z', 'CANDIDATE'), observation('2026-11-03T11:00:00Z', 'RISING'),
      observation('2026-11-04T05:00:00Z', 'PEAKED'), observation('2026-11-04T11:00:00Z', 'PEAKED')];
    const statuses = buildDevelopment(EVENTS, ANALYSES, observations).filter(entry => entry.kind === 'status');
    expect(statuses.map(entry => entry.kind === 'status' && [entry.status, entry.observedAt])).toEqual([['PEAKED', '2026-11-04T05:00:00Z']]);
  });

  it('formats event days as dd/MM/yyyy', () => {
    expect(dayText('2026-11-02')).toBe('02/11/2026');
  });
});

describe('DevelopmentList', () => {
  it('renders the merged timeline with its milestones', () => {
    render(<DevelopmentList trend={{ story_events: EVENTS, observations: [], analysis: null }} analyses={ANALYSES}/>);
    expect(screen.getByText('ECCO thông báo giải thể nhà máy Bàu Bàng.')).toBeTruthy();
    expect(screen.getByText('Doanh nghiệp đến tuyển dụng công nhân')).toBeTruthy();
    expect(screen.getByText('Opening analysis')).toBeTruthy();
    expect(screen.getByText('Undated')).toBeTruthy();
    expect(screen.getAllByText(/^New ·/).length).toBe(2);
  });

  it('lists the latest development first by default and the opening first in oldest order', () => {
    const { container, unmount } = render(<DevelopmentList trend={{ story_events: EVENTS, observations: [], analysis: null }} analyses={ANALYSES}/>);
    const firstText = () => container.querySelector('.development-row')?.textContent ?? '';
    expect(firstText()).toContain('Doanh nghiệp đến tuyển dụng công nhân');
    unmount();
    const oldest = render(<DevelopmentList trend={{ story_events: EVENTS, observations: [], analysis: null }} analyses={ANALYSES} order="oldest"/>);
    expect(oldest.container.querySelector('.development-row')?.textContent).toContain('ECCO thông báo giải thể nhà máy Bàu Bàng.');
  });

  it('falls back to the latest key events of a trend analyzed before merging', () => {
    const legacy = { story_events: [], observations: [], analysis: { key_events: ['Ngày 2/11 ECCO thông báo giải thể.'] } } as never;
    render(<DevelopmentList trend={legacy} analyses={[]}/>);
    expect(screen.getByText('Ngày 2/11 ECCO thông báo giải thể.')).toBeTruthy();
    expect(screen.getByText(/analyzed before developments were merged/)).toBeTruthy();
  });

  it('shows an empty state without any development', () => {
    render(<DevelopmentList trend={{ story_events: [], observations: [], analysis: null }} analyses={[]}/>);
    expect(screen.getByText('No development yet')).toBeTruthy();
  });
});
