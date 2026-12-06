/**
 * Same-origin proxy for public live traffic heartbeat (`POST /api/traffic`) and stats (`GET /api/traffic`).
 * Forwards real visitor IP and User-Agent so the Go server can exclude bots and count active sessions.
 */
import type { APIRoute } from 'astro';
import { apiUrl } from '../../lib/server.ts';

function forwardHeaders(request: Request, clientAddress?: string): Record<string, string> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const ua = request.headers.get('user-agent');
  if (ua) headers['User-Agent'] = ua;
  const cfIp = request.headers.get('cf-connecting-ip');
  if (cfIp) headers['CF-Connecting-IP'] = cfIp;
  const xff = request.headers.get('x-forwarded-for') || clientAddress;
  if (xff) headers['X-Forwarded-For'] = xff;
  return headers;
}

export const GET: APIRoute = async ({ request, clientAddress }) => {
  try {
    const res = await fetch(`${apiUrl}/traffic`, {
      headers: forwardHeaders(request, clientAddress),
      signal: AbortSignal.timeout(4000),
    });
    const body = await res.text();
    return new Response(body, {
      status: res.status,
      headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
    });
  } catch {
    return new Response(JSON.stringify({ success: true, data: { online: 0, today_views: 0, month_views: 0 } }), {
      status: 200,
      headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
    });
  }
};

export const POST: APIRoute = async ({ request, clientAddress }) => {
  try {
    const raw = await request.text();
    const res = await fetch(`${apiUrl}/traffic/ping`, {
      method: 'POST',
      headers: { ...forwardHeaders(request, clientAddress), 'Content-Type': 'application/json' },
      body: raw,
      signal: AbortSignal.timeout(4000),
    });
    const body = await res.text();
    return new Response(body, {
      status: res.status,
      headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
    });
  } catch {
    return new Response(JSON.stringify({ success: true, data: { online: 0, today_views: 0, month_views: 0 } }), {
      status: 200,
      headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
    });
  }
};
