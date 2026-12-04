import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { OnStoryBadge, onStoryOdds } from '../analytics/parts';

describe('trend on_story alignment', () => {
  it('formats probability summaries and stays empty when unrecorded', () => {
    expect(onStoryOdds({})).toBe('');
    expect(onStoryOdds({ on_story_probabilities: {} })).toBe('');
    expect(onStoryOdds({ on_story_probabilities: { ON_STORY: 0.72, DRIFTED: 0.18, ABSORBED: 0.1 } }))
      .toBe('On story 72% · drifted 18% · absorbed 10%');
  });

  it('hides the warning badge when unjudged or still on story', () => {
    const { container, rerender } = render(<OnStoryBadge analysis={null}/>);
    expect(container).toBeEmptyDOMElement();
    rerender(<OnStoryBadge analysis={{ on_story: null }}/>);
    expect(container).toBeEmptyDOMElement();
    rerender(<OnStoryBadge analysis={{ on_story: 'ON_STORY', on_story_probabilities: { ON_STORY: 0.9 } }}/>);
    expect(container).toBeEmptyDOMElement();
  });

  it('shows a warning badge with odds tooltip when drifted or absorbed', () => {
    const { rerender } = render(<OnStoryBadge analysis={{ on_story: 'DRIFTED', on_story_probabilities: { ON_STORY: 0.15, DRIFTED: 0.7, ABSORBED: 0.15 } }}/>);
    const drifted = screen.getByText('Drifted');
    expect(drifted).toBeInTheDocument();
    expect(drifted.closest('.on-story-badge')).toHaveAttribute('title', 'On story 15% · drifted 70% · absorbed 15%');

    rerender(<OnStoryBadge analysis={{ on_story: 'ABSORBED', on_story_probabilities: { ON_STORY: 0.1, DRIFTED: 0.2, ABSORBED: 0.7 } }}/>);
    const absorbed = screen.getByText('Absorbed');
    expect(absorbed).toBeInTheDocument();
    expect(absorbed.closest('.on-story-badge')).toHaveAttribute('title', 'On story 10% · drifted 20% · absorbed 70%');
  });
});
