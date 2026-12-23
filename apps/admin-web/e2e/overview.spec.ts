import { test, expect } from '@playwright/test';

// Overview (plan v0.6 round 3, mockup approved 24/11) on demo data: every section renders and links somewhere.
test('overview shows headline numbers, health, attention, charts, sources and recent runs', async ({ page }, testInfo) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'demo'));
  await page.goto('/admin');
  await expect(page.getByRole('heading', { level: 1, name: 'Overview', exact: true })).toBeVisible();
  const kpis = page.getByRole('region', { name: 'Headline numbers' });
  for (const label of ['Posts collected · 24 h', 'Posts collected · 7 days', 'Active topics', 'Open trends', 'Kafka backlog']) await expect(kpis.getByText(label)).toBeVisible();
  for (const heading of ['Health', 'Needs attention', 'Posts collected per day', 'Runs in the last 24 hours', 'Sources', 'Recent runs']) {
    await expect(page.getByRole('heading', { name: heading, exact: true })).toBeVisible();
  }
  await expect(page.locator('.health-cell')).toHaveCount(7);
  await expect(page.locator('.timeline-lane')).toHaveCount(6);
  const tile = page.locator('.scraper-card').first();
  for (const label of ['Service', 'Configuration', 'Next run']) await expect(tile.locator('dt', { hasText: label })).toBeVisible();
  await expect(page.locator('.tile-signals')).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('overview.png'), fullPage: true });
});
