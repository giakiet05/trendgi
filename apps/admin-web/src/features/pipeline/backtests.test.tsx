import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { sources, type BacktestSeries, type ProcessingConfig } from '../../data/contracts';
import { date } from '../../lib/format';
import { BacktestsPage, modelsText } from './backtests';

const config: ProcessingConfig = { revision: 8, updated_at: '2026-11-30T00:00:00Z', note: '', parameters: {},
  values: { analysis_mode: 'full', data_sources: ['news'], discovery_scope: 'seed_only', embedding_profile: 'e5-large', min_cluster_size: 100 },
  fields: [
    { key: 'analysis_mode', group: 'analysis', label: 'Analysis mode', kind: 'enum', description: '', options: ['full', 'none'] },
    { key: 'data_sources', group: 'data', label: 'Data sources', kind: 'multiselect', description: '', options: sources },
    { key: 'discovery_scope', group: 'data', label: 'Discovery scope', kind: 'enum', description: '', options: ['all', 'seed_only'] },
    { key: 'embedding_profile', group: 'embedding', label: 'Embedding profile', kind: 'enum', description: '', options: ['e5-large', 'bge-m3'] },
    { key: 'min_cluster_size', group: 'clustering', label: 'Minimum cluster size', kind: 'integer', description: '', min: 2, max: 5000 },
  ] };

/** One request recorded by the fake backend. */
interface Call { url: string; method: string; body?: Record<string, unknown> }

/**
 * Answer backtest and configuration requests without real services.
 * @param listed Existing series returned to the page.
 * @param reject Whether creating a series returns a validation error.
 * @returns Recorded requests.
 */
function backend(listed: BacktestSeries[] = [], reject = false): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const call = { url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : undefined };
    calls.push(call);
    if (call.method === 'POST' && reject) return new Response(JSON.stringify({ success: false, error: { code: 'VALIDATION_ERROR', message: 'The series name is already used.' } }), { status: 409 });
    const data = url.endsWith('/system/info') ? { mode: 'dev' } : url.endsWith('/config') ? config : call.method === 'POST' ? {} : listed;
    return new Response(JSON.stringify({ success: true, data, meta: {} }), { status: 200 });
  }));
  return calls;
}

/** Mount the Backtests page with its live-data providers and router. */
function mount(): void { render(<AppProviders><MemoryRouter><BacktestsPage/></MemoryRouter></AppProviders>); }

/** Open a series form with a valid past range and wait until configuration has loaded. */
async function openForm(): Promise<void> {
  fireEvent.click(await screen.findByRole('button', { name: 'New series' }));
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'sample-series' } });
  fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-11-01T00:00' } });
  fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-11-02T00:00' } });
  await waitFor(() => expect(screen.getByRole('button', { name: 'Start series' })).toBeEnabled());
}

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'hybrid'); vi.unstubAllGlobals(); });

