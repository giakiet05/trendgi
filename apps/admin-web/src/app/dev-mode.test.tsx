import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { AppProviders, queryClient } from './context';
import { AppLayout } from './layout';
import { MovedTo } from './moved';
import { fetchAnalytics } from '../data/analytics-api';
import { sources } from '../data/contracts';
import { setAnalyticsNamespace } from '../data/namespace';
import { OffsetResetPanel } from '../features/pipeline/offset-reset';
import { BacktestsPage } from '../features/pipeline/backtests';

const series = { id: 's1', name: 'nov-week', from: '2026-11-01T00:00:00Z', to: '2026-11-02T00:00:00Z', step_hours: 6, status: 'RUNNING', next_at: null,
  run_ids: ['r1'], active_run_id: 'r1', error: '', created_at: '2026-11-23T00:00:00Z', updated_at: '2026-11-23T00:00:00Z', finished_at: null, total: 5, completed: 0 };
const preview = { id: '', requested_at: '2026-11-23T00:00:00Z', target: 'latest', at: null, reason: '', partitions: [{ topic: 'raw-news', partition: 0, low: 0, high: 50, before: 10, after: 50 }] };

/** Answer backend calls by path; records every request for assertions. */
function backend(mode: 'dev' | 'production', version = 'v0.8.0', backtestEnabled?: boolean) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const data = url.startsWith('/api/v1/auth/me') ? { principal: { email: 'admin@example.org', role: 'ADMIN', kind: 'user' } }
      : url.startsWith('/api/v1/admin/system/info') ? { mode, ...(backtestEnabled === undefined ? {} : { backtest_enabled: backtestEnabled }), version }
      : url.includes('/backtests') ? (init?.method === 'POST' ? series : [series])
        : url.endsWith('/pipeline/config') ? { revision: 3, fields: [{ key: 'embedding_profile', group: 'embedding', label: 'Embedding profile', description: '', kind: 'enum', options: ['bge-m3', 'e5-large'] }], values: { embedding_profile: 'e5-large' } }
        : url.includes('/offset-resets') ? (init?.method === 'POST' ? preview : [])
          : {};
    return new Response(JSON.stringify({ success: true, data, meta: {} }), { status: 200 });
  });
  vi.stubGlobal('fetch', fetchMock);
  return calls;
}

/** Show the current path so redirects can be asserted. */
function Where() { const { pathname, search } = useLocation(); return <output>{pathname}{search}</output>; }

beforeEach(() => {
  queryClient.clear();
  localStorage.clear();
  sessionStorage.clear();
  localStorage.setItem('thesis.dashboard.mode', 'hybrid');
  setAnalyticsNamespace(null);
});

describe('release version', () => {
  it('shows the dashboard version and flags a server on another release', async () => {
    window.__DASHBOARD_CONFIG__ = { dataMode: 'hybrid', version: 'v0.8.0' };
    backend('production', 'v0.7.2');
    render(<AppProviders><MemoryRouter initialEntries={['/admin']}><Routes><Route element={<AppLayout/>}><Route path="/admin" element={null}/></Route></Routes></MemoryRouter></AppProviders>);
    expect((await screen.findAllByText('· server v0.7.2'))[0].closest('.sidebar-footer')).toHaveClass('version-mismatch');
    window.__DASHBOARD_CONFIG__ = undefined;
  });

  it('shows one version when dashboard and server match', async () => {
    window.__DASHBOARD_CONFIG__ = { dataMode: 'hybrid', version: 'v0.8.0' };
    backend('production', 'v0.8.0');
    render(<AppProviders><MemoryRouter initialEntries={['/admin']}><Routes><Route element={<AppLayout/>}><Route path="/admin" element={null}/></Route></Routes></MemoryRouter></AppProviders>);
    const footer = screen.getAllByText('Version v0.8.0')[0].closest('.sidebar-footer');
    await waitFor(() => expect(footer).toHaveAttribute('title', 'Dashboard v0.8.0 · server v0.8.0'));
    expect(footer).not.toHaveClass('version-mismatch');
    window.__DASHBOARD_CONFIG__ = undefined;
  });
});

