import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';
import { AppProviders } from '../../app/context';
import { createDemoState } from '../../data/fixtures';
import { TopicPartsPanel } from './parts';

/** Render the parts of a demo topic, changed by the given values. */
function show(values: Partial<Parameters<typeof TopicPartsPanel>[0]['topic']> = {}) {
  const state = createDemoState();
  return render(<AppProviders><MemoryRouter><TopicPartsPanel topic={{ ...state.topics[0], ...values }} items={state.items}/></MemoryRouter></AppProviders>);
}

describe('parts of a large topic', () => {
  it('lists the largest first with its share, summary and posts', () => {
    show({ facets_other_size: 58, facets_off_topic_size: 12 });
    expect(screen.getAllByRole('heading', { level: 3 }).map(heading => heading.textContent)).toEqual(['Chi phí', 'Trải nghiệm', 'An toàn']);
    expect(screen.getByRole('img', { name: 'Chi phí 50%' })).toBeInTheDocument();
    expect(screen.getByText(/Giá cả được bàn nhiều nhất/)).toBeInTheDocument();
    expect(screen.getAllByText('Representative posts (1)')).toHaveLength(2);
    expect(screen.getByText('On topic but in no part').parentElement).toHaveTextContent('58 posts');
    expect(screen.getByText('Off topic').parentElement).toHaveTextContent('12 posts');
  });

  it('says when a part is still too small to be shown to readers', () => {
    show();
    expect(screen.getAllByText('Too few posts for a summary. Readers do not see this part yet.')).toHaveLength(1);
  });

  it.each([
    ['INCIDENT', 'Incident: a single story, so it is not divided.'],
    ['NOT_ASKED', 'Not looked at for parts yet, usually because it has too few posts.'],
    ['UNSETTLED', 'The LLM answers did not agree on how to divide this topic.'],
    ['UNANSWERED', 'The LLM did not answer. The next run asks again.'],
  ] as const)('tells in one line why a topic has no parts: %s', (facets_kind, line) => {
    show({ facets: [], facets_kind });
    expect(screen.getByText('Topic parts').closest('section')).toHaveTextContent(line);
  });

  it('calls a divided topic an event', () => {
    show();
    expect(screen.getByText('Event')).toBeInTheDocument();
  });

  it('is left out when nobody knows why a topic has no parts', () => {
    show({ facets: [], facets_kind: null });
    expect(screen.queryByText('Topic parts')).toBeNull();
  });
});
