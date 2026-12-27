import { test, expect } from '@playwright/test';

const fields = [
  { key: 'min_cluster_size', group: 'clustering', label: 'Minimum cluster size', description: 'HDBSCAN min_cluster_size.', kind: 'integer', min: 2, max: 5000 },
  { key: 'trend.open_min_sources', group: 'trend_open', label: 'Sources to open', description: 'Different platforms.', kind: 'number', min: 0.5, max: 50 },
  { key: 'lifecycle.mode', group: 'trend_close', label: 'Lifecycle', description: 'v2 or v1.', kind: 'enum', options: ['v2', 'v1'] },
];

/** Change a threshold on the configuration page; the server receives only that change, then a stale save is reported. */
test('saves a changed threshold as a new revision and reports a stale revision', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'hybrid'));
  let config = { revision: 1, updated_at: '2026-11-23T10:00:00Z', note: '', parameters: {}, fields, values: { min_cluster_size: 100, 'trend.open_min_sources': 6, 'lifecycle.mode': 'v2' } };
  const history: unknown[] = [];
  const puts: unknown[] = [];
  await page.route('**/api/v1/admin/system/info', route => route.fulfill({ json: { success: true, data: { mode: 'dev' }, meta: {} } }));
  await page.route('**/api/v1/admin/pipeline/config/history', route => route.fulfill({ json: { success: true, data: history, meta: {} } }));
  await page.route('**/api/v1/admin/pipeline/config', async route => {
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON();
      puts.push(body);
      if (body.expected_revision !== config.revision) { await route.fulfill({ status: 409, json: { success: false, error: { code: 'CONFIG_REVISION_CONFLICT', message: 'The processing configuration changed since it was loaded.' } } }); return; }
      config = { ...config, revision: config.revision + 1, note: body.note, values: { ...config.values, ...body.changes } };
      history.unshift({ id: `h${config.revision}`, revision: config.revision, changes: Object.entries(body.changes).map(([key, after]) => ({ key, before: 6, after })), note: body.note, at: '2026-11-23T11:00:00Z' });
    }
    await route.fulfill({ json: { success: true, data: config, meta: {} } });
  });
  await page.goto('/admin/processing/configuration');
  await expect(page.getByRole('link', { name: 'Configuration' })).toBeVisible();
  await page.getByLabel(/Sources to open/).fill('7.5');
  await page.getByRole('button', { name: /Add note/ }).click();
  await page.getByLabel('Why (kept in the history)').fill('stricter after backtest');
  await page.getByRole('button', { name: 'Save as revision 2' }).click();
  await expect(page.getByRole('heading', { name: 'Revision 2' })).toBeVisible();
  await expect(page.getByText('stricter after backtest').last()).toBeVisible();
  expect(puts[0]).toEqual({ expected_revision: 1, changes: { 'trend.open_min_sources': 7.5 }, note: 'stricter after backtest' });
  config = { ...config, revision: 5 };
  await page.getByLabel(/Minimum cluster size/).fill('120');
  await page.getByRole('button', { name: 'Save as revision 3' }).click();
  await expect(page.getByText('CONFIG_REVISION_CONFLICT', { exact: false })).toBeVisible();
  await page.screenshot({ path: 'test-results/processing-config.png', fullPage: true });
});
