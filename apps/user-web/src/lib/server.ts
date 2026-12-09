/** Server-only wiring: the API client, site origin, feature switches and structured logging. */
import { createPublicApi, type PublicApi } from './api.ts';

/** Public API base URL on the internal Docker network. */
export const apiUrl = (process.env.API_URL || 'http://server:8080/api/public/v1').replace(/\/+$/, '');

/** Canonical origin of the site, used in canonical links, the sitemap and JSON-LD. */
export const siteOrigin = (process.env.SITE_URL || 'https://trendgi.io.vn').replace(/\/+$/, '');

/**
 * Domain chips and pages (plan v0.9.1 section 3.13). Topics carry a domain from topic-analysis-v9 on; production turns
 * this on with DOMAINS_ENABLED=true once enough topics were analyzed again, local compose.dev.yaml turns it on by default.
 */
export const domainsEnabled = process.env.DOMAINS_ENABLED === 'true';

/** Dev mode (ADR-0020): exposes the data-source (backtest namespace) switcher on the local public site only. */
export const devMode = process.env.APP_MODE === 'dev';

/** Deployed release tag or branch name (from compose TAG), shown subtly in the footer. */
export const appVersion = (process.env.APP_VERSION || '').trim() || null;

/** Cookie name holding the selected backtest namespace in dev mode. */
export const devNamespaceCookie = 'trendgi_namespace';

const namespacePattern = /^[a-zA-Z0-9._-]{1,64}$/;

/**
 * Read the active dev-mode backtest namespace from request cookies; always null in production.
 * @param cookies Astro request cookies.
 * @returns Validated namespace string, or null for live data.
 */
export function readDevNamespace(cookies: { get(name: string): { value: string } | undefined }): string | null {
  if (!devMode) return null;
  const raw = cookies.get(devNamespaceCookie)?.value?.trim() ?? '';
  return raw && namespacePattern.test(raw) ? raw : null;
}

/** Address for removal requests on the privacy page; the section is hidden when unset. */
export const contactEmail = process.env.CONTACT_EMAIL || null;

/** Shared client of the public API. */
export const api: PublicApi = createPublicApi(apiUrl);

/**
 * Write one structured log line to stderr.
 * @param level "info", "warn" or "error".
 * @param message Short constant message.
 * @param fields Context such as the path and error text; never request bodies or personal data.
 */
export function log(level: 'info' | 'warn' | 'error', message: string, fields: Record<string, unknown> = {}): void {
  process.stderr.write(`${JSON.stringify({ time: new Date().toISOString(), level, message, ...fields })}\n`);
}
