import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

/** Configure SPA compilation, a same-origin development proxy, and DOM tests. */
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: {
    '/api': { target: process.env.API_UPSTREAM || 'http://server:8080' },
    '/backend': { target: process.env.API_UPSTREAM || 'http://server:8080', rewrite: path => path.replace(/^\/backend/, '') },
  } },
  test: { environment: 'jsdom', setupFiles: ['./src/test-setup.ts'], include: ['src/**/*.test.{ts,tsx}'], restoreMocks: true },
});
