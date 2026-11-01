/** Format an observed count without replacing unavailable metrics with zero. */
export function number(value: number | null | undefined): string {
  return value == null ? 'Not available' : new Intl.NumberFormat('en-GB', { maximumFractionDigits: 1 }).format(value);
}

/** Display a UTC timestamp in the chosen IANA timezone, preserving absence. */
export function date(value: string | null | undefined, compact = false): string {
  if (!value || Number.isNaN(Date.parse(value))) return 'Not available';
  return new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Ho_Chi_Minh', day: '2-digit', month: '2-digit', ...(compact ? {} : { year: 'numeric' }), hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(value));
}

/** Format a nullable proportion without asserting a missing confidence value. */
export function percent(value: number | null | undefined): string { return value == null ? 'Not available' : `${number(value * 100)}%`; }

/** Filter inclusive calendar-day boundaries using the product's Vietnam timezone. */
export function inPeriod(value: string | null, from?: string, to?: string): boolean {
  if (!from && !to) return true;
  if (!value) return false;
  const instant = Date.parse(value);
  return (!from || instant >= Date.parse(`${from}T00:00:00+07:00`)) && (!to || instant <= Date.parse(`${to}T23:59:59.999+07:00`));
}

/** Normalize user search input consistently without modifying stored content. */
export function searchKey(value: string): string { return value.trim().toLocaleLowerCase('vi'); }

/** Read a safe pagination number from shareable URL state. */
export function pageNumber(value: string | null): number { const n = Number(value); return Number.isSafeInteger(n) && n > 0 ? n : 1; }

/** Accept only external HTTP links; reject script URLs in rendered evidence. */
export function safeLink(value: string): string | undefined { try { const u = new URL(value); return ['http:', 'https:'].includes(u.protocol) && !u.username && !u.password ? u.href : undefined; } catch { return undefined; } }
