/** Format an observed count without replacing unavailable metrics with zero. */
export function number(value: number | null | undefined): string {
  return value == null ? 'Not available' : new Intl.NumberFormat('en-GB', { maximumFractionDigits: 1 }).format(value);
}

/**
 * Format large counts compactly for tables and summary cards (e.g. 12.4K, 1.5M), returning an em dash when null.
 * @param value Observed count, or null/undefined when not reported.
 * @returns Compact formatted count or em dash.
 */
export function compactNumber(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  if (Math.abs(value) < 1000) return new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 }).format(value);
  return new Intl.NumberFormat('en-GB', { notation: 'compact', maximumFractionDigits: 1 }).format(value);
}

/** Display a UTC timestamp in the chosen IANA timezone, preserving absence. */
export function date(value: string | null | undefined): string {
  if (!value || Number.isNaN(Date.parse(value))) return 'Not available';
  return new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Ho_Chi_Minh', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(value));
}

/**
 * Coarse relative time of a past instant: "just now", "5 min ago", "3 h ago", "2 days ago"; older than a week falls back to the date.
 * @param now Reference instant in epoch milliseconds (tests pass a fixed clock).
 */
export function ago(value: string, now = Date.now()): string {
  const seconds = (now - Date.parse(value)) / 1000;
  if (Number.isNaN(seconds)) return 'Not available';
  if (seconds < 60) return 'just now';
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  if (seconds < 7 * 86400) { const days = Math.floor(seconds / 86400); return `${days} day${days > 1 ? 's' : ''} ago`; }
  return date(value);
}

/**
 * Elapsed time between two instants as "42 s", "3 min 5 s" or "2 h 10 min"; a missing end means "until now".
 * @returns "Not started" when there is no start.
 */
export function elapsed(start: string | null, end: string | null, now = Date.now(), pausedMs = 0): string {
  if (!start) return 'Not started';
  const seconds = Math.max(0, ((end ? Date.parse(end) : now) - Date.parse(start) - Math.max(0, pausedMs)) / 1000);
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
  return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`;
}

/** How long the steps of a processing run or a backtest really ran, without pauses and the time before a retry. */
export interface WorkedTime { worked_ms?: number; working_since?: string | null }

/**
 * Running time as `elapsed` writes it, counting on while a step runs.
 * @returns An em dash when nothing ran yet.
 */
export function workedTime({ worked_ms = 0, working_since }: WorkedTime, now = Date.now()): string {
  if (!working_since) return worked_ms > 0 ? elapsed(new Date(0).toISOString(), new Date(worked_ms).toISOString()) : '—';
  return elapsed(new Date(Date.parse(working_since) - worked_ms).toISOString(), null, now);
}

/** Display a local calendar day (`YYYY-MM-DD`, already UTC+7) as `DD/MM`. */
export function day(value: string): string {
  const [, month, dayOfMonth] = value.split('-');
  return month && dayOfMonth ? `${dayOfMonth}/${month}` : value;
}

/**
 * Shorten text to at most `limit` characters at a word boundary, collapsing whitespace.
 * @param text Source text; empty or missing text returns an empty string.
 * @param limit Maximum length before the ellipsis.
 */
export function excerpt(text: string | null | undefined, limit = 90): string {
  const flat = (text || '').replace(/\s+/g, ' ').trim();
  if (flat.length <= limit) return flat;
  const cut = flat.slice(0, limit), space = cut.lastIndexOf(' ');
  return `${(space > limit * .6 ? cut.slice(0, space) : cut).trimEnd()}…`;
}

/** Title of a post: its own title, else the opening of its text (TikTok/Threads posts have no title). */
export function itemTitle(item: { title: string | null; text: string | null }): string {
  return item.title?.trim() || excerpt(item.text) || 'Untitled post';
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

/** Format a byte count with binary units (KiB = 1024 B), one decimal from KiB up. */
export function bytes(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return 'Not available';
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
  let scaled = value, unit = 0;
  while (Math.abs(scaled) >= 1024 && unit < units.length - 1) { scaled /= 1024; unit++; }
  return unit === 0 ? `${scaled} B` : `${scaled.toFixed(1)} ${units[unit]}`;
}
