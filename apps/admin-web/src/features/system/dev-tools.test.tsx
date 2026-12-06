import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { DevToolsPage, missingVersion } from './dev-tools';

type Call = { url: string; method: string; body: Record<string, unknown> | undefined; key: string | null };
const preview = { evaluated_at: '2026-11-10T04:17:00Z', earliest: '2026-08-12T05:00:00Z', window_hours: 2160, documents: 66000, missing_vectors: 120, preprocessing_version: 'v3', stored_versions: { v2: 66711, v3: 66000 } };

/** Answer dev tool calls like the server in the given system mode. */
function backend(mode: 'dev' | 'production' = 'dev') {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const headers = new Headers(init?.headers);
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : undefined, key: headers.get('Idempotency-Key') });
    const data = url.startsWith('/api/v1/admin/system/info') ? { mode }
      : url.endsWith('/reset-analytics') ? { id: 'r1', at: '2026-11-24T03:00:00Z', include_backtests: true, deleted: { topics: 31, topic_assignments: 34066 } }
        : url.includes('/dev/recluster') && init?.method === 'POST' ? { id: 'run-42' }
          : url.includes('/dev/recluster') ? preview : {};
    return new Response(JSON.stringify({ success: true, data, meta: {} }), { status: 200 });
  }));
  return calls;
}

/** Render the page inside a router that records where it navigates. */
function renderPage() {
  render(<AppProviders><MemoryRouter initialEntries={['/admin/system/dev']}><Routes>
    <Route path="/admin/system/dev" element={<DevToolsPage/>}/>
    <Route path="/admin/processing/runs/:id" element={<p>run page</p>}/>
  </Routes></MemoryRouter></AppProviders>);
}

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'hybrid'); vi.unstubAllGlobals(); });

describe('version check', () => {
  it('warns only when another version is stored but none of the selected one is in the window', () => {
    expect(missingVersion({ ...preview, documents: 0, stored_versions: { v2: 66711 } })).toBe(true);
    expect(missingVersion({ ...preview, documents: 0, stored_versions: {} })).toBe(false);
    expect(missingVersion(preview)).toBe(false);
  });
});

describe('dev tools', () => {
  it('needs dev mode', async () => {
    backend('production');
    renderPage();
    await screen.findByText(/available only when the backend runs in dev mode/);
  });

  it('resets only after RESET is typed and reports what was deleted', async () => {
    const calls = backend();
    renderPage();
    const button = await screen.findByRole('button', { name: /Delete topics and trends/ });
    expect(button).toBeDisabled();
    fireEvent.click(screen.getByLabelText(/Also delete the results of every backtest series/));
    fireEvent.change(screen.getByLabelText('Type RESET to confirm'), { target: { value: 'RESET' } });
    fireEvent.click(button);
    await screen.findByText('34,066');
    expect(calls.find(call => call.url.endsWith('/reset-analytics'))!.body).toEqual({ include_backtests: true, confirm: 'RESET' });
  });

  it('previews the window and starts the re-cluster run with an idempotency key', async () => {
    const calls = backend();
    renderPage();
    await screen.findByText(/2,160 hours \(90 days\)/);
    expect(screen.getByText(/will encode 120 documents on Modal/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Start re-cluster run/ }));
    await screen.findByText('run page');
    const post = calls.find(call => call.method === 'POST' && call.url.endsWith('/dev/recluster'))!;
    expect(post.body).toEqual({});
    await waitFor(() => expect(post.key).toMatch(/^[0-9a-f-]{36}$/));
  });
});
