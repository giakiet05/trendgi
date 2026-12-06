import type { ReactNode } from 'react';
import { ExternalLink } from 'lucide-react';
import { Link } from 'react-router';
import { RecordCard } from '../../components/records';
import { Badge, Empty, Panel, SourceBadge } from '../../components/ui';
import type { Item, Topic, TopicAnalysis, TopicDetection, TopicKeyword, TopicStatus, TopicTab, Trend, TrendAnalysis } from '../../data/contracts';
import { date, excerpt, itemTitle, number, percent, safeLink } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Readable topic title: the LLM name when the topic has been analyzed, otherwise its top keywords. */
export function topicTitle(topic: Pick<Topic, 'name' | 'analysis'> & { name_override?: string | null }): string { return topic.name_override || topic.analysis?.name || topic.name; }

/**
 * Derive the LLM-only category bucket of a topic (ignoring any human override).
 * @param topic Topic containing optional `analysis`.
 * @returns `NOISE` for flagged, commercial or chit-chat clusters; `EVENT` or `GENERAL`; or `UNANALYZED`.
 */
export function llmTopicCategory(topic: Pick<Topic, 'analysis'>): TopicTab {
  const analysis = topic.analysis;
  if (!analysis) return 'UNANALYZED';
  if (analysis.flagged || analysis.scope === 'NOISE' || analysis.scope === 'COMMERCIAL' || analysis.scope === 'CHITCHAT') return 'NOISE';
  if (analysis.scope === 'GENERAL') return 'GENERAL';
  if (analysis.scope === 'EVENT') return 'EVENT';
  return 'UNANALYZED';
}

/**
 * Effective display bucket of a topic: human review override takes precedence over the LLM classification.
 * @param topic Topic with optional `analysis` and `category_override`.
 * @returns `EVENT`, `GENERAL`, `NOISE`, or `UNANALYZED`.
 */
export function topicCategory(topic: Pick<Topic, 'analysis' | 'category_override'>): TopicTab {
  return topic.category_override?.value ?? llmTopicCategory(topic);
}

/**
 * Plain-language reason a topic sits in the Noise tab.
 * @param topic Topic in the Noise bucket.
 * @returns Concise reason badge text.
 */
export function noiseReason(topic: Pick<Topic, 'analysis' | 'category_override'>): string {
  if (topic.category_override?.value === 'NOISE') return 'Marked as noise';
  if (topic.analysis?.scope === 'NOISE') return 'Noise';
  if (topic.analysis?.scope === 'COMMERCIAL') return 'Commercial / ad';
  if (topic.analysis?.scope === 'CHITCHAT') return 'Chit-chat';
  if (topic.analysis?.flagged || topic.analysis?.coherence === 'INCOHERENT') return 'Incoherent cluster';
  return 'Noise';
}

/** Cluster quality badge for a dedicated table column (Coherent, Mixed, Incoherent, or Not analyzed). */
export function QualityBadge({ analysis }: { analysis?: TopicAnalysis | null }) {
  const t = useT();
  if (!analysis?.coherence) return <span className="muted">{t('Not analyzed')}</span>;
  const value = analysis.flagged && analysis.coherence !== 'INCOHERENT' ? 'INCOHERENT' : analysis.coherence;
  return <span title={coherenceOdds(analysis)}><Badge value={value}/></span>;
}

/**
 * Readable trend title. A trend is named by its topic (plan v0.9.1 3.17): a user's topic rename wins, then an older
 * user-written trend title, then the stored name of the trend, then its topic's LLM name, then the raw trend title.
 * @param trend Trend episode being rendered.
 * @param topic Optional parent topic of the trend.
 * @returns Display title for headings, tables, and filters.
 */
export function trendTitle(trend: Pick<Trend, 'title' | 'analysis'> & { title_override?: string | null }, topic?: Pick<Topic, 'name' | 'analysis'> & { name_override?: string | null }): string {
  // User-written names win over the LLM, which never overwrites them (v0.5 round 4).
  return topic?.name_override || trend.title_override || trend.analysis?.title || topic?.analysis?.name || trend.title;
}

/**
 * Format risk classification probabilities into one readable line for the trend analysis panel.
 * @param analysis Trend analysis payload containing logprob-derived risk probabilities.
 * @returns One-line probability summary, or an empty string when no probabilities were recorded.
 */
