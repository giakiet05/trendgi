import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Facts } from './ui';

describe('facts side by side', () => {
  it('keeps each fact in its own element and leaves out empty ones', () => {
    const { container } = render(<Facts items={['2 h ago', null, false, '', undefined, 0, <strong>3 min</strong>]}/>);
    expect([...container.firstElementChild!.children].map(fact => fact.textContent)).toEqual(['2 h ago', '3 min']);
    expect(container).toHaveTextContent('2 h ago 3 min');
  });
});
