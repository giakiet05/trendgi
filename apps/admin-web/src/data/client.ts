import type { ApiEnvelope, ApiFailure, Page } from './contracts';

/** ApiError preserves stable codes, field errors, and request correlation. */
export class ApiError extends Error {
  constructor(public code: string, message: string, public details: { field: string; message: string }[] = [], public requestId?: string, public status = 0) { super(message); this.name = 'ApiError'; }
}

/** Fetch JSON with a bounded lifetime, caller cancellation, and no hidden mutation retry. */
export async function request<T>(path: string, init: RequestInit = {}): Promise<ApiEnvelope<T>> {
  const timeout = AbortSignal.timeout(15000);
  const signal = init.signal ? AbortSignal.any([init.signal, timeout]) : timeout;
  let response: Response;
  try { response = await fetch(path, { ...init, signal, headers: { Accept: 'application/json', ...(init.body ? { 'Content-Type': 'application/json' } : {}), ...init.headers } }); }
  catch (error) {
    if (init.signal?.aborted) throw error;
    if (timeout.aborted) throw new ApiError('REQUEST_TIMEOUT', 'The request took too long. Try again.');
    throw new ApiError('NETWORK_ERROR', 'Could not connect to the backend. Check the service and try again.');
  }
  let envelope: ApiEnvelope<T> | ApiFailure;
  try { envelope = await response.json(); }
  catch { throw new ApiError('INVALID_RESPONSE', 'The backend returned an invalid response.', [], response.headers.get('X-Request-ID') || undefined, response.status); }
  if (!response.ok || !envelope || envelope.success !== true) {
    const error = envelope && envelope.success === false ? envelope.error : undefined;
    throw new ApiError(error?.code || 'HTTP_ERROR', error?.message || 'The request was unsuccessful.', error?.details, error?.request_id || response.headers.get('X-Request-ID') || undefined, response.status);
  }
  return envelope;
}

/** Convert the canonical envelope into a paginated frontend value. */
export async function requestPage<T>(path: string, signal?: AbortSignal): Promise<Page<T>> {
  const result = await request<T[]>(path, { signal });
  if (!Array.isArray(result.data) || !result.meta?.page) throw new ApiError('INVALID_RESPONSE', 'Invalid paginated response.');
  return { items: result.data, page: result.meta.page };
}

/** Serialize closed query fields, omitting empty optional filters. */
export function queryString(values: Record<string, string | number | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value !== undefined && value !== '') params.set(key, String(value));
  return params.toString();
}
