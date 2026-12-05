import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { fileURLToPath } from 'node:url';

/** Shared tokens and palette (ADR-0046), imported from source; the Docker build copies them beside the app. */
const sharedUi = fileURLToPath(new URL('../../packages/ui', import.meta.url));

/** Configure SPA compilation, a same-origin development proxy, and DOM tests. */
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@thesis/ui': sharedUi } },
  server: { fs: { allow: ['.', sharedUi] }, proxy: {
    '/api': { target: process.env.API_UPSTREAM || 'http://server:8080' },
    '/backend': { target: process.env.API_UPSTREAM || 'http://server:8080', rewrite: path => path.replace(/^\/backend/, '') },
  } },
  test: { environment: 'jsdom', setupFiles: ['./src/test-setup.ts'], include: ['src/**/*.test.{ts,tsx}'], restoreMocks: true },
});
