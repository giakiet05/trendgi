import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { changedValues, selectionValue } from '../../data/config-api';
import type { ConfigField, ProcessingConfig } from '../../data/contracts';
import { configGroups, ConfigInput, fieldVisible, overrideValues, ProcessingConfigPage } from './config';

const fields: ConfigField[] = [
  { key: 'min_cluster_size', group: 'clustering', label: 'Minimum cluster size', description: 'HDBSCAN', kind: 'integer', min: 2, max: 5000 },
  { key: 'trend.open_min_sources', group: 'trend_open', label: 'Sources to open', description: 'z', kind: 'number', min: 0.5, max: 50 },
  { key: 'lifecycle.mode', group: 'trend_close', label: 'Lifecycle', description: 'mode', kind: 'enum', options: ['v2', 'v1'] },
];
const config: ProcessingConfig = { revision: 3, updated_at: '2026-11-23T10:00:00Z', note: '', parameters: {}, fields,
  values: { min_cluster_size: 100, 'trend.open_min_sources': 6, 'lifecycle.mode': 'v2' } };

type Call = { url: string; method: string; body: unknown };

/** Answer config calls and record requests. */
function backend(value: ProcessingConfig = config) {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const data = url.endsWith('/config/history') ? [{ id: 'h', revision: 3, changes: [{ key: 'min_cluster_size', before: 80, after: 100 }], note: 'tune', at: '2026-11-23T10:00:00Z' }]
      : url.endsWith('/config') && init?.method === 'PUT' ? { ...value, revision: 4, values: { ...value.values, 'trend.open_min_sources': 7.5 } }
        : url.endsWith('/config') ? value : url.startsWith('/api/v1/admin/system/info') ? { mode: 'production' } : {};
    return new Response(JSON.stringify({ success: true, data, meta: {} }), { status: 200 });
  }));
  return calls;
}

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'hybrid'); vi.unstubAllGlobals(); });

describe('configuration values', () => {
  it('sends only changed values, typed, and names invalid numbers', () => {
    const kinds = { min_cluster_size: 'integer', 'trend.open_min_sources': 'number', 'lifecycle.mode': 'enum' };
    expect(changedValues(config.values, { min_cluster_size: '100', 'trend.open_min_sources': '7.5', 'lifecycle.mode': 'v1' }, kinds))
      .toEqual({ changes: { 'trend.open_min_sources': 7.5, 'lifecycle.mode': 'v1' }, invalid: null });
    expect(changedValues(config.values, { min_cluster_size: '' }, kinds).invalid).toBe('min_cluster_size');
    expect(overrideValues([{ key: 'trend.open_min_sources', value: '8' }, { key: 'lifecycle.mode', value: 'v1' }], fields))
      .toEqual({ parameters: { 'trend.open_min_sources': 8, 'lifecycle.mode': 'v1' }, invalid: null });
    expect(overrideValues([{ key: 'min_cluster_size', value: 'x' }], fields).invalid).toBe('Minimum cluster size');
  });

  it('keeps untouched unavailable numbers and enums unset without manufacturing changes', () => {
    for (const kind of ['integer', 'number', 'enum']) {
      expect(changedValues({ optional: null }, { optional: '' }, { optional: kind })).toEqual({ changes: {}, invalid: null });
      expect(changedValues({}, { optional: '' }, { optional: kind })).toEqual({ changes: {}, invalid: null });
    }
  });

  it('distinguishes an explicit zero from null and still rejects cleared stored numbers', () => {
    const kinds = { guard: 'integer' };
    expect(changedValues({ guard: null }, { guard: '0' }, kinds)).toEqual({ changes: { guard: 0 }, invalid: null });
    expect(changedValues({ guard: null }, { guard: '5' }, kinds)).toEqual({ changes: { guard: 5 }, invalid: null });
    expect(changedValues({ guard: 0 }, { guard: '0' }, kinds)).toEqual({ changes: {}, invalid: null });
    for (const stored of [0, 5]) expect(changedValues({ guard: stored }, { guard: '' }, kinds).invalid).toBe('guard');
    for (const text of ['invalid', ' ']) expect(changedValues({ guard: null }, { guard: text }, kinds).invalid).toBe('guard');
  });

  it('parses nonempty selections and compares them without depending on order', () => {
    const field: ConfigField = { key: 'data_sources', group: 'data', label: 'Data sources', description: '', kind: 'multiselect', options: ['news', 'youtube'] };
    expect(selectionValue('["news","youtube"]')).toEqual(['news', 'youtube']);
    for (const text of ['', '[]', '["news","news"]', '[1]', '{}']) expect(selectionValue(text)).toBeNull();
    expect(changedValues({ data_sources: ['news', 'youtube'] }, { data_sources: '["youtube","news"]' }, { data_sources: 'multiselect' }).changes).toEqual({});
    expect(changedValues({ data_sources: null }, { data_sources: '' }, { data_sources: 'multiselect' }).changes).toEqual({});
    expect(changedValues({ data_sources: null }, { data_sources: '[]' }, { data_sources: 'multiselect' }).invalid).toBe('data_sources');
    expect(overrideValues([{ key: 'data_sources', value: '["news"]' }], [field])).toEqual({ parameters: { data_sources: ['news'] }, invalid: null });
    expect(overrideValues([{ key: 'data_sources', value: '["unknown"]' }], [field]).invalid).toBe('Data sources');
    expect(overrideValues([{ key: 'data_sources', value: '' }], [field]).parameters).toEqual({ data_sources: ['news', 'youtube'] });
  });

  it('renders an unset multiselect as all options and emits an array after a change', () => {
    const onChange = vi.fn();
    render(<ConfigInput field={{ key: 'data_sources', group: 'data', label: 'Data sources', description: 'Select sources.', kind: 'multiselect', options: ['news', 'youtube'] }} value="" onChange={onChange}/>);
    expect(screen.getByRole('checkbox', { name: 'news' })).toBeChecked();
    fireEvent.click(screen.getByRole('checkbox', { name: 'youtube' }));
    expect(onChange).toHaveBeenCalledWith('["news"]');
  });
});

