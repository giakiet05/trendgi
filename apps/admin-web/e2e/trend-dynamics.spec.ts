import { test, expect } from '@playwright/test';
import type { DemoState } from '../src/data/contracts';

/** The topic page tells the whole story; each trend of it has a short page of its own. */
test('a topic that was hot twice shows its activity, story, spread and both trends', async ({ page }, testInfo) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'demo'));
  await page.goto('/admin/trends');
  await expect.poll(() => page.evaluate(() => localStorage.getItem('thesis.dashboard.demo.v11'))).not.toBeNull();
  const state: DemoState = await page.evaluate(() => JSON.parse(localStorage.getItem('thesis.dashboard.demo.v11')!));
  const twice = state.topics.find(topic => state.trends.filter(trend => trend.topic_id === topic.id).length > 1)!;
  await page.goto(`/admin/topics/${twice.id}`);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(twice.name);
  await expect(page.getByRole('img', { name: 'Posts in 24 hours' }).locator('svg').first()).toBeVisible();
  const trends = page.locator('section.panel').filter({ has: page.getByRole('heading', { name: 'Trends of this topic' }) });
  await expect(trends.locator('tbody tr')).toHaveCount(2);
  const story = page.locator('section.panel').filter({ has: page.getByRole('heading', { name: 'Development', exact: true }) });
  await expect(story.getByText('Trend opened')).toHaveCount(2);
  await page.screenshot({ path: testInfo.outputPath('topic.png'), fullPage: true });
  await trends.locator('a[href^="/admin/trends/"]').first().click();
  await expect(page.getByRole('heading', { name: 'Why it opened and ended' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Other trends of this topic' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('trend.png'), fullPage: true });
  await page.goto(`/admin/topics/${state.topics.find(topic => topic.dynamics)!.id}`);
  const spread = page.locator('section.panel').filter({ has: page.getByRole('heading', { name: 'How it spreads' }) });
  await expect(spread.getByText('Posts from channels outside the seed list')).toBeVisible();
  await expect(spread.getByText('tiktok:vtv24news')).toBeVisible();
});
