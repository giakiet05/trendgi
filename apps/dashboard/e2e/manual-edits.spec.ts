import { test, expect } from '@playwright/test';
import type { DemoState } from '../src/data/contracts';

/** Rename a trend, request a reanalysis, then go back to the generated title (v0.5 round 4). */
test('renames a trend, requests a reanalysis and restores the generated title', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'demo'));
  await page.goto('/admin/trends');
  await expect.poll(() => page.evaluate(() => localStorage.getItem('thesis.dashboard.demo.v10'))).not.toBeNull();
  const state: DemoState = await page.evaluate(() => JSON.parse(localStorage.getItem('thesis.dashboard.demo.v10')!));
  const trend = state.trends[0];
  await page.goto(`/admin/trends/${trend.id}`);
  const original = await page.getByRole('heading', { level: 1 }).innerText();
  await page.getByRole('button', { name: 'Rename' }).click();
  await page.getByLabel('New title').fill('Olympia chung kết');
  await page.getByRole('button', { name: 'Save title' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Olympia chung kết');
  await page.getByRole('button', { name: 'Reanalyze' }).click();
  await expect(page.getByRole('button', { name: 'Reanalysis requested' })).toBeDisabled();
  await page.reload();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Olympia chung kết');
  await page.getByRole('button', { name: 'Rename' }).click();
  await page.getByRole('button', { name: 'Use the generated title' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(original);
});
