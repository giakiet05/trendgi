import { useQuery, useQueryClient } from '@tanstack/react-query';
import { usePreferences } from '../app/context';
import { request } from './client';

/** Role of a signed-in user (plan v0.8 section 3.15). */
export type Role = 'ADMIN' | 'VIEWER';
/** Who is using the dashboard; `kind` is `dev` while the local server runs with AUTH_MODE=off. */
export interface Principal { email: string; role: Role; kind: 'user' | 'service' | 'dev'; picture?: string }
/** One email on the access list; the bootstrap admin comes from the server environment and is read-only. */
export interface AccessUser { email: string; role: Role; added_by: string; created_at: string; updated_at: string; bootstrap: boolean }

/** What a page needs: anyone, any signed-in role, or ADMIN. */
export type PageAccess = 'public' | 'viewer' | 'admin';

/** Trend pages anyone may open without signing in (demo); mirrors the server's public reads. */
const publicPages = ['/admin/insights', '/admin/topics', '/admin/trends'];

/** Classify a dashboard path the way the server classifies its API routes. */
export function pageAccess(pathname: string): PageAccess {
  if (pathname.startsWith('/admin/system/access')) return 'admin';
  if (pathname === '/login' || pathname === '/privacy' || pathname === '/admin' || pathname === '/admin/' || publicPages.some(path => pathname === path || pathname.startsWith(`${path}/`))) return 'public';
  return 'viewer';
}

/** Whether a principal may open a page of the given access level. */
export function allowed(access: PageAccess, principal: Principal | null): boolean {
  if (access === 'public') return true;
  if (!principal) return false;
  return access === 'viewer' || principal.role === 'ADMIN';
}

/** Link that starts sign-in and returns to `returnTo` afterwards. */
export function signInHref(returnTo: string): string {
  return `/api/v1/auth/login?return_to=${encodeURIComponent(returnTo)}`;
}

/** Synthetic demo data has no server, so demo mode acts as an admin. */
const demoPrincipal: Principal = { email: 'demo', role: 'ADMIN', kind: 'dev' };

/**
 * The current principal: null for a visitor, undefined while loading.
 * A failed lookup counts as a visitor, so public pages still work when the server is down.
 */
export function useAuth(): { principal: Principal | null | undefined; isAdmin: boolean; signOut: () => Promise<void> } {
  const { mode } = usePreferences(), client = useQueryClient();
  const me = useQuery({ queryKey: ['auth', 'me'], enabled: mode === 'hybrid', staleTime: 60_000, retry: false,
    queryFn: async ({ signal }) => (await request<{ principal?: Principal | null }>('/api/v1/auth/me', { signal })).data?.principal ?? null });
  const principal = mode === 'demo' ? demoPrincipal : me.isError ? null : me.data;
  async function signOut() {
    await request('/api/v1/auth/logout', { method: 'POST' });
    client.clear();
    window.location.assign('/admin');
  }
  return { principal, isAdmin: principal?.role === 'ADMIN', signOut };
}

/** Access tab API (`/api/v1/admin/system/access`, ADMIN only). */
export const accessApi = {
  list: async (signal?: AbortSignal) => (await request<AccessUser[]>('/api/v1/admin/system/access', { signal })).data,
  save: async (email: string, role: Role) => (await request<AccessUser>(`/api/v1/admin/system/access/${encodeURIComponent(email)}`, { method: 'PUT', body: JSON.stringify({ role }) })).data,
  remove: async (email: string) => { await request(`/api/v1/admin/system/access/${encodeURIComponent(email)}`, { method: 'DELETE' }); },
};
