import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router';
import { PublicSitePage, publicTopicUrl, RankCell, TopicPublicationPanel } from './page';
import type { PublicationRow, PublicationRules, PublicationSummary } from '../../data/publication-api';

let mockMode: 'hybrid' | 'demo' = 'hybrid';
let mockIsAdmin = true;

vi.mock('../../app/context', () => ({
  usePreferences: () => ({ mode: mockMode, setMode: vi.fn(), theme: 'light', setTheme: vi.fn(), storageError: null }),
}));

vi.mock('../../data/auth-api', () => ({
  useAuth: () => ({ principal: { email: 'admin@example.com', role: mockIsAdmin ? 'ADMIN' : 'VIEWER', kind: 'user' }, isAdmin: mockIsAdmin, signOut: vi.fn() }),
}));

/** One admin row as the server returns it. */
function row(overrides: Partial<PublicationRow> = {}): PublicationRow {
  return {
    id: 'cccc3333-0000-5000-8000-000000000003', short_id: 'cccc3333', slug: 'tai-nan-lien-hoan', name: 'Tai nạn liên hoàn trên cao tốc', domain: null,
    decision: { placement: 'PENDING', reason: 'high_risk_review' }, publication: null, rank: null, previous_rank: null, items: 80,
    sources: { news: 3, facebook: 2 }, open_trend: { id: 't-1', status: 'FALLING', risk: 'HIGH' }, development: 'Giao thông ùn tắc nhiều giờ',
    summary: 'Nhiều xe va chạm.', last_seen_at: '2026-12-05T07:00:00Z', trend: { status: 'FALLING', number: 1, started_at: '2026-12-05T01:00:00Z' }, ...overrides,
  };
}

const summary: PublicationSummary = { live: 2, auto: 1, approved: 1, pinned: 1, pending: 1, oldest_pending_since: '2026-12-05T02:00:00Z', hidden_by_admin: 0, archive: 4, evaluated_at: '2026-12-05T07:00:00Z' };
const rules: PublicationRules = { high_risk: 'QUEUE', archive_enabled: true, channel_name_min_followers: 100000 };
const live = row({ id: 'bbbb2222-0000-5000-8000-000000000002', short_id: 'bbbb2222', slug: 'mua-lon', name: 'Mưa lớn gây ngập TP.HCM',
  decision: { placement: 'RANKED', reason: 'rules' }, rank: 1, previous_rank: 3, open_trend: { id: 't-2', status: 'RISING', risk: 'LOW' }, trend: { status: 'RISING', number: 2, started_at: '2026-12-05T01:00:00Z' } });

type Call = { url: string; method: string; body: unknown };
let calls: Call[] = [];

/** Fake backend for the publication routes. */
function installFetch() {
  calls = [];
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input), method = init?.method ?? 'GET';
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const ok = (data: unknown) => new Response(JSON.stringify({ success: true, data, meta: { request_id: 'r' } }), { status: 200 });
    if (url.endsWith('/summary')) return ok(summary);
    if (url.endsWith('/rules')) return ok(method === 'PUT' ? calls.at(-1)!.body : rules);
    if (url.includes('/topics?view=pending')) return ok([row()]);
    if (url.includes('/topics?view=live')) return ok([live]);
    if (url.includes('/topics?view=hidden')) return ok([]);
    if (method === 'POST') return ok(row({ decision: { placement: 'RANKED', reason: 'approved' } }));
    if (url.includes('/topics/missing')) return new Response(JSON.stringify({ success: false, error: { code: 'TOPIC_NOT_FOUND', message: 'Topic was not found.' } }), { status: 404 });
    if (url.includes('/topics/')) return ok(live);
    return new Response('{}', { status: 500 });
  }));
}

function renderWithProviders(node: React.ReactNode, path = '/admin/public') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}>{node}</MemoryRouter></QueryClientProvider>);
}

