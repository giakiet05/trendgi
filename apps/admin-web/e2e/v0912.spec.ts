import { test, expect } from '@playwright/test';

/** Keep acceptance local and read-only; mutations are covered against disposable MongoDB/Redis in Go tests. */
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem('thesis.dashboard.mode', 'hybrid'); localStorage.setItem('thesis.dashboard.locale', 'en'); });
});

test('live topic list paginates at the server, persists size and loads detail only on navigation', async ({ page }, testInfo) => {
  const initial = await page.request.get('/api/v1/admin/analytics/topics?page[size]=10&activity=ALL');
  expect(initial.status()).toBe(200);
  const { meta } = await initial.json();
  const tab = ['EVENT', 'GENERAL', 'NOISE', 'UNANALYZED', 'HIDDEN'].find(key => meta.counts[key] > 0);
  expect(tab).toBeTruthy();
  const urls: string[] = []; page.on('request', request => { if (request.url().includes('/api/v1/admin/analytics/')) urls.push(request.url()); });
  await page.goto(`/admin/topics?activity=ALL&tab=${tab}`);
  const size = page.getByRole('combobox', { name: 'Records per page' });
  await expect(size).toHaveValue('25');
  await expect(page.locator('tbody tr').first()).toBeVisible();
  expect(urls.some(url => url.includes('/snapshot') || /\/topics\/[^/?]+/.test(url))).toBe(false);
  const changed = page.waitForResponse(response => { const url = new URL(response.url()); return url.pathname.endsWith('/analytics/topics') && url.searchParams.get('page[size]') === '10'; });
  await size.selectOption('10'); const body = await (await changed).json();
  expect(body.data.length).toBeLessThanOrEqual(10); expect(body.meta.page.size).toBe(10);
  expect(body.meta.page.total_items).toBe(meta.counts[tab!]);
  if (body.meta.page.total_pages > 1) {
    const next = page.waitForResponse(response => new URL(response.url()).searchParams.get('page[number]') === '2');
    await page.getByRole('button', { name: 'Next page' }).click();
    expect((await (await next).json()).meta.page.number).toBe(2);
  }
  const reset = page.waitForResponse(response => { const url = new URL(response.url()); return url.pathname.endsWith('/analytics/topics') && url.searchParams.get('page[size]') === '50'; });
  await size.selectOption('50'); expect((await (await reset).json()).meta.page.number).toBe(1);
  await page.reload(); await expect(size).toHaveValue('50');
  await expect(page.locator('tbody tr').first()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('topics-pagination.png'), fullPage: true });
  const href = await page.locator('tbody a.record-title').first().getAttribute('href'); expect(href).toBeTruthy();
  await page.locator('tbody a.record-title').first().click();
  await expect(page).toHaveURL(new RegExp(`${href}$`));
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await page.goto(href!); await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await expect(page.getByText('Request failed')).toHaveCount(0);
  expect(urls.some(url => url.includes('/snapshot'))).toBe(false);
  expect(urls.some(url => /\/analytics\/topics\/[^/?]+/.test(url))).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('topic-direct-detail.png'), fullPage: true });
});

test('Insights reads global aggregates and trend filters use their own list endpoint', async ({ page }, testInfo) => {
  const urls: string[] = []; page.on('request', request => urls.push(request.url()));
  await page.goto('/admin/insights');
  await expect(page.getByRole('heading', { name: 'Insights', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Largest topics', exact: true })).toBeVisible();
  expect(urls.some(url => url.includes('/analytics/insights'))).toBe(true);
  expect(urls.some(url => url.includes('/analytics/snapshot'))).toBe(false);
  await page.goto('/admin/trends?status=ALL');
  await expect(page.getByRole('combobox', { name: 'Records per page' })).toHaveValue('25');
  await expect(page.getByText('Request failed')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('trends-pagination.png'), fullPage: true });
  const response = await page.request.get('/api/v1/admin/analytics/trends?page[size]=100&status=ALL');
  expect(response.status()).toBe(200); const body = await response.json();
  expect(body.meta.page.size).toBe(100);
  for (const row of body.data) for (const field of ['observations', 'analysis', 'evidence_ids', 'story_events', 'top_comments']) expect(row[field]).toBeUndefined();
});

test('backtest trends keep namespace isolation and direct detail links without a snapshot', async ({ page }, testInfo) => {
  const seriesResponse = await page.request.get('/api/v1/admin/pipeline/backtests'); expect(seriesResponse.status()).toBe(200);
  const series = (await seriesResponse.json()).data as { name: string }[];
  let selected: { namespace: string; id: string; name: string } | undefined;
  for (const candidate of series.slice(0, 5)) {
    const response = await page.request.get(`/api/v1/admin/analytics/trends?status=ALL&page[size]=10&namespace=${encodeURIComponent(candidate.name)}`);
    expect(response.status()).toBe(200); const body = await response.json();
    if (body.data.length) { selected = { namespace: candidate.name, id: body.data[0].id, name: body.data[0].name }; break; }
  }
  expect(selected, 'Local acceptance requires at least one existing backtest trend').toBeTruthy();
  const urls: string[] = []; page.on('request', request => { if (request.url().includes('/analytics/')) urls.push(request.url()); });
  await page.goto('/admin/trends?status=ALL');
  await page.getByRole('combobox', { name: 'Data', exact: true }).selectOption(selected!.namespace);
  const link = page.locator(`tbody a.record-title[href="/admin/trends/${selected!.id}"]`);
  await expect(link).toHaveText(selected!.name);
  await link.click(); await expect(page.getByRole('heading', { level: 1 })).toHaveText(selected!.name);
  await expect(page.getByText('Request failed')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('backtest-trend-detail.png'), fullPage: true });
  await page.reload(); await expect(page.getByRole('heading', { level: 1 })).toHaveText(selected!.name);
  expect(urls.some(url => url.includes('/analytics/snapshot'))).toBe(false);
  expect(urls.some(url => new URL(url).pathname.endsWith(`/trends/${selected!.id}`) && new URL(url).searchParams.get('namespace') === selected!.namespace)).toBe(true);
});