export function riskOdds(analysis: Pick<TrendAnalysis, 'risk_probabilities'>): string {
  const p = analysis.risk_probabilities;
  if (!p || !Object.keys(p).length) return '';
  return `Low ${percent(p.LOW ?? null)} · medium ${percent(p.MEDIUM ?? null)} · high ${percent(p.HIGH ?? null)}`;
}

/**
 * Format story alignment probabilities into one readable line for tooltips and the trend analysis panel.
 * @param analysis Trend analysis payload containing logprob-derived on_story probabilities.
 * @returns One-line probability summary, or an empty string when no probabilities were recorded.
 */
export function onStoryOdds(analysis: Pick<TrendAnalysis, 'on_story_probabilities'>): string {
  const p = analysis.on_story_probabilities;
  if (!p || !Object.keys(p).length) return '';
  return `On story ${percent(p.ON_STORY ?? null)} · drifted ${percent(p.DRIFTED ?? null)} · absorbed ${percent(p.ABSORBED ?? null)}`;
}

/**
 * Warn when a trend's evidence drifted away from or was absorbed out of its locked story (ADR-0039);
 * on-story or unjudged trends stay silent to avoid visual noise.
 * @param analysis Trend analysis payload containing the on_story verdict and probabilities.
 */
export function OnStoryBadge({ analysis }: { analysis?: Pick<TrendAnalysis, 'on_story' | 'on_story_probabilities'> | null }) {
  if (!analysis?.on_story || analysis.on_story === 'ON_STORY') return null;
  const odds = onStoryOdds(analysis);
  return <span className="on-story-badge" title={odds || undefined}><Badge value={analysis.on_story}/></span>;
}

/** Coherence probabilities in one line, for tooltips and the analysis panel. */
export function coherenceOdds(analysis: TopicAnalysis): string {
  const p = analysis.coherence_probabilities;
  return `Coherent ${percent(p.COHERENT ?? null)} · mixed ${percent(p.MIXED ?? null)} · incoherent ${percent(p.INCOHERENT ?? null)}`;
}

/** Warn about clusters the LLM judged mixed or flagged as incoherent; coherent or unanalyzed topics show nothing. */
export function CoherenceBadge({ analysis }: { analysis?: TopicAnalysis | null }) {
  if (!analysis) return null;
  const value = analysis.flagged ? 'INCOHERENT' : analysis.coherence === 'MIXED' ? 'MIXED' : null;
  return value ? <span className="coherence-badge" title={coherenceOdds(analysis)}><Badge value={value}/></span> : null;
}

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
  const t = useT();
  if (!items.length) return <Empty title={empty} description="The snapshot contains no posts for this selection."/>;
  return <div className="evidence-grid">{items.map(item => {
    const metrics = observedMetrics(item), link = safeLink(item.url);
    return <RecordCard className="evidence-card" key={item.id} to={`/admin/items/${item.id}`}>
      <div className="flex-between"><SourceBadge source={item.source}/><span className="muted text-xs">{date(item.published_at ?? item.collected_at)}</span></div>
      <Link className="evidence-title" to={`/admin/items/${item.id}`}>{item.title?.trim() ? itemTitle(item) : excerpt(item.text, 180) || itemTitle(item)}</Link>
      {item.title && item.text && <p className="clamp-3">{item.text}</p>}
      <div className="evidence-author">{item.author}</div>
      {metrics.length > 0 && <div className="evidence-metrics">{metrics.map(([label, value]) => <span key={label}>{t(label)} <strong>{number(value)}</strong></span>)}</div>}
      {link && <a className="evidence-link" href={link} target="_blank" rel="noreferrer">{t('Open original')} <ExternalLink size={12}/></a>}
    </RecordCard>;
  })}</div>;
}

