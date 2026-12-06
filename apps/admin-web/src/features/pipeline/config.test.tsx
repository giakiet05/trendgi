import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { changedValues, selectionValue } from '../../data/config-api';
import type { ConfigField, ProcessingConfig } from '../../data/contracts';
import { ConfigInput, fieldVisible, overrideValues, ProcessingConfigPage } from './config';

const fields: ConfigField[] = [
  { key: 'min_cluster_size', group: 'clustering', label: 'Minimum cluster size', description: 'HDBSCAN', kind: 'integer', min: 2, max: 5000 },
  { key: 'detection.z_threshold', group: 'detection', label: 'z threshold', description: 'z', kind: 'number', min: 0.5, max: 50 },
  { key: 'lifecycle.mode', group: 'lifecycle', label: 'Lifecycle', description: 'mode', kind: 'enum', options: ['v2', 'v1'] },
];
const config: ProcessingConfig = { revision: 3, updated_at: '2026-11-23T10:00:00Z', note: '', parameters: {}, fields,
  values: { min_cluster_size: 100, 'detection.z_threshold': 6, 'lifecycle.mode': 'v2' } };

type Call = { url: string; method: string; body: unknown };

/** Answer config calls and record requests. */
function backend(value: ProcessingConfig = config) {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const data = url.endsWith('/config/history') ? [{ id: 'h', revision: 3, changes: [{ key: 'min_cluster_size', before: 80, after: 100 }], note: 'tune', at: '2026-11-23T10:00:00Z' }]
      : url.endsWith('/config') && init?.method === 'PUT' ? { ...value, revision: 4, values: { ...value.values, 'detection.z_threshold': 7.5 } }
        : url.endsWith('/config') ? value : url.startsWith('/api/v1/admin/system/info') ? { mode: 'production' } : {};
    return new Response(JSON.stringify({ success: true, data, meta: {} }), { status: 200 });
  }));
  return calls;
}

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'hybrid'); vi.unstubAllGlobals(); });

