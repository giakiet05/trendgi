import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppProviders, queryClient } from '../../app/context';
import { progressText, type ArchiveBackup, type ArchiveRun, type ArchiveSettings, type DriveView, type StorageStats } from '../../data/archive-api';
import type { RunLogEntry } from '../../data/contracts';
import { ArchivePage, resultText, storageSeries } from './archive';
import { ArchiveRunPage, latestProgress } from './archive-run';

const settings: ArchiveSettings = { daily_time: '02:30', timezone: 'Asia/Ho_Chi_Minh', paused: true, retention_daily: 7, retention_weekly: 4,
  media_hot_days: 30, cleanup_enabled: false, revision: 3, updated_at: '2026-11-27T00:00:00Z', next_run_at: null };
const run: ArchiveRun = { id: 'run-1', trigger: 'MANUAL', steps: ['MEASURE', 'BACKUP_MONGO'], status: 'SUCCEEDED', cancel_requested: false, error: null,
  step_states: [{ type: 'MEASURE', status: 'SUCCEEDED', result: { media_bytes: 2048 } }, { type: 'BACKUP_MONGO', status: 'SUCCEEDED', result: { backup: 'b.archive.gz' } }],
  created_at: '2026-11-27T01:00:00Z', started_at: '2026-11-27T01:00:00Z', finished_at: '2026-11-27T01:02:00Z' };
const backup: ArchiveBackup = { name: 'trend_detection-20261126T193000Z.archive.gz', database: 'trend_detection', taken_at: '2026-11-26T19:30:00Z', size_bytes: 3 * 1048576 };
type Call = { url: string; method: string; body: Record<string, unknown> | undefined };

const connectedDrive: DriveView = { connect_enabled: true, redirect_uri: 'http://localhost:3090/api/v1/admin/archive/drive/callback',
  status: { kind: 'drive', remote: 'gdrive:socitrend-archive', remote_name: 'gdrive', configured: true, email: 'owner@example.com', connected_at: '2026-11-29T14:00:00Z',
    connected_by: 'k@example.com', quota: { total_bytes: 16 * 1073741824, used_bytes: 4 * 1073741824, free_bytes: 12 * 1073741824, trashed_bytes: 0 }, problem: '', checked_at: '2026-11-29T14:05:00Z' } };
const disconnectedDrive: DriveView = { ...connectedDrive, status: { ...connectedDrive.status, configured: false, email: '', connected_at: null, connected_by: '', quota: null } };
const runningRun: ArchiveRun = { ...run, id: 'run-9', status: 'RUNNING', finished_at: null, steps: ['BACKUP_MONGO', 'BACKUP_MEDIA'],
  step_states: [{ type: 'BACKUP_MONGO', status: 'SUCCEEDED', started_at: '2026-11-27T01:00:00Z', finished_at: '2026-11-27T01:02:00Z', result: { backup: 'b.archive.gz' } },
    { type: 'BACKUP_MEDIA', status: 'RUNNING', started_at: '2026-11-27T01:02:00Z' }] };
const runLines: RunLogEntry[] = [
  { id: '1', run_id: 'run-9', kind: 'ARCHIVE', step: 'BACKUP_MONGO', at: '2026-11-27T01:01:00Z', level: 'INFO', message: 'dump written', exception: null },
  { id: '2', run_id: 'run-9', kind: 'ARCHIVE', step: 'BACKUP_MEDIA', at: '2026-11-27T01:03:00Z', level: 'INFO', message: 'progress', exception: null,
    fields: { bytes: 1048576, total_bytes: 4194304, transfers: 10, total_transfers: 40, speed_bytes: 524288, eta_seconds: 120 } },
];

