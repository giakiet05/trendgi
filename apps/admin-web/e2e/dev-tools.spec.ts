import { test, expect } from '@playwright/test';

// Read-only check against a dev-mode backend: the page previews the re-cluster window and guards the reset.
// It never clicks a button that changes data.
test('dev tools preview the re-cluster window and guard the reset', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'hybrid'));
  const info = await page.request.get('/api/v1/admin/system/info');
  test.skip(info.status() !== 200 || (await info.json()).data.mode !== 'dev', 'needs a backend in dev mode');
  await page.goto('/admin/system/dev');
  await expect(page.getByRole('heading', { level: 1, name: 'Dev tools' })).toBeVisible();
  await expect(page.getByText('Without a vector')).toBeVisible();
  await expect(page.getByRole('button', { name: /Delete topics and trends/ })).toBeDisabled();
  await page.getByLabel('Type RESET to confirm').fill('reset');
  await expect(page.getByRole('button', { name: /Delete topics and trends/ })).toBeDisabled();
  await page.screenshot({ path: 'test-results/dev-tools.png', fullPage: true });
});
