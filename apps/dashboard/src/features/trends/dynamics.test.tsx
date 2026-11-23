import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { createDemoState } from '../../data/fixtures';
import type { Trend } from '../../data/contracts';
import { LifecycleTimeline, SpreadPanel, transitions } from './dynamics';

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

  it('renders the demo revived trend with its pre-trend level and spread numbers', () => {
    const trend = createDemoState().trends[2];
    render(<><LifecycleTimeline trend={trend}/><SpreadPanel dynamics={trend.dynamics}/></>);
    expect(screen.getByText(/the level before the trend opened \(0\.80%\)/)).toBeTruthy();
    expect(screen.getByText('62%')).toBeTruthy();
    expect(screen.getByText('Posts from the 3 largest of 41 channels')).toBeTruthy();
    expect(screen.getByText('tiktok:vtv24news')).toBeTruthy();
  });

  it('says spread is not measured for trends evaluated before v0.5', () => {
    render(<SpreadPanel dynamics={null}/>);
    expect(screen.getByText('Not measured yet')).toBeTruthy();
  });
});
