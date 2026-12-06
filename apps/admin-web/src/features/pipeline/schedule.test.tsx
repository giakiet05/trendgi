import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppProviders, queryClient } from '../../app/context';
import { describeSchedule } from '../../data/schedule-api';
import type { IngestSchedule } from '../../data/contracts';
import { IngestScheduleCard } from './schedule';
import { daySlots, intervalLabel } from '../../components/schedule-card';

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

describe('run times of a day', () => {
  it('lists the anchor and every interval until midnight', () => {
    expect(daySlots('00:00', 360)).toEqual(['00:00', '06:00', '12:00', '18:00']);
    expect(daySlots('22:30', 60)).toEqual(['22:30', '23:30']);
    expect(daySlots('03:00', 1440)).toEqual(['03:00']);
    expect(daySlots('3:00', 60)).toEqual([]);
    expect(daySlots('03:00', 0)).toEqual([]);
    expect(intervalLabel(1440)).toBe('Once a day');
    expect(intervalLabel(60)).toBe('1 hour');
    expect(intervalLabel(90)).toBe('90 minutes');
  });
});

describe('automatic ingest card', () => {
  it('turns the schedule off with the loaded revision and keeps the slots', async () => {
    const calls = backend();
    render(<AppProviders><IngestScheduleCard/></AppProviders>);
    const toggle = await screen.findByRole('switch', { name: 'Automatic ingest on' });
    expect(screen.getByText('01:00, 07:00, 13:00, 19:00')).toBeTruthy();
    fireEvent.click(toggle);
    await waitFor(() => expect(calls.some(call => call.method === 'PUT')).toBe(true));
    expect(calls.find(call => call.method === 'PUT')!.body).toEqual({ expected_revision: 4, enabled: false, anchor_time: '01:00', interval_minutes: 360, timezone: 'Asia/Ho_Chi_Minh' });
    await screen.findByText(/Off: no INGEST run starts on its own/);
    expect(screen.getByText('01:00, 07:00, 13:00, 19:00')).toBeTruthy();
  });

  it('shows the run times and next run, and saves edited times only with Save', async () => {
    const calls = backend();
    render(<AppProviders><IngestScheduleCard/></AppProviders>);
    const first = await screen.findByLabelText('First run each day');
    expect(screen.getByText('01:00, 07:00, 13:00, 19:00')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Save schedule/ })).toBeNull();
    fireEvent.change(first, { target: { value: '02:30' } });
    fireEvent.change(screen.getByLabelText('Repeat every'), { target: { value: '180' } });
    expect(calls.some(call => call.method === 'PUT')).toBe(false);
    expect(screen.getByText('02:30, 05:30, 08:30, 11:30, 14:30, 17:30, 20:30, 23:30')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Save schedule/ }));
    await waitFor(() => expect(calls.some(call => call.method === 'PUT')).toBe(true));
    expect(calls.find(call => call.method === 'PUT')!.body).toMatchObject({ expected_revision: 4, enabled: true, anchor_time: '02:30', interval_minutes: 180 });
    await waitFor(() => expect(screen.queryByRole('button', { name: /Save schedule/ })).toBeNull());
  });

  it('cancels edited times without saving', async () => {
    const calls = backend();
    render(<AppProviders><IngestScheduleCard/></AppProviders>);
    fireEvent.change(await screen.findByLabelText('First run each day'), { target: { value: '03:00' } });
    fireEvent.click(screen.getByRole('button', { name: /Cancel/ }));
    expect((screen.getByLabelText('First run each day') as HTMLInputElement).value).toBe('01:00');
    expect(calls.some(call => call.method === 'PUT')).toBe(false);
  });

  it('says that demo mode schedules nothing', () => {
    localStorage.setItem('thesis.dashboard.mode', 'demo');
    render(<AppProviders><IngestScheduleCard/></AppProviders>);
    expect(screen.getByText(/switch to live data to see the schedule/)).toBeTruthy();
  });
});
