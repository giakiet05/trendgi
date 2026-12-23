import { test, expect } from '@playwright/test';
import type { DemoState } from '../src/data/contracts';

/** Rename a topic, see the name on its trend, request a reanalysis, then go back to the generated name. */
test('renames a topic, requests a reanalysis and restores the generated name', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'demo'));
  await page.goto('/admin/topics');
  await expect.poll(() => page.evaluate(() => localStorage.getItem('thesis.dashboard.demo.v11'))).not.toBeNull();
  const state: DemoState = await page.evaluate(() => JSON.parse(localStorage.getItem('thesis.dashboard.demo.v11')!));
  const trend = state.trends[0], heading = page.getByRole('heading', { level: 1 });
  await page.goto(`/admin/topics/${trend.topic_id}`);
  const original = await heading.innerText();
  await page.getByRole('button', { name: 'Rename' }).click();
  await page.getByLabel('New name').fill('Olympia chung kết');
  await page.getByRole('button', { name: 'Save name' }).click();
  await expect(heading).toHaveText('Olympia chung kết');
  await page.getByRole('button', { name: 'Reanalyze' }).click();
  await expect(page.getByRole('button', { name: 'Reanalysis requested' })).toBeDisabled();
  await page.goto(`/admin/trends/${trend.id}`);
  await expect(heading).toHaveText('Olympia chung kết');
  await page.goto(`/admin/topics/${trend.topic_id}`);
  await page.getByRole('button', { name: 'Rename' }).click();
  await page.getByRole('button', { name: 'Use the generated name' }).click();
  await expect(heading).toHaveText(original);
});
