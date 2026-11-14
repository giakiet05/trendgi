import { ExternalLink } from 'lucide-react';
import { Link } from 'react-router';
import { RecordCard } from '../../components/records';
import { Empty, SourceBadge } from '../../components/ui';
import type { Item, Topic, TopicKeyword } from '../../data/contracts';
import { date, excerpt, itemTitle, number, safeLink } from '../../lib/format';

/** Total posts per day of a topic, oldest first, for sparklines. */
export function dailyTotals(topic: Topic): number[] {
  return topic.daily.map(entry => Object.values(entry.counts).reduce((sum, value) => sum + (value ?? 0), 0));
}

/** Topic keywords as chips, strongest first; the topic name already repeats the top terms. */
export function KeywordChips({ keywords, limit = 6 }: { keywords: TopicKeyword[]; limit?: number }) {
  if (!keywords.length) return null;
  return <div className="keyword-chips">{keywords.slice(0, limit).map(keyword => <span className="chip" key={keyword.term}>{keyword.term}</span>)}</div>;
}

/** Keywords with a bar proportional to their c-TF-IDF weight relative to the strongest term. */
export function KeywordWeights({ keywords }: { keywords: TopicKeyword[] }) {
  if (!keywords.length) return <Empty title="No keywords" description="This topic has no stored keywords."/>;
  const max = Math.max(...keywords.map(keyword => keyword.weight), Number.EPSILON);
  return <ul className="keyword-weights">{keywords.map(keyword => <li key={keyword.term}>
    <span>{keyword.term}</span>
    <div className="bar-track"><span style={{ width: `${Math.max(4, (keyword.weight / max) * 100)}%` }}/></div>
  </li>)}</ul>;
}

/** Engagement figures that were actually observed; RSS posts usually have none. */
function observedMetrics(item: Item): [string, number][] {
  const metrics = item.observations.at(-1)?.metrics;
  if (!metrics) return [];
  const entries: [string, number | null][] = [['Views', metrics.views], ['Likes', metrics.likes], ['Comments', metrics.comments]];
  return entries.filter((entry): entry is [string, number] => entry[1] != null);
}

/** Show posts as cards with their opening text, author and only the metrics that were observed. */
export function EvidenceCards({ items, empty = 'No posts available' }: { items: Item[]; empty?: string }) {
  if (!items.length) return <Empty title={empty} description="The snapshot contains no posts for this selection."/>;
  return <div className="evidence-grid">{items.map(item => {
    const metrics = observedMetrics(item), link = safeLink(item.url);
    return <RecordCard className="evidence-card" key={item.id} to={`/user/items/${item.id}`}>
      <div className="flex-between"><SourceBadge source={item.source}/><span className="muted text-xs">{date(item.published_at ?? item.collected_at)}</span></div>
      <Link className="evidence-title" to={`/user/items/${item.id}`}>{item.title?.trim() ? itemTitle(item) : excerpt(item.text, 180) || itemTitle(item)}</Link>
      {item.title && item.text && <p className="clamp-3">{item.text}</p>}
      <div className="evidence-author">{item.author}</div>
      {metrics.length > 0 && <div className="evidence-metrics">{metrics.map(([label, value]) => <span key={label}>{label} <strong>{number(value)}</strong></span>)}</div>}
      {link && <a className="evidence-link" href={link} target="_blank" rel="noreferrer">Open original <ExternalLink size={12}/></a>}
    </RecordCard>;
  })}</div>;
}
