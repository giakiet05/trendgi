import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { setAnalyticsNamespace } from '../../data/namespace';
import { createDemoState } from '../../data/fixtures';
import { demoSnapshot } from '../../data/demo-store';
import { hideTopicAction, performAction, trendLabelsCsvUrl } from '../../data/analytics-api';
import type { DemoState, ManualAction } from '../../data/contracts';
import { topicCategory, topicTitle } from './parts';
import { filterTopics, TopicsPage } from '../topics/pages';
import { filterTrends, TrendDetailPage, TrendsPage } from '../trends/pages';
import { stateText } from './manual-actions';

type Call = { url: string; method: string; body: unknown };

/** Answer analytics calls from a fixed snapshot and record every request; `history` is returned for action lookups. */
function backend(state: DemoState, history: ManualAction[] = []) {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const parsed = new URL(url, 'http://test');
    const path = parsed.pathname;
    const match = path.match(/^\/api\/v1\/admin\/analytics\/(topics|trends)\/([^/]+)(?:\/([^/]+))?$/);
    if (match && init?.method && init.method !== 'GET') {
      const [, collection, id, action] = match;
      const body = init.body ? JSON.parse(String(init.body)) : {};
      if (collection === 'topics') {
        const topic = state.topics.find(item => item.id === id)!;
        if (action === 'hide') topic.hidden = { reason: body.reason, note: body.note || '', at: new Date().toISOString() };
        if (action === 'unhide') topic.hidden = null;
      } else {
        const trend = state.trends.find(item => item.id === id)!;
        if (action === 'dismiss') { trend.dismissal = { reason: body.reason, note: body.note || '', at: new Date().toISOString(), status_before: trend.status }; trend.status = 'DISMISSED'; trend.dismissed_by = 'USER'; }
        if (action === 'restore') { trend.status = trend.dismissal!.status_before; trend.dismissal = null; trend.dismissed_by = null; }
        if (action === 'label') trend.label = body.value ? { value: body.value, note: body.note || '', at: new Date().toISOString() } : null;
      }
    }
    if (path === '/api/v1/admin/analytics/topics' && !init?.method) {
      const params = parsed.searchParams, tab = params.get('tab') || 'EVENT';
      const base = new URLSearchParams(params); base.delete('tab');
      const candidates = filterTopics(state.topics, state.trends, base);
      const counts: Record<string, number> = { EVENT: 0, GENERAL: 0, NOISE: 0, UNANALYZED: 0, HIDDEN: 0 };
      for (const topic of candidates) counts[topic.hidden ? 'HIDDEN' : topicCategory(topic)]++;
      const filtered = candidates.filter(topic => tab === 'HIDDEN' ? Boolean(topic.hidden) : !topic.hidden && topicCategory(topic) === tab);
      const size = Number(params.get('page[size]')), page = Number(params.get('page[number]'));
      const rows = filtered.slice((page - 1) * size, page * size).map(topic => ({ id: topic.id, name: topicTitle(topic), category: topicCategory(topic), domain: null, size: topic.size, sources: topic.sources, keywords: topic.keywords, quality: topic.analysis?.coherence, hidden: topic.hidden, reviewed: Boolean(topic.category_override), sparkline: [] }));
      return new Response(JSON.stringify({ success: true, data: rows, meta: { counts, page: { number: page, size, total_items: filtered.length, total_pages: Math.ceil(filtered.length / size) } } }));
    }
    if (match && !match[3] && (!init?.method || init.method === 'GET')) {
      return new Response(JSON.stringify({ success: true, data: { topics: state.topics, trends: state.trends, items: state.items, updated_at: state.updated_at }, meta: {} }));
    }
    const data = url.startsWith('/api/v1/admin/system/info') ? { mode: 'production' }
      : url.startsWith('/api/v1/admin/analytics/snapshot') ? { topics: state.topics, trends: state.trends, items: state.items, updated_at: state.updated_at }
        : url.startsWith('/api/v1/admin/analytics/actions') ? history
          : url.endsWith('/analyses') ? []
            : {};
    return new Response(JSON.stringify({ success: true, data, meta: {} }), { status: 200 });
  }));
  return calls;
}

/** Render a user page in hybrid mode at a route. */
function renderAt(path: string, routePath: string, element: ReactNode) {
  return render(<AppProviders><MemoryRouter initialEntries={[path]}><Routes><Route path={routePath} element={element}/></Routes></MemoryRouter></AppProviders>);
}

beforeEach(() => {
  queryClient.clear();
  localStorage.clear();
  sessionStorage.clear();
  localStorage.setItem('thesis.dashboard.mode', 'hybrid');
  setAnalyticsNamespace(null);
});

