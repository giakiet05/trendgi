import { defineConfig, devices } from '@playwright/test';

/** Run browser acceptance against a deployed Docker SPA or the local dev container. */
export default defineConfig({
  testDir:'./e2e',timeout:30000,expect:{timeout:7000},fullyParallel:false,workers:1,
  reporter:[['list'],['html',{open:'never'}]],
  use:{baseURL:process.env.DASHBOARD_BASE_URL||'http://127.0.0.1:3000',trace:'retain-on-failure',screenshot:'only-on-failure',...devices['Desktop Chrome']},
  projects:[{name:'chromium'}],
  webServer:process.env.DASHBOARD_BASE_URL?undefined:{command:'npm run dev',url:'http://127.0.0.1:3000',reuseExistingServer:!process.env.CI},
});
