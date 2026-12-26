import { test, expect } from '@playwright/test';

test('approves a keyword proposal into a topic keyword', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'demo'));
  await page.goto('/admin');
  await page.getByRole('navigation', { name: 'Navigation' }).getByRole('link', { name: 'Keyword proposals' }).click();
  await expect(page).toHaveURL(/\/admin\/keyword-proposals$/);
  // The URL changes before the page is replaced, so wait for a proposal row before reading its title.
  const row = page.locator('tbody tr').filter({ has: page.getByRole('button', { name: /^Approve / }) }).first();
  const query = (await row.locator('.record-title').textContent())!;
  await row.getByLabel(`YouTube for ${query}`).uncheck();
  await row.getByLabel(`TikTok for ${query}`).uncheck();
  await row.getByLabel(`Facebook for ${query}`).uncheck();
  await row.getByRole('button', { name: `Approve ${query}` }).click();
  await expect(page.getByRole('status')).toContainText(`Approved “${query}” for Threads.`);
  await page.goto('/admin/scrapers/threads?section=keywords&origin=TOPIC');
  const keyword = page.locator('tbody tr').filter({ hasText: query });
  await expect(keyword.locator('a[href^="/admin/topics/"]')).toHaveAttribute('href', /\/admin\/topics\//);
});

test('links topic keywords to their topic in live mode', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'hybrid'));
  const topicId = '0190a8f2-7c1e-7d3a-9b4f-2a6c1e8d5f01';
  await page.route('**/api/v1/admin/scrapers/threads/keywords?**', route => route.fulfill({ json: { success: true, meta: { page: { number: 1, size: 10, total_items: 1, total_pages: 1 } },
    data: [{ id: '0190a8f2-7c1e-7d3a-9b4f-2a6c1e8d5f02', source: 'threads', query: 'bão yagi', is_active: true, origin: { type: 'TOPIC', topic_id: topicId }, created_at: '2026-11-15T07:00:00Z', updated_at: '2026-11-15T07:00:00Z' }] } }));
  await page.goto('/admin/scrapers/threads?section=keywords');
  const row = page.locator('tbody tr').filter({ hasText: 'bão yagi' });
  await expect(row.getByRole('link', { name: 'Unnamed topic' })).toHaveAttribute('href', `/admin/topics/${topicId}`);
});
