// Astro configuration of the public site (ADR-0046): every page is rendered on the server by the Node adapter.
import { defineConfig } from 'astro/config';
import node from '@astrojs/node';
import { fileURLToPath } from 'node:url';

/** Shared tokens and palette, imported from source like the dashboard does. */
const sharedUi = fileURLToPath(new URL('../../packages/ui', import.meta.url));

export default defineConfig({
  output: 'server',
  adapter: node({ mode: 'standalone' }),
  site: process.env.PUBLIC_SITE_URL || 'https://trendgi.io.vn',
  trailingSlash: 'never',
  server: { host: true, port: 4321 },
  vite: {
    resolve: { alias: { '@thesis/ui': sharedUi } },
    server: { fs: { allow: ['.', sharedUi] } },
  },
});
