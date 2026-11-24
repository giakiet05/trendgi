import { test, expect } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'demo'));
});

test('opens scraper cards and keeps their latest-run links independent', async ({ page }) => {
  await page.goto('/admin/scrapers');
  const card = page.locator('.scraper-card').first();
  await expect(card.getByRole('link', { name: 'Manage', exact: true })).toHaveCount(0);
  const title = card.locator('a.record-title');
  await expect(title).toHaveAttribute('href', '/admin/scrapers/threads');
  await title.focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/admin\/scrapers\/threads$/);
  await page.goBack();
  await card.locator('.scraper-service').click();
  await expect(page).toHaveURL(/\/admin\/scrapers\/threads$/);
  await page.goto('/admin/scrapers');
  const run = page.locator('.scraper-card').first().locator('a[href^="/admin/scrapers/runs/"]');
  const href = await run.getAttribute('href');
  await run.click();
  await expect(page).toHaveURL(new RegExp(`${href}$`));
});

test('opens scraper runs by clicking their status cells', async ({ page }) => {
  await page.goto('/admin/runs');
  await expect(page.getByRole('columnheader', { name: 'Actions', exact: true })).toHaveCount(0);
  const row = page.locator('tbody .record-row').first();
  const href = await row.locator('.record-title').getAttribute('href');
  await row.locator('td').nth(2).click();
  await expect(page).toHaveURL(new RegExp(`${href}$`));
  await expect(page.getByRole('heading', { name: 'Identifiers and configuration' })).toBeVisible();
});

test('opens pipeline runs and documents from their rows', async ({ page }) => {
  await page.goto('/admin/pipeline');
  const run = page.locator('.record-row').filter({ has: page.locator('a[href^="/admin/processing/runs/"]') }).first();
  const runHref = await run.locator('.record-title').getAttribute('href');
  await expect(run.locator('a')).toHaveCount(1);
  await expect(page.getByRole('columnheader', { name: 'Actions', exact: true })).toHaveCount(0);
  await run.locator('td').nth(1).click();
  await expect(page).toHaveURL(new RegExp(`${runHref}$`));
  await page.goto('/admin/pipeline/documents');
  const document = page.locator('.record-row').first();
  const documentHref = await document.locator('.record-title').getAttribute('href');
  await document.locator('td').nth(2).click();
  await expect(page).toHaveURL(new RegExp(`${documentHref}$`));
});

for (const [path, cell] of [['trends', 3], ['topics', 1], ['items', 1]] as const) {
  test(`opens ${path} by clicking non-link cells`, async ({ page }) => {
    await page.goto(`/admin/${path}`);
    await expect(page.getByRole('columnheader', { name: 'Actions', exact: true })).toHaveCount(0);
    const row = page.locator('tbody .record-row').first();
    const href = await row.locator('.record-title').getAttribute('href');
    await row.locator('td').nth(cell).click();
    await expect(page).toHaveURL(new RegExp(`${href}$`));
  });
}

test('opens evidence cards while preserving the item list related-topic link', async ({ page }) => {
  await page.goto('/admin/items');
  const topic = page.locator('tbody a[href^="/admin/topics/"]').first();
  const href = await topic.getAttribute('href');
  await topic.click();
  await expect(page).toHaveURL(new RegExp(`${href}$`));
  const card = page.locator('.evidence-card').first();
  const itemHref = await card.locator('.evidence-title').getAttribute('href');
  await card.locator('.evidence-author').click();
  await expect(page).toHaveURL(new RegExp(`${itemHref}$`));
});

test('opens seed and keyword editors from rows without activating them through toggle buttons', async ({ page }) => {
  for (const section of ['seeds', 'keywords']) {
    await page.goto(`/admin/scrapers/threads?section=${section}`);
    const row = page.locator('.record-row').first();
    await row.locator('td').nth(1).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.keyboard.press('Escape');
    const toggle = row.getByRole('button', { name: /^(Enable|Disable) / });
    const previous = await toggle.getAttribute('aria-label');
    await toggle.click();
    await expect(page.getByText('Target status updated.', { exact: true })).toBeVisible();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(row.getByRole('button', { name: /^(Enable|Disable) / })).not.toHaveAttribute('aria-label', previous!);
    await expect(page).toHaveURL(new RegExp(`section=${section}$`));
  }
});

test('opens the overview spotlight and Processor summary cards', async ({ page }) => {
  await page.goto('/admin/insights');
  const spotlight = page.locator('.spotlight');
  await expect(spotlight.locator('a')).toHaveCount(1);
  const trendHref = await spotlight.locator('a').getAttribute('href');
  await spotlight.locator(':scope > div > p').click();
  await expect(page).toHaveURL(new RegExp(`${trendHref}$`));
  await page.goto('/admin');
  // Overview (plan v0.6 round 3): the Processor cell of the health strip opens the latest run, by keyboard too.
  const processor = page.locator('.health-cell').filter({ hasText: 'Processor' });
  const runHref = await processor.getAttribute('href');
  expect(runHref).toMatch(/\/admin\/processing\/runs\//);
  await processor.focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(new RegExp(`${runHref}$`));
  await page.goBack();
  const recent = page.locator('section.panel').filter({ has: page.getByRole('heading', { name: 'Recent runs' }) }).locator('tbody a.record-title').first();
  const recentHref = await recent.getAttribute('href');
  await recent.click();
  await expect(page).toHaveURL(new RegExp(`${recentHref}$`));
});