describe('configuration values', () => {
  it('sends only changed values, typed, and names invalid numbers', () => {
    const kinds = { min_cluster_size: 'integer', 'detection.z_threshold': 'number', 'lifecycle.mode': 'enum' };
    expect(changedValues(config.values, { min_cluster_size: '100', 'detection.z_threshold': '7.5', 'lifecycle.mode': 'v1' }, kinds))
      .toEqual({ changes: { 'detection.z_threshold': 7.5, 'lifecycle.mode': 'v1' }, invalid: null });
    expect(changedValues(config.values, { min_cluster_size: '' }, kinds).invalid).toBe('min_cluster_size');
    expect(overrideValues([{ key: 'detection.z_threshold', value: '8' }, { key: 'lifecycle.mode', value: 'v1' }], fields))
      .toEqual({ parameters: { 'detection.z_threshold': 8, 'lifecycle.mode': 'v1' }, invalid: null });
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
    const z = await screen.findByLabelText(/z threshold/);
    expect(screen.getByText('Revision 3')).toBeTruthy();
    await screen.findByText('tune');
    expect(screen.queryByRole('region', { name: 'Unsaved changes' })).toBeNull();
    fireEvent.change(z, { target: { value: '7.5' } });
    expect(screen.getByRole('region', { name: 'Unsaved changes' }).textContent).toContain('1 change: z threshold');
    expect(screen.queryByLabelText('Why (kept in the history)')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Add note/ }));
    fireEvent.change(screen.getByLabelText('Why (kept in the history)'), { target: { value: 'stricter' } });
    fireEvent.click(screen.getByRole('button', { name: /Save as revision 4/ }));
    await waitFor(() => expect(calls.some(c => c.method === 'PUT')).toBe(true));
    expect(calls.find(c => c.method === 'PUT')!.body).toEqual({ expected_revision: 3, changes: { 'detection.z_threshold': 7.5 }, note: 'stricter' });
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
    fireEvent.change(await screen.findByLabelText(/z threshold/), { target: { value: '7.5' } });
    expect(screen.getByRole('region', { name: 'Unsaved changes' })).toHaveTextContent('1 change: z threshold');
    fireEvent.click(screen.getByRole('button', { name: 'Save as revision 4' }));
    await waitFor(() => expect(calls.some(call => call.method === 'PUT')).toBe(true));
    expect(calls.find(call => call.method === 'PUT')!.body).toEqual({ expected_revision: 3, changes: { 'detection.z_threshold': 7.5 }, note: '' });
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
    fireEvent.change(screen.getByLabelText(/z threshold/), { target: { value: '7.5' } });
    fireEvent.click(screen.getByRole('button', { name: /Save as revision 4/ }));
    await waitFor(() => expect(calls.some(c => c.method === 'PUT')).toBe(true));
    expect(calls.find(c => c.method === 'PUT')!.body).toEqual({ expected_revision: 3, changes: { 'detection.z_threshold': 7.5 }, note: '' });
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
    fireEvent.change(await screen.findByLabelText(/z threshold/), { target: { value: '7.5' } });
    await act(async () => { await router.navigate('/admin/processing'); });
    expect(await screen.findByText('Leave without saving?')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Stay on this page' }));
    await waitFor(() => expect(screen.queryByText('Leave without saving?')).toBeNull());
    expect(router.state.location.pathname).toBe('/admin/processing/config');
    await act(async () => { await router.navigate('/admin/processing'); });
    fireEvent.click(await screen.findByRole('button', { name: 'Leave and discard' }));
    await screen.findByText('runs page');
  });

  it('shows the fields of the method chosen on the form and keeps hidden values when saving', async () => {
    const methodFields: ConfigField[] = [
      { key: 'clustering_method', group: 'clustering', label: 'Clustering method', description: '', kind: 'enum', options: ['hdbscan', 'valley_carve'] },
      { ...fields[0], visible_when: { clustering_method: 'hdbscan' } },
      { key: 'seed', group: 'clustering', label: 'Random seed', description: '', kind: 'integer', min: 0, max: 100 },
      { key: 'valley_carve.min_topic_size', group: 'clustering', subgroup: 'valley_gates', label: 'Minimum topic size', description: '', kind: 'integer', min: 2, max: 5000, visible_when: { clustering_method: 'valley_carve' } },
      { key: 'valley_carve.k', group: 'clustering', subgroup: 'valley_graph', label: 'Neighbours per post', description: '', kind: 'integer', min: 2, max: 200, visible_when: { clustering_method: 'valley_carve' } },
      fields[1],
    ];
    const calls = backend({ ...config, fields: methodFields, values: { ...config.values, clustering_method: 'valley_carve', seed: 42, 'valley_carve.min_topic_size': 18, 'valley_carve.k': 20 } });
    mount();
    const gate = await screen.findByLabelText(/Minimum topic size/);
    expect(screen.queryByLabelText(/Minimum cluster size/)).toBeNull();
    expect(screen.getByLabelText(/Random seed/)).toBeTruthy();
    expect(screen.getByText('valley_carve · Cluster gates').closest('details')).toHaveAttribute('open');
    expect(screen.getByText('valley_carve · Graph').closest('details')).not.toHaveAttribute('open');
    fireEvent.change(gate, { target: { value: '50' } });
    fireEvent.change(screen.getByLabelText(/Clustering method/), { target: { value: 'hdbscan' } });
    expect(screen.queryByLabelText(/Minimum topic size/)).toBeNull();
    expect(screen.queryByText('valley_carve · Cluster gates')).toBeNull();
    const size = screen.getByLabelText(/Minimum cluster size/);
    expect(size).toHaveValue(100);
    fireEvent.change(screen.getByLabelText(/Clustering method/), { target: { value: 'valley_carve' } });
    expect(screen.getByLabelText(/Minimum topic size/)).toHaveValue(50);
    fireEvent.click(screen.getByRole('button', { name: 'Save as revision 4' }));
    await waitFor(() => expect(calls.some(call => call.method === 'PUT')).toBe(true));
    expect(calls.find(call => call.method === 'PUT')!.body).toEqual({ expected_revision: 3, changes: { 'valley_carve.min_topic_size': 50 }, note: '' });
  });

  it('decides visibility from the current form values', () => {
    const field: ConfigField = { key: 'valley_carve.k', group: 'clustering', label: 'k', description: '', kind: 'integer', visible_when: { clustering_method: 'valley_carve' } };
    expect(fieldVisible(field, { clustering_method: 'valley_carve' })).toBe(true);
    expect(fieldVisible(field, { clustering_method: 'hdbscan' })).toBe(false);
    expect(fieldVisible(field, {})).toBe(false);
    expect(fieldVisible(fields[0], {})).toBe(true);
  });

  it('explains that demo mode has no server configuration', async () => {
    localStorage.setItem('thesis.dashboard.mode', 'demo');
    mount();
    await screen.findByText(/switch to live data/);
  });
});