/** Plain-language meaning of detection decisions and reason codes (docs/v0.3.0-plan.md sections 3.5, 3.9). */
export const detectionLabels: Record<TopicDetection['decision'], string> = { TRUE: 'Unusual attention', FALSE: 'Usual activity', UNKNOWN: 'Not enough history' };
export const detectionReasons: Record<string, string> = {
  ABOVE_THRESHOLD: 'Posts are far above the usual level for this time of day.',
  BELOW_THRESHOLD: 'Posts stay within the usual level for this time of day.',
  TOO_FEW_ITEMS: 'Too few posts in the window to call it a trend.',
  TOO_FEW_CHANNELS: 'Too few independent channels post about it.',
  CHANNELS_UNKNOWN: 'Authors of some posts are unknown, so the channel count is undecided.',
  FLAGGED_INCOHERENT: 'The topic mixes unrelated posts (flagged by the LLM), so it is not opened as a trend.',
  GENERAL_SCOPE: 'The topic is an ongoing general subject, not a specific event, so it is not opened as a trend.',
  BELOW_GENERAL_THRESHOLD: 'Posts are above the usual level, but not enough for an ongoing general subject.',
  BASELINE_UNOBSERVED: 'No posts were collected in one or more of the earlier baseline windows.',
  BASELINE_THIN: 'Too few total posts were collected in one of the earlier windows to form a reliable baseline.',
  COLLECTION_GAP: 'Nothing was collected in one of the earlier windows.',
};
export const gateNames: Record<string, string> = { coverage: 'History', volume: 'Posts', channels: 'Channels', coherent: 'Coherent', scope: 'Event scope' };

/** Format a Poisson z-score or expected baseline count to one decimal place, preserving missing values. */
export function formatDecimal(value: number | null | undefined): string {
  return value == null ? '—' : number(Math.round(value * 10) / 10);
}

/**
 * Shared trend detection panel used by both Topic Detail and Trend Detail pages.
 * @param detection v0.3 seasonal baseline detection result, or null for pre-v0.3 observations.
 * @param checkedAt ISO timestamp of the latest observation.
 * @param fallback Pre-v0.3 display values when detection is absent.
 * @param footer Optional trailing block (e.g., related topic link on Trend Detail).
 */
export function DetectionPanel({ detection, checkedAt, fallback, footer }: {
  detection?: TopicDetection | null;
  checkedAt?: string;
  fallback?: { status?: TopicStatus; items?: number; note?: string };
  footer?: ReactNode;
}) {
  const t = useT();
  if (!checkedAt) {
    return <Panel title="Trend screening"><Empty title="Not screened yet" description="No trend evaluation has been recorded yet."/>{footer}</Panel>;
  }
  if (!detection) {
    return <Panel title="Trend screening" description={t('Checked {time} · recorded before v0.3 detection', { time: date(checkedAt) })}>
      {fallback?.status && <div className="detail-pair"><span>{t('Result')}</span><Badge value={fallback.status}/></div>}
      <div className="detail-pair"><span>{t('Posts in the latest window')}</span><strong>{number(fallback?.items)}</strong></div>
      {fallback?.note && <p className="panel-note">{fallback.note}</p>}
      {footer}
    </Panel>;
  }
  const tone = detection.decision === 'TRUE' ? 'RISING' : detection.decision === 'FALSE' ? 'STABLE' : 'UNKNOWN';
  return <Panel title="Trend screening" description={t('Checked {time} · compared to this hour on earlier days', { time: date(checkedAt) })} action={<Badge value={tone}>{t(detectionLabels[detection.decision])}</Badge>}>
    <div className="detection-metrics">
      <div className="metric-tile"><span>{t('Posts (last {hours}h)', { hours: detection.window_hours })}</span><strong>{number(detection.items)}</strong></div>
      <div className="metric-tile"><span>{t('Usual for this hour')}</span><strong>{formatDecimal(detection.expected)}</strong></div>
      <div className={`metric-tile ${detection.decision === 'TRUE' ? 'highlight' : ''}`}><span>{t('Unusual activity (z)')}</span><strong>{formatDecimal(detection.z)}</strong></div>
      <div className="metric-tile"><span>{t('Independent channels')}</span><strong>{number(detection.channels)}</strong></div>
    </div>
    <div className="baseline-strip">
      <span>{t('Same window, 1–{days} days earlier', { days: detection.baseline_windows.length })}</span>
      <div className="baseline-values">{detection.baseline_windows.map((value, idx) => <span className="baseline-pill" key={idx}>{value == null ? t('insufficient data') : number(value)}</span>)}</div>
    </div>
    <div className="gate-row">{Object.entries(detection.gates).map(([gate, value]) => <Badge key={gate} value={value === 'TRUE' ? 'COMPLETED' : value === 'FALSE' ? 'FAILED' : 'UNKNOWN'}>{t(gateNames[gate] ?? gate)}</Badge>)}</div>
    {detection.reasons.length > 0 && <ul className="detection-reasons">{detection.reasons.map(reason => <li key={reason}>{t(detectionReasons[reason] ?? reason)}</li>)}</ul>}
    {footer}
  </Panel>;
}
