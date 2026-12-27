import { test, expect, type Page } from '@playwright/test';
import type { DemoState } from '../src/data/contracts';

const KEY = 'thesis.dashboard.demo.v12';

/** Open the demo with topics in the states the review step leaves behind. @param edit Change applied to the stored demo data. */
async function openDemo(page: Page, edit: (state: DemoState) => void): Promise<DemoState> {
  await page.goto('/admin/trends');
  await page.evaluate(() => localStorage.setItem('thesis.dashboard.mode', 'demo'));
  await page.reload();
  await expect.poll(() => page.evaluate(key => localStorage.getItem(key), KEY)).not.toBeNull();
  const state: DemoState = await page.evaluate(key => JSON.parse(localStorage.getItem(key)!), KEY);
  edit(state);
  await page.evaluate(([key, value]) => localStorage.setItem(key, value), [KEY, JSON.stringify(state)] as const);
  await page.reload();
  return state;
}

test('a topic that was taken down leaves the list and can be brought back', async ({ page }) => {
  const state = await openDemo(page, demo => { Object.assign(demo.topics[2], { lifecycle_status: 'ARCHIVED', removed: { reason: 'OFF_MATTER', into: null, at: demo.topics[2].last_seen_at } }); });
  const topic = state.topics[2];
  await page.goto('/admin/topics');
  await expect(page.locator('tbody tr').first()).toBeVisible();
  await expect(page.locator('tbody').getByText(topic.name, { exact: true })).toHaveCount(0);
  await page.goto(`/admin/topics/${topic.id}`);
  await expect(page.getByRole('heading', { name: 'Taken down' })).toBeVisible();
  await page.getByRole('button', { name: 'Bring back' }).click();
  await expect(page.getByRole('heading', { name: 'Taken down' })).toHaveCount(0);
  await page.goto('/admin/topics');
  await expect(page.locator('tbody').getByText(topic.name, { exact: true }).first()).toBeVisible();
});

test('a merged topic leads to the topic that stays', async ({ page }) => {
  const state = await openDemo(page, demo => { Object.assign(demo.topics[3], { lifecycle_status: 'ARCHIVED', removed: { reason: 'DUPLICATE', into: demo.topics[0].id, at: demo.topics[3].last_seen_at } }); });
  await page.goto(`/admin/topics/${state.topics[3].id}`);
  await expect(page.getByRole('heading', { name: 'Merged into another topic' })).toBeVisible();
  await page.getByRole('link', { name: 'Open the other topic' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(state.topics[0].name);
});

test('an emerging trend can be filtered and opened', async ({ page }) => {
  const state = await openDemo(page, demo => { demo.trends.find(trend => trend.status === 'RISING')!.status = 'EMERGING'; });
  const trend = state.trends.find(entry => entry.status === 'EMERGING')!;
  await page.goto('/admin/trends?status=EMERGING');
  await expect(page.locator('tbody tr').first()).toContainText('Emerging');
  await expect(page.locator('tbody').getByText(trend.name, { exact: true }).first()).toBeVisible();
  await page.goto(`/admin/trends/${trend.id}`);
  await expect(page.getByText('Emerging').first()).toBeVisible();
});
