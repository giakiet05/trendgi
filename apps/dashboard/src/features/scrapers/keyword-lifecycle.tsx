import type { Keyword, KeywordStopReason } from '../../data/contracts';
import { Time } from '../../components/ui';

/** Readable names of the expiry sweep's stop reasons (ADR-0033). */
export const stopReasonNames: Record<KeywordStopReason, string> = {
  TTL: 'time to live reached', TOPIC_INACTIVE: 'topic no longer active', EMPTY_CRAWLS: 'recent crawls found nothing for its topic',
  REPLACED: 'replaced by a newer topic keyword', MANUAL: 'turned off by an admin',
};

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

/** Lifecycle notes under a keyword's status badge: stop or flag reason, crawl statistics, expiry and last hit. */
export function KeywordLifecycle({ keyword }: { keyword: Keyword }) {
  const lines = keywordLifecycleLines(keyword);
  return <>
    {lines.map(line => <small className="block muted" key={line}>{line}</small>)}
    {keyword.is_active && keyword.expires_at && <small className="block muted">Expires <Time value={keyword.expires_at}/></small>}
    {keyword.last_hit_at && <small className="block muted">Last hit <Time value={keyword.last_hit_at}/></small>}
  </>;
}
