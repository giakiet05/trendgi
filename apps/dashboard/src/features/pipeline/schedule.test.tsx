import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppProviders, queryClient } from '../../app/context';
import { describeSchedule } from '../../data/schedule-api';
import type { IngestSchedule } from '../../data/contracts';
import { IngestScheduleBar } from './schedule';

const stored: IngestSchedule = { revision: 4, enabled: true, anchor_time: '01:00', interval_minutes: 360, timezone: 'Asia/Ho_Chi_Minh', updated_at: '2026-11-24T00:00:00Z', next_run_at: '2026-11-24T12:00:00Z' };
type Call = { url: string; method: string; body: Record<string, unknown> | undefined };

/** Answer schedule calls like the server: PUT bumps the revision and echoes the new values. */
function backend() {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method: init?.method ?? 'GET', body });
    const data = url.endsWith('/schedule') && init?.method === 'PUT'
      ? { ...stored, ...body, revision: stored.revision + 1, next_run_at: body.enabled ? stored.next_run_at : null }
      : url.endsWith('/schedule') ? stored : url.startsWith('/api/v1/admin/system/info') ? { mode: 'production' } : {};
    return new Response(JSON.stringify({ success: true, data, meta: {} }), { status: 200 });
  }));
  return calls;
}

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'hybrid'); vi.unstubAllGlobals(); });

describe('schedule description', () => {
  it('names hourly, minute and daily intervals', () => {
    expect(describeSchedule({ anchor_time: '01:00', interval_minutes: 360 })).toBe('Every 6 h from 01:00');
    expect(describeSchedule({ anchor_time: '00:15', interval_minutes: 90 })).toBe('Every 90 min from 00:15');
    expect(describeSchedule({ anchor_time: '03:00', interval_minutes: 1440 })).toBe('Daily at 03:00');
  });
});

describe('automatic ingest bar', () => {
  it('turns the schedule off with the loaded revision and keeps the slots', async () => {
    const calls = backend();
    render(<AppProviders><IngestScheduleBar/></AppProviders>);
    const toggle = await screen.findByRole('switch', { name: 'Automatic ingest on' });
    expect(screen.getByText(/Every 6 h from 01:00/)).toBeTruthy();
    fireEvent.click(toggle);
    await waitFor(() => expect(calls.some(call => call.method === 'PUT')).toBe(true));
    expect(calls.find(call => call.method === 'PUT')!.body).toEqual({ expected_revision: 4, enabled: false, anchor_time: '01:00', interval_minutes: 360, timezone: 'Asia/Ho_Chi_Minh' });
    await screen.findByText(/Off: no INGEST run starts on its own/);
  });

  it('saves a new first run and interval from the form', async () => {
    const calls = backend();
    render(<AppProviders><IngestScheduleBar/></AppProviders>);
    fireEvent.click(await screen.findByRole('button', { name: /Edit schedule/ }));
    fireEvent.change(screen.getByLabelText('First run each day'), { target: { value: '02:30' } });
    fireEvent.change(screen.getByLabelText('Repeat every'), { target: { value: '180' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    await waitFor(() => expect(calls.some(call => call.method === 'PUT')).toBe(true));
    expect(calls.find(call => call.method === 'PUT')!.body).toMatchObject({ expected_revision: 4, enabled: true, anchor_time: '02:30', interval_minutes: 180 });
    await screen.findByText(/Every 3 h from 02:30/);
  });

  it('says that demo mode schedules nothing', () => {
    localStorage.setItem('thesis.dashboard.mode', 'demo');
    render(<AppProviders><IngestScheduleBar/></AppProviders>);
    expect(screen.getByText(/switch to live data to see the schedule/)).toBeTruthy();
  });
});
