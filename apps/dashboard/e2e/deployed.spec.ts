import { test, expect } from '@playwright/test';

// Opt-in, read-only checks against the persistent local deployment. Unlike
// live.spec.ts, this suite never creates targets, changes configs, or crawls.
test('deployed dashboard reads real scraper APIs and keeps analytics demo', async ({ page }, testInfo) => {
  test.skip(process.env.DASHBOARD_DEPLOYED !== '1', 'Requires the persistent local backend and scraper services.');
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'hybrid'));
  const readiness = await page.request.get('/backend/readyz');
  expect(readiness.status()).toBe(200);
  const summaries = await page.request.get('/api/v1/admin/scrapers');
  expect(summaries.status()).toBe(200);
  const body = await summaries.json();
  expect(body.data.map((item: { source: string }) => item.source).sort()).toEqual(['facebook', 'news', 'threads', 'tiktok', 'youtube']);
  await page.goto('/admin/scrapers');
  await expect(page.getByLabel('Scraper data source')).toHaveValue('hybrid');
  await expect(page.locator('.scraper-card')).toHaveCount(4);
  await expect(page.locator('.scraper-card a.record-title')).toHaveCount(4);
  await expect(page.getByRole('link', { name: 'Manage', exact: true })).toHaveCount(0);
  await page.locator('.scraper-card').first().hover();
  await page.screenshot({path:testInfo.outputPath('clickable-scraper-card.png'),fullPage:true});
  await page.locator('.scraper-card').first().locator('.tile-figure').click();
  await expect(page).toHaveURL(/\/admin\/scrapers\/threads$/);
  for (const source of ['threads', 'tiktok', 'youtube', 'news']) {
    const config = await page.request.get(`/api/v1/admin/scrapers/${source}/config`);
    expect(config.status()).toBe(200);
    const runtime = await page.request.get(`/api/v1/admin/scrapers/${source}/runtime-config`);
    expect(runtime.status()).toBe(200);
    expect((await runtime.json()).data.source).toBe(source);
    const seeds = await page.request.get(`/api/v1/admin/scrapers/${source}/seed-channels`);
    expect(seeds.status()).toBe(200);
    expect((await seeds.json()).meta.page).toBeDefined();
    await page.goto(`/admin/scrapers/${source}`);
    await expect(page.getByRole('button', { name: 'Save configuration' })).toBeDisabled();
    await expect(page.getByText(/Revision \d+ · Updated \d{2}\/\d{2}\/\d{4},/)).toBeVisible();
    const runNow=page.getByRole('button',{name:'Run now'});
    if(await runNow.isEnabled()){
      await runNow.click();
      if(source==='news'){
        await expect(page.getByText(/Keyword collection is unavailable/)).toBeVisible();
        await expect(page.getByLabel('Collect targets')).toHaveCount(0);
      }else{
        await expect(page.getByLabel('Collect targets').locator('option')).toHaveCount(3);
        await page.getByLabel('Collect targets').selectOption('KEYWORDS');
        if(source==='threads') await page.screenshot({path:testInfo.outputPath('live-run-scope.png'),fullPage:true});
      }
      await page.keyboard.press('Escape');
    }
    if (source === 'news') await page.screenshot({ path: testInfo.outputPath('live-news-config.png'), fullPage: true });
    await page.getByRole('tab', { name: 'Seed channels' }).click();
    await expect(page.getByRole('button', { name: 'Add seed', exact: true })).toBeVisible();
    if (source !== 'news') {
      const keywords = await page.request.get(`/api/v1/admin/scrapers/${source}/keywords`);
      expect(keywords.status()).toBe(200);
      expect((await keywords.json()).meta.page).toBeDefined();
      await page.getByRole('tab', { name: 'Keywords' }).click();
      await expect(page.getByRole('button', { name: 'Add keyword', exact: true })).toBeVisible();
    }
  }
  await page.goto('/admin/runs');
  const history=await page.request.get('/api/v1/admin/scrapers/runs');
  expect(history.status()).toBe(200);
  await expect(page.getByRole('heading', { level: 1, name: 'Scraper runs' })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: 'Actions', exact: true })).toHaveCount(0);
  const runRow=page.locator('tbody .record-row').first();
  if((await history.json()).data.length){
    await expect(runRow).toBeVisible();
    const href=await runRow.locator('.record-title').getAttribute('href');
    await runRow.locator('td').nth(2).click();
    await expect(page).toHaveURL(new RegExp(`${href}$`));
    await expect(page.getByRole('heading',{name:'Identifiers and configuration'})).toBeVisible();
  }
  const preprocessing=await page.request.get('/api/v1/admin/pipeline/runs');
  expect(preprocessing.status()).toBe(200);
  await page.goto('/admin/pipeline');
  await expect(page.getByRole('heading',{level:1,name:'Processing runs'})).toBeVisible();
  if((await preprocessing.json()).data.length){
    const processingRow=page.locator('tbody .record-row').first();
    const runHref=await processingRow.locator('.record-title').getAttribute('href');
    await processingRow.locator('td').nth(1).click();
    await expect(page).toHaveURL(new RegExp(`${runHref}$`));
    await expect(page.getByRole('heading',{name:'Run controls'}).or(page.locator('.run-graph'))).toBeVisible();
  }
  await page.goto('/admin/insights');
  await expect(page.getByText('Posts in topics', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('hybrid-dashboard.png'), fullPage: true });
});
