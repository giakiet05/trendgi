import type { APIRoute } from 'astro';
import { robotsTxt } from '../lib/seo.ts';
import { siteOrigin } from '../lib/server.ts';

/** GET /robots.txt: allow everything and point crawlers at the sitemap. */
export const GET: APIRoute = () => new Response(robotsTxt(siteOrigin), {
  headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'public, max-age=3600' },
});
