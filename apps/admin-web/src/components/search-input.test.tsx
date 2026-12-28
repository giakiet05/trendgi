import { act, fireEvent, render, screen } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../app/context';
import { AnalyticsFilters } from '../features/analytics/filters';
import { useFilters } from '../lib/hooks';
import { SEARCH_DELAY_MS } from './search-input';

/** A list page reduced to its filters. */
function Page() { return <AnalyticsFilters {...useFilters()}/>; }

/** Render the filters on a router and return it with the search box. */
function open(url = '/') {
  const router = createMemoryRouter([{ path: '/', element: <Page/> }], { initialEntries: [url] });
  render(<AppProviders><RouterProvider router={router}/></AppProviders>);
  return { router, box: screen.getByRole<HTMLInputElement>('textbox', { name: /Search|Tìm/ }), query: () => new URLSearchParams(router.state.location.search).get('q') };
}
/** Let typing pause long enough for the search to run. */
const pause = () => act(async () => { await vi.advanceTimersByTimeAsync(SEARCH_DELAY_MS); });

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

it('keeps the text while accents are composed and searches after the composition', async () => {
  const { box, query } = open();
  fireEvent.compositionStart(box);
  for (const text of ['t', 'tr', 'tri', 'triê', 'triể', 'triển']) {
    fireEvent.change(box, { target: { value: text } });
    expect(box.value).toBe(text);
  }
  await pause();
  expect(query()).toBeNull();
  fireEvent.compositionEnd(box);
  await pause();
  expect(query()).toBe('triển');
  expect(box.value).toBe('triển');
});

it('searches once after typing pauses, or at once on Enter', async () => {
  const { box, query } = open();
  fireEvent.change(box, { target: { value: 'gi' } });
  fireEvent.change(box, { target: { value: 'giá' } });
  expect(query()).toBeNull();
  await pause();
  expect(query()).toBe('giá');
  fireEvent.change(box, { target: { value: 'giá vàng' } });
  await act(async () => { fireEvent.keyDown(box, { key: 'Enter' }); });
  expect(query()).toBe('giá vàng');
});

it('follows the back button and the clear button, dropping a search that has not run', async () => {
  const { router, box, query } = open('/?q=bão');
  expect(box.value).toBe('bão');
  fireEvent.change(box, { target: { value: 'bão Yagi' } });
  await pause();
  expect(query()).toBe('bão Yagi');
  await act(async () => { await router.navigate(-1); });
  expect(box.value).toBe('bão');
  await act(async () => { await router.navigate(1); });
  expect(box.value).toBe('bão Yagi');
  fireEvent.change(box, { target: { value: 'bão số 3' } });
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Clear|Xóa/ })); });
  await pause();
  expect(query()).toBeNull();
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: /Search|Tìm/ }).value).toBe('');
});
