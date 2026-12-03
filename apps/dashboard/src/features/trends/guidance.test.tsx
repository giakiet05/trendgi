import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { SuggestedActionsSection } from './pages';
import type { TrendAnalysis } from '../../data/contracts';

function baseAnalysis(overrides: Partial<TrendAnalysis> = {}): TrendAnalysis {
  return {
    title: 'Olympia 2026',
    summary: 'Summary text',
    sentiment: null,
    risk: 'LOW',
    recommendations: [],
    generated_at: '2026-12-03T10:00:00Z',
    model: 'gpt-6-luna',
    ...overrides,
  };
}

describe('SuggestedActionsSection', () => {
  it('renders two tabs for Marketing and Social management guidance', async () => {
    const user = userEvent.setup();
    render(<SuggestedActionsSection analysis={baseAnalysis({
      guidance: {
        marketing: {
          stance: 'RIDE',
          probabilities: { RIDE: 0.88, CAUTIOUS: 0.1, AVOID: 0.02 },
          rationale: 'Positive educational milestone safe for brand engagement.',
          actions: ['Create short congratulatory video on TikTok.'],
        },
        social_management: {
          stance: 'MONITOR',
          probabilities: { MONITOR: 0.91, WATCH: 0.08, INTERVENE: 0.01 },
          rationale: 'Low social risk; passive monitoring is sufficient.',
          actions: ['Verify quiz answers before reposting.'],
        },
      },
    })}/>);

    expect(screen.getByRole('tab', { name: /Marketing/i })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('Positive educational milestone safe for brand engagement.')).toBeInTheDocument();
    expect(screen.getByText('Create short congratulatory video on TikTok.')).toBeInTheDocument();
    expect(screen.getByText('88% confidence')).toBeInTheDocument();

    await user.click(screen.getByRole('tab', { name: /Social management/i }));
    expect(screen.getByRole('tab', { name: /Social management/i })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('Low social risk; passive monitoring is sufficient.')).toBeInTheDocument();
    expect(screen.getByText('Verify quiz answers before reposting.')).toBeInTheDocument();
    expect(screen.getByText('91% confidence')).toBeInTheDocument();
  });

  it('falls back to flat recommendations on older analyses without guidance', () => {
    render(<SuggestedActionsSection analysis={baseAnalysis({
      recommendations: ['Legacy action 1', 'Legacy action 2'],
      guidance: null,
    })}/>);
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
    expect(screen.getByText('Legacy action 1')).toBeInTheDocument();
    expect(screen.getByText('Legacy action 2')).toBeInTheDocument();
  });
});
