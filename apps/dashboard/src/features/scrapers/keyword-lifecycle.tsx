import type { Keyword, KeywordPolicy, KeywordProposal, KeywordStopReason } from '../../data/contracts';
import { Time } from '../../components/ui';
import { useT } from '../../lib/i18n';

/** Readable names of the expiry sweep's stop reasons (ADR-0033, plan v0.9 3.13). */
export const stopReasonNames: Record<KeywordStopReason, string> = {
  TTL: 'time to live reached', TOPIC_INACTIVE: 'topic no longer active', EMPTY_CRAWLS: 'recent crawls found nothing for its topic',
  REPLACED: 'replaced by a newer topic keyword', MANUAL: 'turned off by an admin', ARCHIVED: 'archived by an admin',
};

const HOUR_MS = 3_600_000;
const DAY_MS = 24 * HOUR_MS;

/**
 * Format an hour-based TTL concisely (for example `24h`, `3d`, `36h`).
 * @param hours Positive TTL duration in hours.
 * @returns Short human-readable duration label.
 */
export function formatTtlHours(hours: number): string {
  if (hours >= 48 && hours % 24 === 0) return `${hours / 24}d`;
  return `${hours}h`;
}

/**
 * Format remaining time until a future ISO timestamp.
 * @param targetIso ISO 8601 expiry timestamp, or null when there is no expiry.
 * @param now Reference clock (defaults to current time).
 * @returns Countdown string such as `14h 20m left`, `2d 4h left`, `Expired`, or `—`.
 */
export function formatRemaining(targetIso: string | null | undefined, now: Date = new Date()): string {
  if (!targetIso) return '—';
  const targetMs = Date.parse(targetIso);
  if (Number.isNaN(targetMs)) return '—';
  const diff = targetMs - now.getTime();
  if (diff <= 0) return 'Expired';
  if (diff < 60_000) return '< 1m left';
  const totalMinutes = Math.floor(diff / 60_000);
  const days = Math.floor(totalMinutes / (60 * 24));
  const hours = Math.floor((totalMinutes % (60 * 24)) / 60);
  const minutes = totalMinutes % 60;
  if (days > 0) return hours > 0 ? `${days}d ${hours}h left` : `${days}d left`;
  if (hours > 0) return minutes > 0 ? `${hours}h ${minutes}m left` : `${hours}h left`;
  return `${minutes}m left`;
}

/**
 * Compute TTL label and remaining countdown for a pending keyword proposal.
 * @param proposal Keyword proposal row.
 * @param policy Active keyword policy (falls back to 24h while loading).
 * @param now Reference clock.
 * @returns TTL label, remaining countdown (or `—` when not pending), and ISO expiry time.
 */
export function proposalTtlInfo(
  proposal: Pick<KeywordProposal, 'status' | 'created_at' | 'restored_at'>,
  policy?: Pick<KeywordPolicy, 'proposal_ttl_hours'> | null,
  now: Date = new Date(),
): { ttl: string; remaining: string; expiresAt: string | null } {
  const hours = policy?.proposal_ttl_hours ?? 24;
  const ttl = formatTtlHours(hours);
  if (proposal.status !== 'PENDING') return { ttl, remaining: '—', expiresAt: null };
  const baseMs = Date.parse(proposal.restored_at || proposal.created_at);
  if (Number.isNaN(baseMs)) return { ttl, remaining: '—', expiresAt: null };
  const expiresAt = new Date(baseMs + hours * HOUR_MS).toISOString();
  return { ttl, remaining: formatRemaining(expiresAt, now), expiresAt };
}

/**
 * Compute TTL label and remaining countdown for a scraper keyword (TOPIC or USER).
 * @param keyword Scraper keyword row.
 * @param policy Active keyword policy (falls back to 24h for TOPIC keywords while loading).
 * @param now Reference clock.
 * @returns TTL label, remaining countdown, and effective ISO expiry time.
 */
