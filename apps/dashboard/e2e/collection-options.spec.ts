import { test, expect } from '@playwright/test';

/** Verify live defaults and reversible draft edits without saving configs or submitting a crawl. */
test('live collection flags preserve inheritance and match each source capability', async ({ page }, testInfo) => {
  test.skip(process.env.DASHBOARD_DEPLOYED !== '1', 'Requires the running local backend.');
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode', 'hybrid'));
  for (const source of ['threads', 'youtube', 'news']) {
    const response = await page.request.get(`/api/v1/admin/scrapers/${source}/runtime-config`);
    expect(response.status()).toBe(200);
    const defaults = (await response.json()).data.defaults;
    await page.goto(`/admin/scrapers/${source}`);
    const image = page.getByLabel('Download images');
    const transcript = page.getByLabel('Fetch video transcripts');
    if (source === 'news') {
      await expect(image).toHaveCount(0);
      await expect(transcript).toHaveCount(0);
      continue;
    }
    expect(typeof defaults.download_images).toBe('boolean');
    await expect(image).toBeVisible();
    await expect(transcript).toHaveCount(source === 'youtube' ? 1 : 0);
    const original = await image.inputValue();
    await image.selectOption(original === 'false' ? 'true' : 'false');
    await expect(page.getByRole('button', { name: 'Save configuration' })).toBeEnabled();
    if (source === 'youtube') {
      expect(typeof defaults.fetch_transcript).toBe('boolean');
      await transcript.selectOption('false');
      await page.screenshot({ path: testInfo.outputPath('youtube-collection-options.png'), fullPage: true });
    }
    await page.getByRole('button', { name: 'Reset changes' }).click();
    await expect(image).toHaveValue(original);
    await expect(page.getByRole('button', { name: 'Save configuration' })).toBeDisabled();
  }
});