beforeEach(() => { mockMode = 'hybrid'; mockIsAdmin = true; installFetch(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe('PublicSitePage', () => {
  it('shows the review queue with counts and approves a topic', async () => {
    renderWithProviders(<PublicSitePage/>);
    expect(await screen.findByRole('button', { name: 'Tai nạn liên hoàn trên cao tốc' })).toBeInTheDocument();
    expect(screen.getByText('HIGH risk trend')).toBeInTheDocument();
    expect((await screen.findByText('1 auto')).parentElement).toHaveTextContent('1 auto 1 approved 1 pinned');
    const preview = screen.getByText('Preview on the public site').closest('section')!;
    expect(within(preview).getByText('Giao thông ùn tắc nhiều giờ')).toBeInTheDocument();
    expect(within(preview).getByRole('link', { name: /Open page/ })).toHaveAttribute('href', 'https://trendgi.io.vn/chu-de/tai-nan-lien-hoan-cccc3333');
    await userEvent.click(within(preview).getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(calls.some(call => call.method === 'POST' && call.url.endsWith('/cccc3333-0000-5000-8000-000000000003/approve'))).toBe(true));
  });

  it('requires a reason before hiding', async () => {
    renderWithProviders(<PublicSitePage/>);
    const preview = (await screen.findByText('Preview on the public site')).closest('section')!;
    await userEvent.click(within(preview).getByRole('button', { name: 'Hide' }));
    const dialog = await screen.findByRole('dialog');
    const confirm = within(dialog).getByRole('button', { name: 'Hide' });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText('Reason'), 'Chưa kiểm chứng');
    await userEvent.click(confirm);
    await waitFor(() => expect(calls.find(call => call.url.endsWith('/hide'))?.body).toEqual({ reason: 'Chưa kiểm chứng' }));
  });

  it('lists live topics with rank movement and saves rules', async () => {
    renderWithProviders(<PublicSitePage/>, '/admin/public?tab=live');
    expect(await screen.findByRole('button', { name: 'Mưa lớn gây ngập TP.HCM' })).toBeInTheDocument();
    expect(screen.getAllByText('#1').length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole('tab', { name: /Rules/ }));
    const input = await screen.findByLabelText('Show channel names from');
    await userEvent.clear(input);
    await userEvent.type(input, '50000');
    await userEvent.click(screen.getByRole('button', { name: 'Save rules' }));
    await waitFor(() => expect(calls.find(call => call.method === 'PUT')?.body).toMatchObject({ channel_name_min_followers: 50000, high_risk: 'QUEUE' }));
  });

  it('hides actions from viewers', async () => {
    mockIsAdmin = false;
    renderWithProviders(<PublicSitePage/>);
    await screen.findByRole('button', { name: 'Tai nạn liên hoàn trên cao tốc' });
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it('explains that demo mode has no public site data', () => {
    mockMode = 'demo';
    renderWithProviders(<PublicSitePage/>);
    expect(screen.getByText(/works on live data only/)).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });
});

describe('TopicPublicationPanel', () => {
  it('shows the placement and rank of a topic', async () => {
    renderWithProviders(<TopicPublicationPanel topicId="bbbb2222-0000-5000-8000-000000000002"/>);
    expect(await screen.findByText('Ranked')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Pin' })).toBeInTheDocument();
  });

  it('says when a topic is not a candidate', async () => {
    renderWithProviders(<TopicPublicationPanel topicId="missing"/>);
    expect(await screen.findByText('This topic is not a candidate for the public site.')).toBeInTheDocument();
  });

  it('does not ask the server about a topic that never had a trend', () => {
    renderWithProviders(<TopicPublicationPanel topicId="missing" candidate={false}/>);
    expect(screen.getByText('This topic is not a candidate for the public site.')).toBeInTheDocument();
    expect(calls.filter(call => call.url.includes('/publication/topics/'))).toHaveLength(0);
  });
});

describe('helpers', () => {
  it('builds public URLs and rank movement', () => {
    expect(publicTopicUrl({ slug: 'gia-vang', short_id: 'aaaa1111' })).toBe('https://trendgi.io.vn/chu-de/gia-vang-aaaa1111');
    const { container, rerender } = render(<RankCell rank={2} previous={5}/>);
    expect(container.textContent).toBe('#23');
    rerender(<RankCell rank={4} previous={null}/>);
    expect(container.textContent).toBe('#4New');
    rerender(<RankCell rank={null} previous={null}/>);
    expect(container.textContent).toBe('—');
  });
});