describe('topic hide', () => {
  it('sends the reason and note, moves the topic to Hidden, and unhides it', async () => {
    const state = createDemoState(), topic = state.topics[0], title = topic.analysis!.name!;
    const calls = backend(state);
    renderAt('/admin/topics', '/admin/topics', <TopicsPage/>);
    fireEvent.click(await screen.findByRole('button', { name: `Hide ${title}` }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Reason'), { target: { value: 'DUPLICATE' } });
    fireEvent.change(within(dialog).getByLabelText('Note'), { target: { value: '  same as metro topic ' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Hide topic' }));
    await waitFor(() => expect(calls.find(call => call.url === `/api/v1/admin/analytics/topics/${topic.id}/hide`)).toMatchObject({ method: 'POST', body: { reason: 'DUPLICATE', note: 'same as metro topic' } }));
    await waitFor(() => expect(screen.queryByRole('link', { name: title })).not.toBeInTheDocument());

    fireEvent.click(screen.getByRole('tab', { name: /Hidden/ }));
    expect(await screen.findByRole('link', { name: title })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: `Unhide ${title}` }));
    await waitFor(() => expect(calls.some(call => call.url === `/api/v1/admin/analytics/topics/${topic.id}/unhide` && call.method === 'POST')).toBe(true));
    await waitFor(() => expect(screen.queryByRole('link', { name: title })).not.toBeInTheDocument());
  });

  it('omits an empty note and updates the demo store in demo mode', async () => {
    const plan = hideTopicAction('t1', { reason: 'SPAM', note: '   ' });
    expect(plan.body).toEqual({ reason: 'SPAM' });
    const target = demoSnapshot().topics.find(topic => !topic.hidden)!;
    await performAction('demo', hideTopicAction(target.id, { reason: 'OTHER' }));
    expect(demoSnapshot().topics.find(topic => topic.id === target.id)?.hidden).toMatchObject({ reason: 'OTHER', note: '' });
  });
});

describe('trend review', () => {
  it('dismisses with a reason, restores the previous status, and shows the history', async () => {
    const state = createDemoState(), trend = state.trends[1];
    const history: ManualAction[] = [{ id: 'a1', subject: 'TREND', subject_id: trend.id, action: 'LABEL', reason: null, note: 'checked against news', before: null, after: { value: 'CONFIRMED' }, at: '2026-11-23T00:00:00Z' }];
    const calls = backend(state, history);
    renderAt(`/admin/trends/${trend.id}`, '/admin/trends/:id', <TrendDetailPage/>);
    expect(await screen.findByText('checked against news')).toBeInTheDocument();
    expect(screen.getByText('value: CONFIRMED')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Dismiss$/ }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Reason'), { target: { value: 'NOT_AN_EVENT' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Dismiss trend' }));
    await waitFor(() => expect(calls.find(call => call.url === `/api/v1/admin/analytics/trends/${trend.id}/dismiss`)).toMatchObject({ method: 'POST', body: { reason: 'NOT_AN_EVENT' } }));
    expect(await screen.findByText(/Dismissed by user · Not an event/)).toBeInTheDocument();
    expect(calls.filter(call => call.url.startsWith('/api/v1/admin/analytics/actions')).length).toBeGreaterThan(1);

    fireEvent.click(screen.getByRole('button', { name: /Restore/ }));
    await waitFor(() => expect(calls.some(call => call.url === `/api/v1/admin/analytics/trends/${trend.id}/restore` && call.method === 'POST')).toBe(true));
    expect(await screen.findByRole('button', { name: /^Dismiss$/ })).toBeInTheDocument();
    expect(screen.getAllByText('Rising').length).toBeGreaterThan(0);
  });

  it('toggles the label on and off', async () => {
    const state = createDemoState(), trend = state.trends[1];
    const calls = backend(state);
    renderAt(`/admin/trends/${trend.id}`, '/admin/trends/:id', <TrendDetailPage/>);
    const confirm = await screen.findByRole('button', { name: /^Confirm$/ });
    expect(confirm).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(confirm);
    await waitFor(() => expect(screen.getByRole('button', { name: /^Confirm$/ })).toHaveAttribute('aria-pressed', 'true'));
    fireEvent.click(screen.getByRole('button', { name: /^Confirm$/ }));
    await waitFor(() => expect(screen.getByRole('button', { name: /^Confirm$/ })).toHaveAttribute('aria-pressed', 'false'));
    const labels = calls.filter(call => call.url === `/api/v1/admin/analytics/trends/${trend.id}/label`);
    expect(labels.map(call => [call.method, call.body])).toEqual([['PUT', { value: 'CONFIRMED' }], ['PUT', { value: null }]]);
  });
});

describe('trend list', () => {
  it('links the label export in live mode only', async () => {
    backend(createDemoState());
    const { unmount } = renderAt('/admin/trends', '/admin/trends', <TrendsPage/>);
    expect(await screen.findByRole('link', { name: /Export labels/ })).toHaveAttribute('href', trendLabelsCsvUrl);
    unmount();
    localStorage.setItem('thesis.dashboard.mode', 'demo');
    renderAt('/admin/trends', '/admin/trends', <TrendsPage/>);
    expect(await screen.findByRole('heading', { name: 'Trends' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Export labels/ })).not.toBeInTheDocument();
  });

  it('filters user dismissals and labels', () => {
    const state = createDemoState();
    const dismissed = filterTrends(state.trends, state.items, new URLSearchParams('status=USER_DISMISSED'));
    expect(dismissed.map(trend => trend.id)).toEqual([state.trends[8].id]);
    expect(filterTrends(state.trends, state.items, new URLSearchParams('status=ALL&label=CONFIRMED')).map(trend => trend.id)).toEqual([state.trends[0].id]);
    expect(filterTrends(state.trends, state.items, new URLSearchParams('status=ALL&label=NONE')).some(trend => trend.id === state.trends[0].id)).toBe(false);
  });

  it('summarizes action states', () => {
    expect(stateText(null)).toBe('—');
    expect(stateText({ status: 'RISING', dismissal: { reason: 'X' } })).toBe('status: RISING');
    expect(stateText('HIDDEN')).toBe('HIDDEN');
  });
});
