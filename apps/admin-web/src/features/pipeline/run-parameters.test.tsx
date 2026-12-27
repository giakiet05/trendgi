import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppProviders, queryClient } from '../../app/context';
import type { PipelineRun } from '../../data/contracts';
import { RunSettings } from '../scrapers/runs';
import { parameterValue, RunParameters } from './pages';

const fields = [
  { key: 'min_cluster_size', group: 'clustering', label: 'Minimum cluster size', description: 'HDBSCAN', kind: 'integer', min: 2, max: 5000 },
  { key: 'detection.z_threshold', group: 'detection', label: 'z threshold', description: 'z', kind: 'number', min: 0.5, max: 50 },
];

beforeEach(() => {
  queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode', 'hybrid'); vi.unstubAllGlobals();
  vi.stubGlobal('fetch', vi.fn(async (url: string) => new Response(JSON.stringify({ success: true, meta: {},
    data: url.endsWith('/config') ? { revision: 3, fields, values: {}, parameters: {}, note: '', updated_at: '' } : { mode: 'production' } }), { status: 200 })));
});

describe('run parameters', () => {
  it('reads dotted keys from the nested snapshot', () => {
    expect(parameterValue({ detection: { z_threshold: 6 } }, 'detection.z_threshold')).toBe(6);
    expect(parameterValue({ min_cluster_size: 100 }, 'detection.z_threshold')).toBeUndefined();
  });

  it('groups the snapshot like the configuration and marks the overridden value', async () => {
    const run = { parameters: { min_cluster_size: 150, detection: { z_threshold: 0.25 } }, config_revision: 3,
      overrides: [{ key: 'min_cluster_size', before: 100, after: 150 }] } as unknown as PipelineRun;
    render(<AppProviders><RunParameters run={run}/></AppProviders>);
    expect(await screen.findByText('Minimum cluster size')).toBeTruthy();
    expect(screen.getByText('override · config 100')).toBeTruthy();
    expect(screen.getByText('0.25')).toBeTruthy();
    expect(screen.getByText(/Snapshot of configuration revision 3 · 1 overridden for this run/)).toBeTruthy();
    expect(screen.getByText('z threshold').closest('div')!.className).toBe('');
  });
});

describe('scraper run settings', () => {
  it('lists frozen options with their labels', () => {
    render(<RunSettings options={{ seed_item_limit: 30, download_images: false }}/>);
    expect(screen.getByText('Items per seed')).toBeTruthy();
    expect(screen.getByText('30')).toBeTruthy();
    expect(screen.getByText('No')).toBeTruthy();
  });

  it('says when the scraper used its defaults', () => {
    render(<RunSettings options={null}/>);
    expect(screen.getByText(/the scraper used its own defaults/)).toBeTruthy();
  });
});
