import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppProviders, queryClient } from '../../app/context';
import type { ArchiveBackup, ArchiveRun, ArchiveSettings, StorageStats } from '../../data/archive-api';
import { ArchivePage, resultText, storageSeries } from './archive';

const settings: ArchiveSettings = { daily_time: '02:30', timezone: 'Asia/Ho_Chi_Minh', paused: true, retention_daily: 7, retention_weekly: 4,
  media_hot_days: 30, cleanup_enabled: false, revision: 3, updated_at: '2026-11-27T00:00:00Z', next_run_at: null };
const run: ArchiveRun = { id: 'run-1', trigger: 'MANUAL', steps: ['MEASURE', 'BACKUP_MONGO'], status: 'SUCCEEDED', cancel_requested: false, error: null,
  step_states: [{ type: 'MEASURE', status: 'SUCCEEDED', result: { media_bytes: 2048 } }, { type: 'BACKUP_MONGO', status: 'SUCCEEDED', result: { backup: 'b.archive.gz' } }],
  created_at: '2026-11-27T01:00:00Z', started_at: '2026-11-27T01:00:00Z', finished_at: '2026-11-27T01:02:00Z' };
const backup: ArchiveBackup = { name: 'trend_detection-20261126T193000Z.archive.gz', database: 'trend_detection', taken_at: '2026-11-26T19:30:00Z', size_bytes: 3 * 1048576 };
type Call = { url: string; method: string; body: Record<string, unknown> | undefined };

/** Answer archive calls like the server; restore requires the confirmation text. */
function backend(role: 'ADMIN' | 'VIEWER' = 'ADMIN') {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET', body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    const ok = (data: unknown, status = 200) => new Response(JSON.stringify({ success: true, data, meta: {} }), { status });
    if (url.endsWith('/auth/me')) return ok({ principal: { email: 'k@example.com', role, kind: 'user' } });
    if (url.endsWith('/archive/settings') && method === 'PUT') return ok({ ...settings, ...body, revision: 4 });
    if (url.endsWith('/archive/settings')) return ok(settings);
    if (url.endsWith('/schedule/resume')) return ok({ ...settings, paused: false, revision: 4, next_run_at: '2026-11-27T19:30:00Z' });
    if (url.includes('/archive/runs/run-1/logs')) return ok({ items: [], next: '' });
    if (url.includes('/archive/runs') && method === 'POST') return ok({ ...run, id: 'run-2', status: 'QUEUED', steps: body.steps }, 202);
    if (url.includes('/archive/runs')) return ok([run]);
    if (url.endsWith('/archive/backups')) return ok([backup]);
    if (url.includes('/archive/storage')) return ok({ items: [] });
    if (url.endsWith('/archive/restore')) {
      if (body.confirm !== 'RESTORE') return new Response(JSON.stringify({ success: false, error: { code: 'CONFIRMATION_REQUIRED', message: 'Type RESTORE' } }), { status: 422 });
      return ok({ ...run, id: 'run-3', trigger: 'RESTORE', status: 'QUEUED' }, 202);
    }
    return ok({ mode: 'production' });
  }));
  return calls;
}

/** Render the page inside the app providers and a router. */
function renderPage() { return render(<AppProviders><MemoryRouter><ArchivePage/></MemoryRouter></AppProviders>); }

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'hybrid'); vi.unstubAllGlobals(); });

describe('archive page', () => {
  it('shows the paused schedule and resumes it', async () => {
    const calls = backend();
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /Resume schedule/ }));
    await waitFor(() => expect(calls.some(call => call.url.endsWith('/schedule/resume') && call.method === 'POST')).toBe(true));
    await screen.findByRole('button', { name: /Pause schedule/ });
  });

  it('starts a run with the chosen steps in order', async () => {
    const calls = backend();
    renderPage();
    fireEvent.click(await screen.findByLabelText('Measure storage'));
    fireEvent.click(screen.getByRole('button', { name: /Run now/ }));
    await waitFor(() => expect(calls.some(call => call.method === 'POST' && call.url.endsWith('/archive/runs'))).toBe(true));
    expect(calls.find(call => call.method === 'POST' && call.url.endsWith('/archive/runs'))!.body).toEqual({ steps: ['BACKUP_MONGO', 'BACKUP_MEDIA'] });
  });

  it('restores only after review and typing RESTORE', async () => {
    const calls = backend();
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /^Restore…/ }));
    expect(screen.getByText(/Step 1 of 2/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
    const confirm = screen.getByRole('button', { name: /Restore now/ }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Type RESTORE to confirm'), { target: { value: 'restore' } });
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Type RESTORE to confirm'), { target: { value: 'RESTORE' } });
    fireEvent.click(confirm);
    await waitFor(() => expect(calls.some(call => call.url.endsWith('/archive/restore'))).toBe(true));
    expect(calls.find(call => call.url.endsWith('/archive/restore'))!.body).toEqual({ backup: backup.name, media: false, confirm: 'RESTORE' });
  });

  it('saves settings with the loaded revision', async () => {
    const calls = backend();
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Edit settings' }));
    fireEvent.change(screen.getByLabelText(/Images stay local for/), { target: { value: '45' } });
    fireEvent.click(screen.getByLabelText(/Delete local images older than the hot window/));
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }));
    await waitFor(() => expect(calls.some(call => call.method === 'PUT')).toBe(true));
    expect(calls.find(call => call.method === 'PUT')!.body).toMatchObject({ expected_revision: 3, media_hot_days: 45, cleanup_enabled: true, daily_time: '02:30' });
  });

  it('shows a viewer the runs and backups without any control', async () => {
    backend('VIEWER');
    renderPage();
    await screen.findByText(/Read-only: only an ADMIN/);
    await screen.findByText(backup.name);
    expect(screen.queryByRole('button', { name: /Resume schedule/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Run now/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Restore/ })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Edit settings' })).toBeNull();
  });

  it('says that demo mode has no archive', () => {
    localStorage.setItem('thesis.dashboard.mode', 'demo');
    renderPage();
    expect(screen.getByText(/Archive runs on the server only/)).toBeTruthy();
  });
});

describe('archive helpers', () => {
  it('converts measurements to MiB rows', () => {
    const item = { run_id: 'r', at: '2026-11-27T00:00:00Z', mongo: { data_bytes: 0, storage_bytes: 3 * 1048576, index_bytes: 1048576, collections: [] },
      media: { objects: 1, bytes: 2 * 1048576 }, remote: { objects: 1, bytes: 0 } } satisfies StorageStats;
    expect(storageSeries([item])).toEqual([{ at: item.at, mongo: 4, media: 2, remote: 0 }]);
  });

  it('formats byte results', () => {
    expect(resultText({ media_bytes: 2048, copied: 3 })).toBe('media bytes: 2.0 KiB · copied: 3');
  });
});
