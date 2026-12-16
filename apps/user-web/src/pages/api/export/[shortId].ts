/**
 * Same-origin proxy for exporting a public trend report (`GET /api/export/:shortId?format=csv|json|md`).
 * Forwards the server's attachment download without exposing internal API URLs to browsers.
 */
import type { APIRoute } from 'astro';
import { apiUrl, readDevNamespace } from '../../../lib/server.ts';

const ALLOWED_FORMATS = new Set(['csv', 'json', 'md']);

export const GET: APIRoute = async ({ params, url, cookies }) => {
  const shortId = (params.shortId ?? '').trim();
  if (!shortId || !/^[a-zA-Z0-9_-]{4,64}$/.test(shortId)) {
    return new Response('Invalid topic ID.', { status: 400 });
  }
  const format = (url.searchParams.get('format') ?? 'csv').toLowerCase();
  if (!ALLOWED_FORMATS.has(format)) {
    return new Response('format must be csv, json, or md.', { status: 400 });
  }
  const ns = url.searchParams.get('namespace') ?? readDevNamespace(cookies);
  const query = new URLSearchParams({ format });
  if (ns) query.set('namespace', ns);
  try {
    const res = await fetch(`${apiUrl}/topics/${encodeURIComponent(shortId)}/export?${query.toString()}`, {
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