/** Answer archive calls like the server; restore requires the confirmation text. */
function backend(role: 'ADMIN' | 'VIEWER' = 'ADMIN', drive: DriveView = connectedDrive) {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET', body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    const ok = (data: unknown, status = 200) => new Response(JSON.stringify({ success: true, data, meta: {} }), { status });
    if (url.endsWith('/auth/me')) return ok({ principal: { email: 'k@example.com', role, kind: 'user' } });
    if (url.endsWith('/archive/drive/connect')) return ok({ url: 'https://accounts.google.com/o/oauth2/auth?state=s' });
    if (url.endsWith('/archive/drive') && method === 'DELETE') return ok(disconnectedDrive);
    if (url.endsWith('/archive/drive')) return ok(drive);
    if (url.endsWith('/archive/runs/run-9')) return ok(runningRun);
    if (url.includes('/archive/runs/run-9/logs')) return ok({ items: url.includes('after=&') || !url.includes('after=') ? runLines : [], next: 'c' });
    if (url.endsWith('/archive/settings') && method === 'PUT') return ok({ ...settings, ...body, revision: 4 });
    if (url.endsWith('/archive/settings')) return ok(settings);
    if (url.endsWith('/schedule/resume')) return ok({ ...settings, paused: false, revision: 4, next_run_at: '2026-11-27T19:30:00Z' });
    if (url.includes('/archive/runs/run-1/logs')) return ok({ items: [], next: '' });
    if (url.includes('/archive/runs') && method === 'POST') return ok({ ...run, id: 'run-2', status: 'QUEUED', steps: body.steps }, 202);
    if (/\/archive\/runs\/run-\d+$/.test(url)) return ok({ ...run, id: url.split('/').pop() });
    if (/\/archive\/runs\/run-\d+\/logs/.test(url)) return ok({ items: [], next: '' });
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

/** Render the page (or a run page) inside the app providers and a router at the given URL. */
function renderPage(path = '/admin/system/archive') {
  return render(<AppProviders><MemoryRouter initialEntries={[path]}><Routes>
    <Route path="/admin/system/archive" element={<ArchivePage/>}/>
    <Route path="/admin/system/archive/runs/:runId" element={<ArchiveRunPage/>}/>
  </Routes></MemoryRouter></AppProviders>);
}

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
    renderPage('/admin/system/archive?section=runs');
    fireEvent.click(await screen.findByLabelText('Measure storage'));
    fireEvent.click(screen.getByRole('button', { name: /Run now/ }));
    await waitFor(() => expect(calls.some(call => call.method === 'POST' && call.url.endsWith('/archive/runs'))).toBe(true));
    expect(calls.find(call => call.method === 'POST' && call.url.endsWith('/archive/runs'))!.body).toEqual({ steps: ['BACKUP_MONGO', 'BACKUP_MEDIA'] });
    // The new run opens on its own page.
    await waitFor(() => expect(calls.some(call => call.url.endsWith('/archive/runs/run-2'))).toBe(true));
  });

  it('restores only after review and typing RESTORE', async () => {
    const calls = backend();
    renderPage('/admin/system/archive?section=restore');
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
    renderPage('/admin/system/archive?section=restore');
    await screen.findByText(/Read-only: only an ADMIN/);
    await screen.findByText(backup.name);
    expect(screen.queryByRole('button', { name: /Resume schedule/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Run now/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Restore/ })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Edit settings' })).toBeNull();
  });

  it('opens a run by clicking anywhere on its row and shows its short ID', async () => {
    const calls = backend();
    renderPage('/admin/system/archive?section=runs');
    const id = await screen.findByRole('link', { name: 'run-1' });
    expect(id.getAttribute('title')).toBe('run-1');
    fireEvent.click(screen.getByText('Manual'));
    await waitFor(() => expect(calls.some(call => call.url.endsWith('/archive/runs/run-1'))).toBe(true));
  });

  it('switches tabs through the section parameter', async () => {
    backend();
    renderPage();
    await screen.findByText('owner@example.com');
    expect(screen.queryByText(backup.name)).toBeNull();
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'Restore' }));
    await screen.findByText(backup.name);
  });

  it('shows the connected Drive account, quota and disconnects after confirming', async () => {
    const calls = backend();
    renderPage();
    await screen.findByText('owner@example.com');
    expect(screen.getByText(/4\.0 GiB of 16\.0 GiB used/)).toBeTruthy();
    expect(screen.getByRole('meter', { name: 'Drive storage used' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Disconnect$/ }));
    expect(calls.some(call => call.method === 'DELETE')).toBe(false);
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /Disconnect/ }));
    await waitFor(() => expect(calls.some(call => call.method === 'DELETE' && call.url.endsWith('/archive/drive'))).toBe(true));
    await screen.findByRole('button', { name: /Connect Google Drive/ });
  });

  it('sends the browser to the Google consent page on connect', async () => {
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, assign });
    const calls = backend('ADMIN', disconnectedDrive);
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /Connect Google Drive/ }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://accounts.google.com/o/oauth2/auth?state=s'));
    expect(calls.some(call => call.method === 'POST' && call.url.endsWith('/archive/drive/connect'))).toBe(true);
  });

  it('explains how to connect when the server has no OAuth client and hides it from viewers', async () => {
    backend('ADMIN', { ...disconnectedDrive, connect_enabled: false, redirect_uri: '' });
    const view = renderPage();
    await screen.findByText(/needs an OAuth client on the server/);
    expect(screen.queryByRole('button', { name: /Connect Google Drive/ })).toBeNull();
    view.unmount();
    queryClient.clear();
    backend('VIEWER', disconnectedDrive);
    renderPage();
    await screen.findByText(/No Google account is connected/);
    expect(screen.queryByRole('button', { name: /Connect Google Drive/ })).toBeNull();
  });

  it('reports the OAuth callback outcome', async () => {
    backend();
    renderPage('/admin/system/archive?drive_error=busy');
    await screen.findByText(/An archive or restore run was active/);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    await waitFor(() => expect(screen.queryByText(/An archive or restore run was active/)).toBeNull());
  });

  it('shows live progress on the run page and filters the log by step', async () => {
    backend();
    renderPage('/admin/system/archive/runs/run-9');
    await screen.findByText(/1\.0 MiB \/ 4\.0 MiB \(25%\) · 10 \/ 40 files · 512\.0 KiB\/s · about 2 min left/);
    await screen.findByText('dump written');
    fireEvent.click(screen.getByRole('button', { name: 'Back up images' }));
    await waitFor(() => expect(screen.queryByText('dump written')).toBeNull());
    expect(screen.getByRole('heading', { name: /Log · Back up images/ })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'All steps' }));
    await screen.findByText('dump written');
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

  it('formats progress lines of rclone and the mongo tools', () => {
    expect(progressText({ percent: '35.3', amount: '1.2GB/3.4GB', namespace: 'trend_detection.items' })).toBe('35.3% · 1.2GB/3.4GB · trend_detection.items');
    expect(progressText({ bytes: 0, total_bytes: 0 })).toBe('0 B / 0 B');
    expect(progressText({ unrelated: 1 })).toBe('');
    expect(latestProgress(runLines)).toEqual({ BACKUP_MEDIA: progressText(runLines[1].fields) });
  });
});
