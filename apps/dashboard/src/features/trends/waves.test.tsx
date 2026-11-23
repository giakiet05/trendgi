import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Trend } from '../../data/contracts';
import { shareText, WaveBadge, WaveList, waveOf } from './pages';

/** A lifecycle v2 trend in its second wave, still climbing. */
const revived: Pick<Trend, 'wave' | 'waves'> = {
  wave: 2,
  waves: [
    { wave: 1, started_at: '2026-11-18T00:00:00Z', peak_at: '2026-11-18T12:00:00Z', peak_share: .052 },
    { wave: 2, started_at: '2026-11-22T00:00:00Z', peak_at: null, peak_share: .0042 },
  ],
};

describe('trend waves', () => {
  it('reads trends without a wave as their first wave', () => {
    expect(waveOf({})).toBe(1);
    expect(waveOf({ wave: 0 })).toBe(1);
    expect(waveOf({ wave: 3 })).toBe(3);
  });

  it('formats shares with more precision under 1%', () => {
    expect(shareText(.052)).toBe('5.2%');
    expect(shareText(.0042)).toBe('0.42%');
    expect(shareText(null)).toBe('—');
    expect(shareText(undefined)).toBe('—');
  });

  it('shows the wave badge only after the first wave', () => {
    const { container, rerender } = render(<WaveBadge trend={{}}/>);
    expect(container).toBeEmptyDOMElement();
    rerender(<WaveBadge trend={{ wave: 1 }}/>);
    expect(container).toBeEmptyDOMElement();
    rerender(<WaveBadge trend={{ wave: 2 }}/>);
    expect(screen.getByText('Wave 2')).toBeInTheDocument();
  });

  it('lists every wave with its start, peak and peak share', () => {
    render(<WaveList trend={revived}/>);
    expect(screen.getAllByRole('row')).toHaveLength(3);
    expect(screen.getByText('5.2%')).toBeInTheDocument();
    expect(screen.getByText('0.42%')).toBeInTheDocument();
    expect(screen.getByText('Not peaked yet')).toBeInTheDocument();
    expect(screen.getByText('· current')).toBeInTheDocument();
  });

  it('explains a trend without wave history', () => {
    render(<WaveList trend={{}}/>);
    expect(screen.getByText('No wave history')).toBeInTheDocument();
  });
});
