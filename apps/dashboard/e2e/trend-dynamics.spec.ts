import { test, expect } from '@playwright/test';
import type { DemoState } from '../src/data/contracts';

/** The trend page tells the trend's story: timeline against the pre-trend level, state changes, waves and spread. */
test('a revived trend shows its lifecycle timeline, waves and spread numbers', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'demo'));
  await page.goto('/admin/trends');
  await expect.poll(() => page.evaluate(() => localStorage.getItem('thesis.dashboard.demo.v10'))).not.toBeNull();
  const state: DemoState = await page.evaluate(() => JSON.parse(localStorage.getItem('thesis.dashboard.demo.v10')!));
  const trend = state.trends.find(t => t.dynamics)!;
  await page.goto(`/admin/trends/${trend.id}`);
  const timeline = page.locator('section.panel').filter({ has: page.getByRole('heading', { name: 'Lifecycle timeline' }) });
  await expect(timeline.getByText('the level before the trend opened', { exact: false })).toBeVisible();
  await expect(timeline.locator('.transition-list li').first()).toBeVisible();
  const spread = page.locator('section.panel').filter({ has: page.getByRole('heading', { name: 'How it spreads' }) });
  await expect(spread.getByText('Posts from channels outside the seed list')).toBeVisible();
  await expect(spread.getByText('tiktok:vtv24news')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Waves' })).toBeVisible();
  await page.screenshot({ path: 'test-results/trend-dynamics.png', fullPage: true });
});
