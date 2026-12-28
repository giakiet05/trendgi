import { ExternalLink } from 'lucide-react';
import { Link } from 'react-router';
import { RecordCard } from '../../components/records';
import { Empty, SourceBadge } from '../../components/ui';
import type { Item } from '../../data/contracts';
import { date, excerpt, itemTitle, number, safeLink } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Engagement figures that were actually observed; RSS posts usually have none. */
function observedMetrics(item: Item): [string, number][] {
  const metrics = item.observations.at(-1)?.metrics;
  if (!metrics) return [];
  const entries: [string, number | null][] = [['Views', metrics.views], ['Likes', metrics.likes], ['Comments', metrics.comments]];
  return entries.filter((entry): entry is [string, number] => entry[1] != null);
}

/** Items of the given IDs, in that order; missing ones are left out. */
export function itemsOf(items: Item[], ids: string[]): Item[] {
  return ids.map(id => items.find(item => item.id === id)).filter((item): item is Item => Boolean(item));
}

/**
 * Show posts as cards with their opening text, author and only the metrics that were observed.
 * @param titles Titles to show instead of the post's own, per item ID.
 */
export function EvidenceCards({ items, empty = 'No posts available', titles }: { items: Item[]; empty?: string; titles?: Record<string, string> }) {
  const t = useT();
  if (!items.length) return <Empty title={empty} description="The snapshot contains no posts for this selection."/>;
  return <div className="evidence-grid">{items.map(item => {
    const metrics = observedMetrics(item), link = safeLink(item.url);
    return <RecordCard className="evidence-card" key={item.id} to={`/admin/items/${item.id}`}>
      <div className="flex-between"><SourceBadge source={item.source}/><span className="muted text-xs">{date(item.published_at ?? item.collected_at)}</span></div>
      <Link className="evidence-title" to={`/admin/items/${item.id}`}>{titles?.[item.id] || (item.title?.trim() ? itemTitle(item) : excerpt(item.text, 180) || itemTitle(item))}</Link>
      {item.title && item.text && <p className="clamp-3">{item.text}</p>}
      <div className="evidence-author">{item.author}</div>
      {metrics.length > 0 && <div className="evidence-metrics">{metrics.map(([label, value]) => <span key={label}>{t(label)} <strong>{number(value)}</strong></span>)}</div>}
      {link && <a className="evidence-link" href={link} target="_blank" rel="noreferrer">{t('Open original')} <ExternalLink size={12}/></a>}
    </RecordCard>;
  })}</div>;
}