/** Mount the page on a data router (needed by the leave-page blocker) next to another page to leave to. */
function mount() {
  const router = createMemoryRouter([{ path: '/admin/processing/config', element: <ProcessingConfigPage/> }, { path: '/admin/processing', element: <p>runs page</p> }],
    { initialEntries: ['/admin/processing/config'] });
  render(<AppProviders><RouterProvider router={router}/></AppProviders>);
  return router;
}

describe('configuration page', () => {
  it('shows the save bar only with changes, saves with an optional note, and shows history', async () => {
    const calls = backend();
    mount();
    const z = await screen.findByLabelText(/Sources to open/);
    expect(screen.getByText('Revision 3')).toBeTruthy();
    await screen.findByText('tune');
    expect(screen.queryByRole('region', { name: 'Unsaved changes' })).toBeNull();
    fireEvent.change(z, { target: { value: '7.5' } });
    expect(screen.getByRole('region', { name: 'Unsaved changes' }).textContent).toContain('1 change: Sources to open');
    expect(screen.queryByLabelText('Why (kept in the history)')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Add note/ }));
    fireEvent.change(screen.getByLabelText('Why (kept in the history)'), { target: { value: 'stricter' } });
    fireEvent.click(screen.getByRole('button', { name: /Save as revision 4/ }));
    await waitFor(() => expect(calls.some(c => c.method === 'PUT')).toBe(true));
    expect(calls.find(c => c.method === 'PUT')!.body).toEqual({ expected_revision: 3, changes: { 'trend.open_min_sources': 7.5 }, note: 'stricter' });
    await screen.findByText('Revision 4');
    expect(screen.queryByRole('region', { name: 'Unsaved changes' })).toBeNull();
  });

  it('opens a legacy null guard cleanly and discards edits without any write', async () => {
    const guard: ConfigField = { key: 'topic_guard_trend_min_items', group: 'matching', label: 'Merge guard trend posts', description: '', kind: 'integer', min: 0, max: 5000 };
    const calls = backend({ ...config, fields: [...fields, guard], values: { ...config.values, [guard.key]: null } });
    mount();
    const input = await screen.findByLabelText(/Merge guard trend posts/);
    expect(input).toHaveValue(null);
    expect(screen.queryByRole('region', { name: 'Unsaved changes' })).toBeNull();
    fireEvent.change(input, { target: { value: '0' } });
    expect(screen.getByRole('region', { name: 'Unsaved changes' })).toHaveTextContent('1 change: Merge guard trend posts');
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
    expect(input).toHaveValue(null);
    expect(screen.queryByRole('region', { name: 'Unsaved changes' })).toBeNull();
    expect(calls.some(call => call.method !== 'GET')).toBe(false);
  });

  it('omits untouched null fields when saving a real edit to another field', async () => {
    const guard: ConfigField = { key: 'topic_guard_trend_min_items', group: 'matching', label: 'Merge guard trend posts', description: '', kind: 'integer', min: 0, max: 5000 };
    const calls = backend({ ...config, fields: [...fields, guard], values: { ...config.values, [guard.key]: null } });
    mount();
    fireEvent.change(await screen.findByLabelText(/Sources to open/), { target: { value: '7.5' } });
    expect(screen.getByRole('region', { name: 'Unsaved changes' })).toHaveTextContent('1 change: Sources to open');
    fireEvent.click(screen.getByRole('button', { name: 'Save as revision 4' }));
    await waitFor(() => expect(calls.some(call => call.method === 'PUT')).toBe(true));
    expect(calls.find(call => call.method === 'PUT')!.body).toEqual({ expected_revision: 3, changes: { 'trend.open_min_sources': 7.5 }, note: '' });
    await screen.findByText('Revision 4');
    expect(screen.queryByRole('region', { name: 'Unsaved changes' })).toBeNull();
  });

  it('saves without a note and discards edits', async () => {
    const calls = backend();
    mount();
    const size = await screen.findByLabelText(/Minimum cluster size/);
    fireEvent.change(size, { target: { value: '150' } });
    fireEvent.click(screen.getByRole('button', { name: /Discard/ }));
    expect((size as HTMLInputElement).value).toBe('100');
    expect(screen.queryByRole('region', { name: 'Unsaved changes' })).toBeNull();
    fireEvent.change(screen.getByLabelText(/Sources to open/), { target: { value: '7.5' } });
    fireEvent.click(screen.getByRole('button', { name: /Save as revision 4/ }));
    await waitFor(() => expect(calls.some(c => c.method === 'PUT')).toBe(true));
    expect(calls.find(c => c.method === 'PUT')!.body).toEqual({ expected_revision: 3, changes: { 'trend.open_min_sources': 7.5 }, note: '' });
  });

  it('names a field that is not a number instead of saving', async () => {
    const calls = backend();
    mount();
    fireEvent.change(await screen.findByLabelText(/Minimum cluster size/), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: /Save as revision 4/ }));
    expect(screen.getByText('Minimum cluster size must be a number.')).toBeTruthy();
    expect(calls.some(c => c.method === 'PUT')).toBe(false);
  });

  it('asks before leaving with unsaved changes', async () => {
    backend();
    const router = mount();
    fireEvent.change(await screen.findByLabelText(/Sources to open/), { target: { value: '7.5' } });
    await act(async () => { await router.navigate('/admin/processing'); });
    expect(await screen.findByText('Leave without saving?')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Stay on this page' }));
    await waitFor(() => expect(screen.queryByText('Leave without saving?')).toBeNull());
    expect(router.state.location.pathname).toBe('/admin/processing/config');
    await act(async () => { await router.navigate('/admin/processing'); });
    fireEvent.click(await screen.findByRole('button', { name: 'Leave and discard' }));
    await screen.findByText('runs page');
  });

  it('shows burst fields only while the burst pass is on and keeps hidden values when saving', async () => {
    const burst: ConfigField[] = [...fields,
      { key: 'burst_mode', group: 'clustering', label: 'Burst pass', description: '', kind: 'enum', options: ['off', 'on'] },
      { key: 'burst_alpha', group: 'clustering', label: 'Burst pass size factor', description: '', kind: 'number', min: 0, max: 1, visible_when: { burst_mode: 'on' } }];
    const calls = backend({ ...config, fields: burst, values: { ...config.values, burst_mode: 'on', burst_alpha: 0.1 } });
    mount();
    fireEvent.change(await screen.findByLabelText(/Burst pass size factor/), { target: { value: '0.2' } });
    fireEvent.change(screen.getByLabelText('Burst pass'), { target: { value: 'off' } });
    expect(screen.queryByLabelText(/Burst pass size factor/)).toBeNull();
    fireEvent.change(screen.getByLabelText('Burst pass'), { target: { value: 'on' } });
    expect(screen.getByLabelText(/Burst pass size factor/)).toHaveValue(0.2);
    fireEvent.click(screen.getByRole('button', { name: 'Save as revision 4' }));
    await waitFor(() => expect(calls.some(call => call.method === 'PUT')).toBe(true));
    expect(calls.find(call => call.method === 'PUT')!.body).toEqual({ expected_revision: 3, changes: { burst_alpha: 0.2 }, note: '' });
  });

  it('puts every threshold group on the form, in pipeline order, and leaves out empty ones', async () => {
    const all = configGroups.map(group => ({ key: group.id, group: group.id, label: `field ${group.id}`, description: '', kind: 'integer' as const, min: 0, max: 9 }));
    backend({ ...config, fields: all.filter(field => field.group !== 'outage'), values: Object.fromEntries(all.map(field => [field.key, 1])) });
    mount();
    await screen.findByLabelText(/field trend_close/);
    const headings = screen.getAllByRole('heading', { level: 2 }).map(heading => heading.textContent), titles = configGroups.map(group => group.title);
    expect(headings.filter(title => titles.includes(title!))).toEqual(titles.filter(title => title !== 'Source outages'));
  });

  it('decides visibility from the current form values', () => {
    const field: ConfigField = { key: 'burst_alpha', group: 'clustering', label: 'k', description: '', kind: 'integer', visible_when: { burst_mode: 'on' } };
    expect(fieldVisible(field, { burst_mode: 'on' })).toBe(true);
    expect(fieldVisible(field, { burst_mode: 'off' })).toBe(false);
    expect(fieldVisible(field, {})).toBe(false);
    expect(fieldVisible(fields[0], {})).toBe(true);
  });

  it('explains that demo mode has no server configuration', async () => {
    localStorage.setItem('thesis.dashboard.mode', 'demo');
    mount();
    await screen.findByText(/switch to live data/);
  });
});
