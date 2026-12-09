import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { createDemoState } from '../../data/fixtures';
import type { Topic, Trend } from '../../data/contracts';
import { buildPhaseBands, LifecycleTimeline, SpreadPanel, transitions } from './dynamics';

describe('trend dynamics', () => {
  it('lists only status and wave changes with their reasons', () => {
    const trend = { observations: [
      { at: '2026-11-01T00:00:00Z', status: 'CANDIDATE', items: 1, sources: {}, reasons: ['TREND_CREATED'], wave: 1 },
      { at: '2026-11-01T06:00:00Z', status: 'CANDIDATE', items: 2, sources: {}, reasons: [], wave: 1 },
      { at: '2026-11-01T12:00:00Z', status: 'RISING', items: 5, sources: {}, reasons: ['RISE_CONFIRMED'], wave: 1 },
      { at: '2026-11-03T12:00:00Z', status: 'RISING', items: 7, sources: {}, reasons: ['REVIVED'], wave: 2 },
    ] } as unknown as Pick<Trend, 'observations'>;
    expect(transitions(trend).map(t => [t.from, t.status, t.wave])).toEqual([[null, 'CANDIDATE', 1], ['CANDIDATE', 'RISING', 1], ['RISING', 'RISING', 2]]);
  });

  it('groups contiguous phases into seamless half-step bands', () => {
    const bands = buildPhaseBands([
      { status: 'PRE_TREND' },
      { status: 'CANDIDATE' },
      { status: 'RISING' },
      { status: 'RISING' },
      { status: 'FALLING' },
    ]);
    expect(bands).toEqual([
      { status: 'PRE_TREND', x1: 0, x2: 0.5 },
      { status: 'CANDIDATE', x1: 0.5, x2: 1.5 },
      { status: 'RISING', x1: 1.5, x2: 3.5 },
      { status: 'FALLING', x1: 3.5, x2: 4 },
    ]);
  });

  it('renders the demo revived trend with its pre-trend level, legend, and spread numbers', () => {
    const trend = createDemoState().trends[2];
    const topic = {
      observations: [
        // 100h before first trend observation -> included by 120h pre-trend window
        { at: new Date(new Date(trend.observations[0].at).getTime() - 100 * 3600 * 1000).toISOString(), share_24h: 0.005 },
      ],
    } as unknown as Topic;
    render(<><LifecycleTimeline trend={trend} topic={topic}/><SpreadPanel dynamics={trend.dynamics}/></>);
    expect(screen.getByText(/the level before the trend opened \(0\.80%\)/)).toBeTruthy();
    expect(screen.getByLabelText('Lifecycle phases')).toBeTruthy();
    expect(screen.getByText('Pre-trend')).toBeTruthy();
    expect(screen.getByText('62%')).toBeTruthy();
    expect(screen.getByText('Posts from the 3 largest of 41 channels')).toBeTruthy();
    expect(screen.getByText('tiktok:vtv24news')).toBeTruthy();
  });

  it('says spread is not measured for trends evaluated before v0.5', () => {
    render(<SpreadPanel dynamics={null}/>);
    expect(screen.getByText('Not measured yet')).toBeTruthy();
  });
});
