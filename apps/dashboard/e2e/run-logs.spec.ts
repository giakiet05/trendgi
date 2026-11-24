import { test, expect, type Page } from '@playwright/test';
import type { DemoState } from '../src/data/contracts';

/** Read the synthetic demo store once the app has created it. */
async function demoData(page: Page): Promise<DemoState> {
  await expect.poll(() => page.evaluate(() => localStorage.getItem('thesis.dashboard.demo.v10'))).not.toBeNull();
  return page.evaluate(() => JSON.parse(localStorage.getItem('thesis.dashboard.demo.v10')!));
}

test.describe('run logs (v0.5 round 1)', () => {
  test.beforeEach(async ({ page }) => { await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'demo')); });

  test('a failed pipeline step shows its log with the failure and stack trace', async ({ page }) => {
    await page.goto('/admin/processing');
    const run = (await demoData(page)).pipelineRuns.find(r => r.status === 'FAILED')!;
    await page.goto(`/admin/processing/runs/${run.id}`);
    await page.locator('.run-nav-step').filter({ hasText: 'Failed' }).first().click();
    const log = page.locator('.log-viewer');
    await expect(log.getByText('job failed')).toBeVisible();
    await log.getByText('Stack trace').click();
    await expect(log.locator('pre')).toContainText('StepError');
    await log.getByLabel('Show').selectOption('ERROR');
    await expect(log.getByText('job started')).toHaveCount(0);
    await page.screenshot({ path: 'test-results/pipeline-run-log.png', fullPage: true });
  });

  test('a scraper run lists targets from its log and filters the log by target', async ({ page }) => {
    await page.goto('/admin/scrapers/runs');
    const run = (await demoData(page)).runs.find(r => r.counts.targets_failed > 0 && r.started_at)!;
    await page.goto(`/admin/scrapers/runs/${run.id}`);
    const targets = page.locator('section.panel').filter({ has: page.getByRole('heading', { name: 'Targets' }) });
    await targets.getByRole('button', { name: /demo-target-1/ }).click();
    await expect(page.getByText('The page or channel could not be opened', { exact: false })).toBeVisible();
    const log = page.locator('section.panel').filter({ has: page.getByRole('heading', { name: 'demo-target-1 · log' }) });
    await expect(log.getByText('target_failed')).toBeVisible();
    await expect(log.getByText('target_completed')).toHaveCount(0);
    await page.screenshot({ path: 'test-results/scraper-run-log.png', fullPage: true });
  });
});
