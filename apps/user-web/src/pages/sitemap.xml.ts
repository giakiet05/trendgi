import type { APIRoute } from 'astro';
import { sitemapXml } from '../lib/seo.ts';
import { api, log, siteOrigin } from '../lib/server.ts';

/** GET /sitemap.xml: fixed pages plus every public topic, rebuilt from the API at most every 10 minutes by caches. */
export const GET: APIRoute = async () => {
  try {
    const topics = await api.sitemap();
    return new Response(sitemapXml(siteOrigin, topics), {
      headers: { 'Content-Type': 'application/xml; charset=utf-8', 'Cache-Control': 'public, s-maxage=600' },
    });
  } catch (error) {
    log('error', 'sitemap data failed', { error: String(error) });
    return new Response('Sitemap temporarily unavailable', { status: 503, headers: { 'Retry-After': '300' } });
  }
};