describe('backtest series form', () => {
  it.each(['none', 'full'])('submits %s with explicit data defaults, separate from live settings', async analysisMode => {
    const calls = backend();
    mount();
    await openForm();
    expect(screen.getByLabelText('LLM analysis')).toHaveValue('none');
    expect(screen.getByText(/Code rules decide which clusters continue a topic/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('LLM analysis'), { target: { value: analysisMode } });
    fireEvent.click(screen.getByRole('button', { name: 'Start series' }));
    await waitFor(() => expect(calls.some(call => call.method === 'POST')).toBe(true));
    expect(calls.find(call => call.method === 'POST')!.body).toMatchObject({ name: 'sample-series', step_hours: 6,
      parameters: { analysis_mode: analysisMode, data_sources: sources, discovery_scope: 'all' } });
    expect(calls.some(call => call.method === 'PUT')).toBe(false);
  });

  it('sends source, discovery, embedding and numeric overrides with their types', async () => {
    const calls = backend();
    mount();
    await openForm();
    for (const source of ['Threads', 'TikTok', 'YouTube', 'Facebook']) fireEvent.click(screen.getByRole('checkbox', { name: source }));
    fireEvent.change(screen.getByLabelText('Discovery paths'), { target: { value: 'seed_only' } });
    const add = screen.getByLabelText('Add a parameter');
    expect(within(add).queryByRole('option', { name: 'Analysis mode' })).toBeNull();
    expect(within(add).queryByRole('option', { name: 'Data sources' })).toBeNull();
    fireEvent.change(add, { target: { value: 'embedding_profile' } });
    fireEvent.change(screen.getByLabelText('Embedding profile'), { target: { value: 'bge-m3' } });
    fireEvent.change(add, { target: { value: 'min_cluster_size' } });
    fireEvent.change(screen.getByLabelText(/Minimum cluster size/), { target: { value: '50' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start series' }));
    await waitFor(() => expect(calls.some(call => call.method === 'POST')).toBe(true));
    expect(calls.find(call => call.method === 'POST')!.body!.parameters).toEqual({ analysis_mode: 'none', data_sources: ['news'], discovery_scope: 'seed_only', embedding_profile: 'bge-m3', min_cluster_size: 50 });
  });

  it('rejects an empty source selection and invalid overrides before creating a series', async () => {
    const calls = backend();
    mount();
    await openForm();
    for (const checkbox of screen.getAllByRole('checkbox')) fireEvent.click(checkbox);
    fireEvent.click(screen.getByRole('button', { name: 'Start series' }));
    expect(screen.getByText('Select at least one data source.')).toBeTruthy();
    expect(calls.some(call => call.method === 'POST')).toBe(false);
    fireEvent.click(screen.getByRole('checkbox', { name: 'News' }));
    fireEvent.change(screen.getByLabelText('Add a parameter'), { target: { value: 'min_cluster_size' } });
    fireEvent.change(screen.getByLabelText(/Minimum cluster size/), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start series' }));
    expect(screen.getByText('Check the override for Minimum cluster size.')).toBeTruthy();
    expect(calls.some(call => call.method === 'POST')).toBe(false);
  });

  it('keeps the form and settings after a backend error', async () => {
    backend([], true);
    mount();
    await openForm();
    fireEvent.change(screen.getByLabelText('LLM analysis'), { target: { value: 'full' } });
    expect(screen.getByText(/The LLM judges every cluster/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Start series' }));
    expect(await screen.findByText('The series name is already used.')).toBeTruthy();
    expect(screen.getByLabelText('LLM analysis')).toHaveValue('full');
  });
});

describe('backtest series settings', () => {
  it('shows the frozen mode, data scope and configuration revision', async () => {
    const listed: BacktestSeries = { id: 'series', name: 'frozen-settings', from: '2026-11-01T00:00:00Z', to: '2026-11-02T00:00:00Z', step_hours: 6,
      status: 'COMPLETED', next_at: null, run_ids: [], active_run_id: '', error: '', created_at: '2026-11-30T00:00:00Z', updated_at: '2026-11-30T00:00:00Z', finished_at: null, total: 5, completed: 5,
      config_revision: 8, parameters: { analysis_mode: 'none', data_sources: ['news'], discovery_scope: 'seed_only', embedding_profile: 'bge-m3' } };
    backend([listed]);
    mount();
    expect((await screen.findByText('every 6h')).parentElement).toHaveTextContent('every 6h No LLM bge-m3');
    expect(screen.getByText('Seed only').parentElement).toHaveTextContent('News Seed only');
    expect(screen.getByText('Config revision 8 fixed for this series')).toBeTruthy();
  });
});

describe('backtest series times', () => {
  it('shows how long the runs ran and exact dates, never how long ago', async () => {
    const hour = 3_600_000, recent = new Date(Date.now() - 2 * hour).toISOString();
    const paused: BacktestSeries = { id: 'series', name: 'paused-series', from: recent, to: recent, step_hours: 6, status: 'PAUSED', next_at: recent, run_ids: ['a'], active_run_id: '', error: '',
      created_at: recent, updated_at: recent, finished_at: null, total: 5, completed: 1, worked_ms: 25 * 60_000, working_since: null };
    backend([paused, { ...paused, id: 'busy', name: 'busy-series', status: 'RUNNING', worked_ms: hour, working_since: new Date(Date.now() - hour).toISOString() }]);
    mount();
    const row = (await screen.findByText('paused-series')).closest('tr')!;
    expect(within(row).getByText('25 min 0 s')).toBeTruthy();
    expect(within(row).getByText(date(recent))).toBeTruthy();
    expect(within(row).getByText(`${date(recent)} → ${date(recent)}`)).toBeTruthy();
    expect(within(screen.getByText('busy-series').closest('tr')!).getByText('2 h 0 min')).toBeTruthy();
    expect(screen.queryByText(/ago$/)).toBeNull();
  });
});

describe('models of a series', () => {
  it('names each model once and nothing while the LLM is off', () => {
    const models = { decision_provider: 'openai_compat', decision_model: 'qwen', response_provider: 'openai_compat', response_model: 'qwen' };
    expect(modelsText(models)).toBe('qwen');
    expect(modelsText({ ...models, decision_model: 'small' })).toBe('small + qwen');
    expect(modelsText(null)).toBe('');
  });
});