describe('system mode', () => {
  it('shows the DEV pill and dev-only navigation in dev mode', async () => {
    backend('dev');
    render(<AppProviders><MemoryRouter initialEntries={['/admin']}><Routes><Route element={<AppLayout/>}><Route path="/admin" element={null}/></Route></Routes></MemoryRouter></AppProviders>);
    expect(await screen.findByText('DEV')).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: /Backtests/ }).length).toBeGreaterThan(0);
    expect(screen.getByText('Collection')).toBeInTheDocument();
    // One operator sidebar (plan v0.6): analysis pages sit beside collection and processing, no workspace switch.
    expect(screen.getAllByRole('link', { name: /Insights/ })[0]).toHaveAttribute('href', '/admin/insights');
    expect(screen.getAllByRole('link', { name: /Topics/ })[0]).toHaveAttribute('href', '/admin/topics');
    expect(screen.queryByRole('navigation', { name: 'Workspace' })).not.toBeInTheDocument();
  });

  it('hides dev-only features in production mode', async () => {
    const calls = backend('production');
    render(<AppProviders><MemoryRouter initialEntries={['/admin']}><Routes><Route element={<AppLayout/>}><Route path="/admin" element={null}/></Route></Routes></MemoryRouter></AppProviders>);
    await waitFor(() => expect(calls.some(call => call.url === '/api/v1/admin/system/info')).toBe(true));
    expect(screen.queryByText('DEV')).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Backtests/ })).not.toBeInTheDocument();
    expect(await screen.findByRole('link', { name: /Runs/ })).toHaveAttribute('href', '/admin/processing');
  });

  it('selects a backtest series from ?namespace= on the user pages', async () => {
    backend('dev');
    render(<AppProviders><MemoryRouter initialEntries={['/admin/trends?namespace=nov-week']}><Routes><Route element={<AppLayout/>}><Route path="/admin/trends" element={null}/></Route></Routes></MemoryRouter></AppProviders>);
    expect(await screen.findByText('nov-week', { selector: 'strong' })).toBeInTheDocument();
  });
});

describe('moved admin routes', () => {
  it.each([
    ['/admin/pipeline/runs/abc?x=1', '/admin/processing/runs/abc?x=1'],
    ['/admin/runs/r1', '/admin/scrapers/runs/r1'],
  ])('redirects %s to %s', async (from, to) => {
    render(<MemoryRouter initialEntries={[from]}><Routes>
      <Route path="/admin/pipeline/*" element={<MovedTo from="/admin/pipeline" to="/admin/processing"/>}/>
      <Route path="/admin/runs/*" element={<MovedTo from="/admin/runs" to="/admin/scrapers/runs"/>}/>
      <Route path="*" element={<Where/>}/>
    </Routes></MemoryRouter>);
    expect(await screen.findByText(to)).toBeInTheDocument();
  });
});

describe('analytics namespace', () => {
  it('reads a series snapshot only when a namespace is given', async () => {
    const calls = backend('dev');
    await fetchAnalytics(undefined, null);
    await fetchAnalytics(undefined, 'nov week');
    expect(calls.map(call => call.url)).toEqual(['/api/v1/admin/analytics/snapshot', '/api/v1/admin/analytics/snapshot?namespace=nov%20week']);
  });
});

