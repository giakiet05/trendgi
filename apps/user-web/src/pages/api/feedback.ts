/**
 * Same-origin proxy for public user feedback (`POST /api/feedback`).
 * Forwards real visitor IP so the Go server enforces per-IP rate limits and hashes the IP safely.
 */
import type { APIRoute } from 'astro';
import { apiUrl } from '../../lib/server.ts';

export const POST: APIRoute = async ({ request, clientAddress }) => {
  try {
    const raw = await request.text();
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    };
    const cfIp = request.headers.get('cf-connecting-ip');
    if (cfIp) headers['CF-Connecting-IP'] = cfIp;
    const xff = request.headers.get('x-forwarded-for') || clientAddress;
    if (xff) headers['X-Forwarded-For'] = xff;

    const res = await fetch(`${apiUrl}/feedback`, {
      method: 'POST',
      headers,
      body: raw,
      signal: AbortSignal.timeout(6000),
    });
    const body = await res.text();
    return new Response(body, {
      status: res.status,
      headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
    });
  } catch {
    return new Response(JSON.stringify({ success: false, error: { message: 'Không thể gửi góp ý lúc này, vui lòng thử lại sau.' } }), {
      status: 503,
      headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
    });
  }
};
