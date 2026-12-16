/**
 * Same-origin proxy for exporting the current hot trends ranking (`GET /api/export/ranking?domain=&format=csv|json`).
 */
import type { APIRoute } from 'astro';
import { apiUrl, readDevNamespace } from '../../../lib/server.ts';

const ALLOWED_FORMATS = new Set(['csv', 'json']);

export const GET: APIRoute = async ({ url, cookies }) => {
  const format = (url.searchParams.get('format') ?? 'csv').toLowerCase();
  if (!ALLOWED_FORMATS.has(format)) {
    return new Response('format must be csv or json.', { status: 400 });
  }
  const query = new URLSearchParams({ format });
  const domain = (url.searchParams.get('domain') ?? '').trim();
  const source = (url.searchParams.get('source') ?? '').trim();
  const ns = url.searchParams.get('namespace') ?? readDevNamespace(cookies);
  if (domain) query.set('domain', domain);
  if (source) query.set('source', source);
  if (ns) query.set('namespace', ns);
  try {
    const res = await fetch(`${apiUrl}/rankings/hot/export?${query.toString()}`, {
      signal: AbortSignal.timeout(10_000),
    });
    const body = await res.arrayBuffer();
    const headers = new Headers({ 'Cache-Control': 'no-store' });
    const contentType = res.headers.get('content-type');
    if (contentType) headers.set('Content-Type', contentType);
    const disposition = res.headers.get('content-disposition');
    if (disposition) headers.set('Content-Disposition', disposition);
    return new Response(body, { status: res.status, headers });
  } catch {
    return new Response('Export service unavailable.', { status: 503 });
  }
};