export function keywordTtlInfo(
  keyword: Pick<Keyword, 'origin' | 'is_active' | 'created_at' | 'activated_at' | 'expires_at'>,
  policy?: Pick<KeywordPolicy, 'keyword_ttl_hours'> | null,
  now: Date = new Date(),
): { ttl: string; remaining: string; expiresAt: string | null } {
  if (keyword.origin.type === 'TOPIC') {
    const hours = policy?.keyword_ttl_hours ?? 24;
    const ttl = formatTtlHours(hours);
    if (!keyword.is_active) return { ttl, remaining: '—', expiresAt: null };
    const startMs = Date.parse(keyword.activated_at || keyword.created_at);
    let expiresMs = Number.isNaN(startMs) ? NaN : startMs + hours * HOUR_MS;
    if (keyword.expires_at) {
      const explicitMs = Date.parse(keyword.expires_at);
      if (!Number.isNaN(explicitMs) && (Number.isNaN(expiresMs) || explicitMs < expiresMs)) expiresMs = explicitMs;
    }
    if (Number.isNaN(expiresMs)) return { ttl, remaining: '—', expiresAt: null };
    const expiresAt = new Date(expiresMs).toISOString();
    return { ttl, remaining: formatRemaining(expiresAt, now), expiresAt };
  }
  if (!keyword.expires_at) return { ttl: 'No expiry', remaining: '—', expiresAt: null };
  const startMs = Date.parse(keyword.activated_at || keyword.created_at);
  const expMs = Date.parse(keyword.expires_at);
  const hours = !Number.isNaN(startMs) && !Number.isNaN(expMs) && expMs > startMs ? Math.max(1, Math.round((expMs - startMs) / HOUR_MS)) : null;
  const ttl = hours ? formatTtlHours(hours) : 'Custom';
  return { ttl, remaining: keyword.is_active ? formatRemaining(keyword.expires_at, now) : '—', expiresAt: keyword.expires_at };
}

/**
 * Format how much time remains before an archived record is permanently deleted.
 * @param archivedAtIso ISO timestamp when the record entered the archive.
 * @param retentionDays Configured retention in days (0 means never auto-delete).
 * @param now Reference clock.
 * @returns Label such as `Deletes in 5d 4h`, `Pending delete`, or `Kept indefinitely`.
 */
export function archiveRetentionRemaining(archivedAtIso: string | null | undefined, retentionDays: number, now: Date = new Date()): string {
  if (retentionDays <= 0) return 'Kept indefinitely';
  if (!archivedAtIso) return '—';
  const startMs = Date.parse(archivedAtIso);
  if (Number.isNaN(startMs)) return '—';
  const deleteAt = new Date(startMs + retentionDays * DAY_MS).toISOString();
  const rem = formatRemaining(deleteAt, now);
  return rem === 'Expired' ? 'Pending delete' : `Deletes in ${rem.replace(/ left$/, '')}`;
}

/**
 * Summarize what the expiry sweep recorded on a keyword.
 *
 * @param keyword Keyword with optional lifecycle fields.
 * @returns Short lines: why it stopped or is flagged, and for topic keywords the crawl statistics.
 */
export function keywordLifecycleLines(keyword: Keyword): string[] {
  const lines: string[] = [];
  if (!keyword.is_active && keyword.disabled_reason) lines.push(`Stopped: ${stopReasonNames[keyword.disabled_reason]}`);
  if (keyword.is_active && keyword.flagged_reason) lines.push(`Flagged: ${stopReasonNames[keyword.flagged_reason]}`);
  if (keyword.origin.type === 'TOPIC' && (keyword.items_into_topic || keyword.empty_crawls)) {
    lines.push(`${keyword.items_into_topic ?? 0} items into topic · ${keyword.empty_crawls ?? 0} empty crawls in a row`);
  }
  return lines;
}

/** Lifecycle notes under a keyword's status badge: stop or flag reason, crawl statistics and last hit. */
export function KeywordLifecycle({ keyword }: { keyword: Keyword }) {
  const t = useT(), lines = keywordLifecycleLines(keyword);
  return <>
    {lines.map(line => <small className="block muted" key={line}>{line}</small>)}
    {keyword.last_hit_at && <small className="block muted">{t('Last hit')} <Time value={keyword.last_hit_at}/></small>}
  </>;
}