describe('offset reset', () => {
  it('previews before confirming and sends the chosen target', async () => {
    const calls = backend('production');
    render(<AppProviders><MemoryRouter><OffsetResetPanel disabled={false}/></MemoryRouter></AppProviders>);
    fireEvent.click(await screen.findByRole('button', { name: /Reset read point/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Latest' }));
    expect(screen.getByRole('button', { name: 'Confirm reset' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByText('40 skipped')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Confirm reset' }));
    await waitFor(() => expect(calls.some(call => call.url === '/api/v1/admin/pipeline/offset-resets' && call.init?.method === 'POST')).toBe(true));
    const body = JSON.parse(String(calls.find(call => call.url === '/api/v1/admin/pipeline/offset-resets/preview')?.init?.body));
    expect(body).toMatchObject({ target: 'latest', at: null });
  });

  it('is disabled while an ingest run is active', async () => {
    backend('production');
    render(<AppProviders><MemoryRouter><OffsetResetPanel disabled/></MemoryRouter></AppProviders>);
    expect(await screen.findByRole('button', { name: /Reset read point/ })).toBeDisabled();
  });
});

describe('backtests page', () => {
  it('lists series with progress and a link to their results', async () => {
    backend('dev');
    render(<AppProviders><MemoryRouter><BacktestsPage/></MemoryRouter></AppProviders>);
    expect(await screen.findByText('nov-week')).toBeInTheDocument();
    expect(screen.getByText(/0\/5 runs/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View results' })).toHaveAttribute('href', '/admin/trends?namespace=nov-week');
  });

  it('validates the form before creating a series', async () => {
    const calls = backend('dev');
    render(<AppProviders><MemoryRouter><BacktestsPage/></MemoryRouter></AppProviders>);
    fireEvent.click(await screen.findByRole('button', { name: /New series/ }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Start series' })).toBeEnabled());
    fireEvent.change(screen.getByLabelText(/Name/), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start series' }));
    expect(screen.getByText(/3-40 lowercase/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Name/), { target: { value: 'nov-week-2' } });
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-11-01T00:00' } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-11-02T00:00' } });
    expect(screen.getByText(/^5 runs/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Start series' }));
    await waitFor(() => expect(calls.some(call => call.url === '/api/v1/admin/pipeline/backtests' && call.init?.method === 'POST')).toBe(true));
  });

  it('fixes an embedding profile for a new series', async () => {
    const calls = backend('dev');
    render(<AppProviders><MemoryRouter><BacktestsPage/></MemoryRouter></AppProviders>);
    fireEvent.click(await screen.findByRole('button', { name: /New series/ }));
    fireEvent.change(screen.getByLabelText(/Name/), { target: { value: 'bge-week' } });
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-11-01T00:00' } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-11-02T00:00' } });
    fireEvent.change(await screen.findByLabelText('Add a parameter'), { target: { value: 'embedding_profile' } });
    fireEvent.change(screen.getByLabelText(/Embedding profile/), { target: { value: 'bge-m3' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start series' }));
    await waitFor(() => {
      const post = calls.find(call => call.url === '/api/v1/admin/pipeline/backtests' && call.init?.method === 'POST');
      expect(JSON.parse(String(post?.init?.body)).parameters).toEqual({ embedding_profile: 'bge-m3', analysis_mode: 'none', data_sources: sources, discovery_scope: 'all' });
    });
  });

  it('shows Backtests and NamespaceBar in production mode when backtest_enabled is true while keeping Dev tools hidden', async () => {
    backend('production', 'v0.9.18', true);
    render(<AppProviders><MemoryRouter initialEntries={['/admin/trends?namespace=nov-week']}><Routes><Route element={<AppLayout/>}><Route path="/admin/trends" element={null}/></Route></Routes></MemoryRouter></AppProviders>);
    expect(await screen.findByText('nov-week', { selector: 'strong' })).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: /Backtests/ }).length).toBeGreaterThan(0);
    expect(screen.queryByRole('link', { name: /Dev tools/ })).not.toBeInTheDocument();
    expect(screen.queryByText('DEV')).not.toBeInTheDocument();
  });

  it('explains that backtests need BACKTEST_ENABLED or APP_MODE=dev', async () => {
    backend('production');
    render(<AppProviders><MemoryRouter><BacktestsPage/></MemoryRouter></AppProviders>);
    expect(await screen.findByText(/BACKTEST_ENABLED=true/)).toBeInTheDocument();
  });
});
