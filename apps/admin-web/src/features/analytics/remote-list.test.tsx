import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, cleanup, renderHook, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { TopicsPage } from '../topics/pages';
import { usePageSize } from './remote-list';
import { fetchAnalyticsList } from '../../data/analytics-queries';
import { request } from '../../data/client';
import { useUpdateTopicCategory } from '../../data/analytics-api';
import { createDemoState } from '../../data/fixtures';

vi.mock('../../data/system-api', () => ({ useDevMode: () => false, useBacktestEnabled: () => false }));

beforeEach(() => { localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'hybrid'); queryClient.clear(); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

/** Return an HTTP success envelope with server-generated global counts and page metadata. */
function pageResponse(number = 1, size = 25) {
  return new Response(JSON.stringify({ success: true, data: [{ id: `topic-${number}`, name: `Topic ${number}`, category: 'EVENT', domain: 'NEWS', size: 12, sources: { news: 12 }, keywords: [], quality: 'COHERENT', sparkline: [1, 2], updated_at: '2026-12-08T00:00:00Z' }], meta: { page: { number, size, total_items: 90, total_pages: Math.ceil(90 / size) }, counts: { EVENT: 90, GENERAL: 5, NOISE: 0, UNANALYZED: 0, HIDDEN: 0 } } }), { headers: { 'Content-Type': 'application/json' } });
}

describe('server analytics pagination', () => {
  it('keeps demo review mutations isolated from cached live detail data', async () => {
    localStorage.setItem('thesis.dashboard.mode', 'demo');
    const demo = createDemoState();
    const cached = { topics: [demo.topics[0]], trends: [], items: [], updated_at: null };
    const key = ['analytics', 'detail', 'topics', demo.topics[0].id, null];
    queryClient.setQueryData(key, cached);
    const { result } = renderHook(() => useUpdateTopicCategory(), { wrapper: AppProviders });
    await act(async () => { await result.current.mutateAsync({ topicId: demo.topics[0].id, category: 'NOISE' }); });
    expect(queryClient.getQueryData(key)).toBe(cached);
  });

  it('sends page, size, filters and namespace instead of fetching a snapshot', async () => {
    const fetch = vi.fn().mockResolvedValue(pageResponse(2, 50)); vi.stubGlobal('fetch', fetch);
    const result = await fetchAnalyticsList('topics', new URLSearchParams('page=2&q=gold&sort=name'), 50, 'series');
    const url = new URL(String(fetch.mock.calls[0][0]), 'http://test');
    expect(url.pathname).toBe('/api/v1/admin/analytics/topics');
    expect(Object.fromEntries(url.searchParams)).toEqual({ 'page[number]': '2', 'page[size]': '50', q: 'gold', sort: 'name', namespace: 'series' });
    expect(result.page.total_items).toBe(90); expect(result.counts.GENERAL).toBe(5);
  });

  it('loads only a list, changes request on pagination and size, resets the page and restores size after reload', async () => {
    const fetch = vi.fn((path: string) => { const url = new URL(path, 'http://test'); return Promise.resolve(pageResponse(Number(url.searchParams.get('page[number]') || 1), Number(url.searchParams.get('page[size]') || 25))); });
    vi.stubGlobal('fetch', fetch);
    const user = userEvent.setup();
    const view = render(<AppProviders><MemoryRouter><TopicsPage/></MemoryRouter></AppProviders>);
    await screen.findByRole('link', { name: 'Topic 1' });
    await user.click(screen.getByRole('button', { name: 'Next page' }));
    await screen.findByRole('link', { name: 'Topic 2' });
    await user.selectOptions(screen.getByRole('combobox', { name: 'Records per page' }), '50');
    await screen.findByRole('link', { name: 'Topic 1' });
    expect(localStorage.getItem('thesis.dashboard.page-size.topics')).toBe('50');
    expect(fetch.mock.calls.every(([path]) => new URL(path, 'http://test').pathname === '/api/v1/admin/analytics/topics')).toBe(true);
    const last = new URL(String(fetch.mock.calls.at(-1)![0]), 'http://test');
    expect(last.searchParams.get('page[number]')).toBe('1'); expect(last.searchParams.get('page[size]')).toBe('50');
    expect(screen.getByRole('tab', { name: /General.*5/ })).toBeTruthy();
    view.unmount(); queryClient.clear();
    render(<AppProviders><MemoryRouter><TopicsPage/></MemoryRouter></AppProviders>);
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Records per page' })).toHaveValue('50'));
  });

  it('falls back from invalid stored sizes and keeps working when browser storage denies writes', () => {
    localStorage.setItem('thesis.dashboard.page-size.topics', '999');
    const { result } = renderHook(() => usePageSize('topics'));
    expect(result.current.size).toBe(25);
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('Denied', 'SecurityError'); });
    act(() => result.current.save(100));
    expect(result.current.size).toBe(100); expect(result.current.error).toContain('Could not save preferences');
  });

  it('distinguishes request timeout from offline errors and preserves intentional cancellation', async () => {
    const controller = new AbortController(); controller.abort();
    vi.spyOn(AbortSignal, 'timeout').mockReturnValue(controller.signal);
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new DOMException('Timed out', 'TimeoutError')));
    await expect(request('/test')).rejects.toMatchObject({ code: 'REQUEST_TIMEOUT' });
    await expect(request('/test', { signal: controller.signal })).rejects.toBeInstanceOf(DOMException);
  });
});
