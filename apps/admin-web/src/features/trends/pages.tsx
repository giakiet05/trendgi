import { usePreferences } from '../../app/context';
import { RemoteAnalyticsList } from '../analytics/remote-list';
import { useAnalyticsDetail } from '../../data/analytics-queries';
import { LifecycleTimeline, SpreadPanel } from './dynamics';
import { StoryTimeline } from './story-timeline';
import { StoryDevelopment } from './development';
import { ArrowRight, Ban, Check, Download, RotateCcw, X } from 'lucide-react';
import { useState } from 'react';
import { RecordRow } from '../../components/records';
import { Link, useParams } from 'react-router';
import { dismissTrendAction, labelTrendAction, restoreTrendAction, trendLabelsCsvUrl, useAnalytics, useAnalyticsAction } from '../../data/analytics-api';
import { sources, type Item, type Topic, type Trend, type TrendAnalysis, type TrendLabelValue, type TrendStatus } from '../../data/contracts';
import { Badge, BackLink, Button, Empty, ErrorBox, PAGE_SIZE, PageHeading, Pagination, Panel, Stat, SourceBadge, pageMeta, QueryState, statusNames, toneOf } from '../../components/ui';
import { SourceChart, TimelineChart } from '../../components/charts';
import { date, inPeriod, number, pageNumber, searchKey } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { useFilters } from '../../lib/hooks';
import { AnalyticsFilters, trendSortOptions, type SortOptions } from '../analytics/filters';
import { DomainBadge, matchesDomain } from '../analytics/domains';
import { ActionHistory, dismissReasons, EditControls, ReasonModal, reasonName } from '../analytics/manual-actions';
import { DetectionPanel, EvidenceCards, formatDecimal, OnStoryBadge, onStoryOdds, riskOdds, topicTitle, trendTitle } from '../analytics/parts';
import { EngagementCell, EngagementPanel, TopCommentsPanel } from '../analytics/engagement';

export const trendStatuses: TrendStatus[] = ['CANDIDATE', 'RISING', 'STABLE', 'FALLING', 'ENDED', 'DISMISSED', 'ARCHIVED'];

/** Statuses of an episode that is still going on; the others are closed and only shown on request. */
export const openTrendStatuses: TrendStatus[] = ['CANDIDATE', 'RISING', 'STABLE', 'FALLING'];

/** Status filter value selecting trends a human dismissed (status DISMISSED with `dismissed_by: USER`). */
export const userDismissedFilter = 'USER_DISMISSED';

/** Status filter of the Trends tab: open episodes by default (CANDIDATE included, to see early signals), `ALL`, one status, or dismissed by a user. */
const trendStatusOptions: SortOptions = [['', 'Open trends'], ['ALL', 'All statuses'], ...trendStatuses.map(status => [status, statusNames[status]] as const), [userDismissedFilter, 'Dismissed by user']];

/**
 * Pick the open trend episode of a topic, the most recently updated one if several are open.
 * @param topicId Topic whose episodes are searched.
 * @param trends All trend episodes of the snapshot.
 * @returns The open episode, or undefined when the topic is not trending.
 */
export function openTrendOf(topicId: string, trends: Trend[]): Trend | undefined {
  return trends.filter(trend => trend.topic_id === topicId && openTrendStatuses.includes(trend.status)).sort((a, b) => b.updated_at.localeCompare(a.updated_at))[0];
}

/**
 * Current wave of a trend; trends written before lifecycle v2 have no `wave` and count as their first wave.
 * @param trend Trend episode to read.
 * @returns The wave number, at least 1.
 */
export function waveOf(trend: Pick<Trend, 'wave'>): number {
  return trend.wave && trend.wave > 1 ? trend.wave : 1;
}

/**
 * Format a share of collected documents as a percentage, keeping two decimals for shares under 1%.
 * @param value Share in [0, 1], or null/undefined when unknown.
 * @returns A percentage such as "3.4%" or "0.42%", or an em dash when unknown.
 */
export function shareText(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const percentValue = value * 100;
  return `${percentValue.toFixed(percentValue < 1 ? 2 : 1)}%`;
}

/** "Wave N" badge for a trend that heated up again after cooling down; renders nothing on a first wave. */
export function WaveBadge({ trend }: { trend: Pick<Trend, 'wave'> }) {
  const t = useT(), wave = waveOf(trend);
  return wave > 1 ? <Badge value="WAVE">{t('Wave {n}', { n: wave })}</Badge> : null;
}

/** Waves of a lifecycle v2 trend, oldest first: when each started, when it peaked and how high its 24h share got. */
export function WaveList({ trend }: { trend: Pick<Trend, 'waves' | 'wave'> }) {
  const t = useT(), waves = trend.waves ?? [];
  if (!waves.length) return <Empty title="No wave history" description="Trends tracked before lifecycle v2 have a single episode and no wave history."/>;
  return <div className="table-wrap"><table><thead><tr><th>{t('Wave')}</th><th>{t('Started')}</th><th>{t('Peak')}</th><th className="numeric">{t('Peak share (24h)')}</th></tr></thead><tbody>
    {waves.map(wave => <tr key={wave.wave}>
      <td>{t('Wave {n}', { n: wave.wave })}{wave.wave === waveOf(trend) && <small className="muted"> · {t('current')}</small>}</td>
      <td className="nowrap">{date(wave.started_at)}</td>
      <td className="nowrap">{wave.peak_at ? date(wave.peak_at) : <span className="muted">{t('Not peaked yet')}</span>}</td>
      <td className="numeric">{shareText(wave.peak_share)}</td>
    </tr>)}
  </tbody></table></div>;
}

/** Explains an empty trend list when nothing has been detected yet, as opposed to filters hiding results. */
export const noTrendsYet = 'A trend needs several evaluations over consecutive 6-hour windows. Until then every topic stays "Insufficient data" and no trend is created.';

/**
 * Filter only observed records; missing surprise values sort after real values (including negative z).
 * Without a `status` param only open episodes are kept; `status=ALL` keeps every lifecycle state and `status=USER_DISMISSED`
 * the trends a human dismissed. `label` keeps trends with that label (`NONE`: unlabelled). `domain` keeps trends whose
 * topic currently has that domain, or `UNCLASSIFIED` (plan v0.9.1 3.13: a trend shows its topic's current domain).
 */
export function filterTrends(trends: Trend[], items: Item[], params: URLSearchParams, topics?: Topic[]): Trend[] {
  const query = searchKey(params.get('q') || ''), status = params.get('status') || '', label = params.get('label') || '';
  const matchesStatus = (trend: Trend) => status === 'ALL' || (status === userDismissedFilter ? trend.dismissed_by === 'USER'
    : status ? trend.status === status : openTrendStatuses.includes(trend.status));
  const matchesLabel = (trend: Trend) => !label || (label === 'NONE' ? !trend.label : trend.label?.value === label);
  const topicById = topics ? new Map(topics.map(t => [t.id, t])) : undefined;
  const displayTitle = (trend: Trend) => trendTitle(trend, topicById?.get(trend.topic_id));
  const selected = trends.filter(trend => {
    const latest = trend.observations.at(-1);
    const haystack = [displayTitle(trend), trend.title, trend.analysis?.summary ?? ''].join(' ');
    return searchKey(haystack).includes(query) && matchesStatus(trend) && matchesLabel(trend) &&
      (!params.get('source') || hasSource(trend, items, params.get('source')!)) &&
      (!params.get('domain') || matchesDomain(topicById?.get(trend.topic_id), params.get('domain'))) &&
      (!params.get('risk') || (params.get('risk') === 'NONE' ? !trend.analysis : trend.analysis?.risk === params.get('risk'))) &&
      (!params.get('sentiment') || (params.get('sentiment') === 'NONE' ? !trend.analysis : sentimentOf(trend) === params.get('sentiment'))) &&
      inPeriod(latest?.at || trend.updated_at, params.get('from') || undefined, params.get('to') || undefined);
  });
  const surpriseOf = (trend: Trend) => trend.observations.at(-1)?.detection?.z ?? Number.NEGATIVE_INFINITY;
  const sort = params.get('sort') || '';
  return selected.sort((a, b) => sort === 'name' ? displayTitle(a).localeCompare(displayTitle(b), 'vi')
    : sort === 'surprise' ? surpriseOf(b) - surpriseOf(a) || a.id.localeCompare(b.id)
    : sort === 'updated' ? b.updated_at.localeCompare(a.updated_at)
    : compareTrendsTiered(a, b));
}

/** Lifecycle priority tier aligned with ADR-0053: STABLE/RISING > FALLING > CANDIDATE > closed. */
function statusRankTier(status: TrendStatus): number {
  if (status === 'STABLE' || status === 'RISING') return 3;
  if (status === 'FALLING') return 2;
  if (status === 'CANDIDATE') return 1;
  return 0;
}

/**
 * Transparent tiered trend ranking (ADR-0053): lifecycle stage -> multi-platform coverage (>= 2 sources)
 * -> episode post volume -> total interactions -> most recently updated -> ID.
 *
 * @param a First trend.
 * @param b Second trend.
 * @returns Negative when a ranks ahead of b.
 */
export function compareTrendsTiered(a: Trend, b: Trend): number {
  const tierDiff = statusRankTier(b.status) - statusRankTier(a.status);
  if (tierDiff !== 0) return tierDiff;
  const actA = trendActivity(a), actB = trendActivity(b);
  const srcA = Object.values(actA.sources).filter(v => (v ?? 0) > 0).length;
  const srcB = Object.values(actB.sources).filter(v => (v ?? 0) > 0).length;
  const multiDiff = (srcB >= 2 ? 1 : 0) - (srcA >= 2 ? 1 : 0);
  if (multiDiff !== 0) return multiDiff;
  const itemDiff = (actB.items ?? 0) - (actA.items ?? 0);
  if (itemDiff !== 0) return itemDiff;
  const engDiff = (b.engagement?.interactions_total ?? 0) - (a.engagement?.interactions_total ?? 0);
  if (engDiff !== 0) return engDiff;
  return b.updated_at.localeCompare(a.updated_at) || a.id.localeCompare(b.id);
}

/**
 * Return a trend's winning sentiment: the stored choice, else the largest probability.
 * @param trend Trend to read.
 * @returns POSITIVE, NEUTRAL or NEGATIVE; null without an analysis.
 */
export function sentimentOf(trend: Trend): 'POSITIVE' | 'NEUTRAL' | 'NEGATIVE' | null {
  if (trend.analysis?.sentiment_choice) return trend.analysis.sentiment_choice;
  const breakdown = trend.analysis?.sentiment;
  if (!breakdown) return null;
  const [name] = (Object.entries(breakdown) as [string, number][]).sort((a, b) => b[1] - a[1])[0];
  return name.toUpperCase() as 'POSITIVE' | 'NEUTRAL' | 'NEGATIVE';
}

/**
 * Posts and platform counts of a trend for lists: the whole episode, else the latest window on trends evaluated before
 * episode counts existed.
 * @param trend Trend to read.
 * @returns Post count (null when unknown) and posts per platform.
 */
export function trendActivity(trend: Trend): { items: number | null; sources: Partial<Record<Item['source'], number>> } {
  if (trend.episode) return { items: trend.episode.items, sources: trend.episode.sources };
  const latest = trend.observations.at(-1);
  return { items: latest?.items ?? null, sources: latest?.sources || {} };
}

/**
 * Tell whether a trend has posts from a platform: the episode's platform counts, else its evidence items.
 * @param trend Trend to read.
 * @param items Evidence items of the snapshot.
 * @param source Platform.
 */
export function hasSource(trend: Trend, items: Item[], source: string): boolean {
  const counts = trendActivity(trend).sources;
  if (counts && Object.keys(counts).length) return (counts[source as Item['source']] ?? 0) > 0;
  return items.some(item => trend.evidence_ids.includes(item.id) && item.source === source);
}

/** Badge of a trend's human label; nothing when unlabelled. @param trend Trend to read. */
export function LabelBadge({ trend }: { trend: Pick<Trend, 'label'> }) {
  return trend.label ? <span title={trend.label.note || undefined}><Badge value={trend.label.value}/></span> : null;
}

/** Sum posts over the latest 24 hours from a trend's spread dynamics windows. */
function trendItems24h(trend: Trend): number | null {
  const windows = trend.dynamics?.windows;
  if (!windows?.length) return null;
  const wh = trend.dynamics?.window_hours || 6;
  const count = Math.max(1, Math.floor(24 / wh));
  return windows.slice(-count).reduce((sum, w) => sum + w.posts, 0);
}

/**
 * Return the cumulative post count of a trend so "Total posts" never falls below the 24h count
 * or the topic's dynamics total (mirrors publication/service.go totalTopicItems).
 * @param trend Trend to read.
 * @param items24h Computed 24-hour post count, or null.
 * @returns Cumulative post count, or null when unknown.
 */
export function trendTotalItems(trend: Trend, items24h: number | null): number | null {
  const candidates = [trendActivity(trend).items, trend.dynamics?.posts ?? null, items24h]
    .filter((value): value is number => value != null && Number.isFinite(value));
  return candidates.length ? Math.max(...candidates) : null;
}

/**
 * Present a ranked collection with its status, engagement, supporting sources, 24h posts, and total episode posts.
 * A trend is named by its topic (plan v0.9.1 3.18), so there is no separate topic column; the topic's domain has its
 * own column, and the latest development is left for the detail page to keep the list easy to scan.
 * @param topics When given, resolves the trend name from its topic and shows the topic's domain (when not compact).
 */
export function TrendTable({ trends, topics, compact = false, empty }: { trends: Trend[]; topics?: Topic[]; compact?: boolean; empty?: { title: string; description?: string } }) {
  const t = useT();
  if (!trends.length) return <Empty title={empty?.title ?? 'No matching trends'} description={empty?.description}/>;
  const showDomain = Boolean(topics) && !compact;
  return <div className="table-wrap"><table><thead><tr><th className="rank-cell">#</th><th>{t('Trend')}</th>{showDomain && <th>{t('Domain')}</th>}<th>{t('Status')}</th><th className="numeric" title={t('Total interactions (and views) across episode posts')}>{t('Engagement')}</th>{!compact && <th>{t('Sources')}</th>}<th className="numeric" title={t('Posts in the last 24 hours')}>{t('Posts (24h)')}</th><th className="numeric" title={t('Posts over the whole episode')}>{t('Total posts')}</th><th>{t('Updated')}</th></tr></thead><tbody>
    {trends.map((trend, index) => {
      const activity = trendActivity(trend), topic = topics?.find(tp => tp.id === trend.topic_id), items24h = trendItems24h(trend);
      return <RecordRow key={trend.id} to={`/admin/trends/${trend.id}`}>
        <td className="rank-cell">{String(index + 1).padStart(2, '0')}</td>
        <td className="topic-cell"><Link className="record-title" to={`/admin/trends/${trend.id}`}>{trendTitle(trend, topic)}</Link></td>
        {showDomain && <td>{topic ? <DomainBadge topic={topic}/> : <span className="muted">—</span>}</td>}
        <td><div className="badge-row"><Badge value={trend.status}/><WaveBadge trend={trend}/><OnStoryBadge analysis={trend.analysis}/><LabelBadge trend={trend}/></div></td>
        <td className="numeric"><EngagementCell engagement={trend.engagement}/></td>
        {!compact && <td><div className="source-stack">{Object.entries(activity.sources).filter(([, value]) => (value ?? 0) > 0).map(([source, value]) => <span key={source} title={`${number(value)} ${t('posts')}`}><SourceBadge source={source as Item['source']}/></span>)}</div></td>}
        <td className="numeric"><strong>{items24h == null ? '—' : number(items24h)}</strong></td>
        <td className="numeric">{number(trendTotalItems(trend, items24h))}</td>
        <td className="muted nowrap">{date(trend.updated_at)}</td>
      </RecordRow>;
    })}
  </tbody></table></div>;
}

/** Browse all lifecycle episodes with URL-backed search, filters, and pagination. */
function DemoTrendsPage() {
  const t = useT(), { data, query, live } = useAnalytics(), filters = useFilters();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const results = filterTrends(data.trends, data.items, filters.params, data.topics), page = pageNumber(filters.params.get('page'));
  const empty = data.trends.length ? undefined : { title: 'No trends yet', description: noTrendsYet };
  return <>
    <PageHeading title="Trends" description="Which topics are drawing attention right now, and at which stage. Ended, dismissed and archived episodes are under the Status filter."
      action={live ? <a className="button secondary" href={trendLabelsCsvUrl} download><Download size={15}/>{t('Export labels')}</a> : undefined}/>
    <Panel>
      <AnalyticsFilters {...filters} statusOptions={trendStatusOptions} risk sentiment labels domain sortOptions={trendSortOptions}/>
      <TrendTable trends={results.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)} topics={data.topics} empty={empty}/>
      <Pagination page={pageMeta(results.length, page)} onPage={value => filters.set('page', String(value))}/>
    </Panel>
  </>;
}

const labelChoices: { value: TrendLabelValue; text: string; icon: typeof Check }[] = [{ value: 'CONFIRMED', text: 'Confirm', icon: Check }, { value: 'FALSE_ALARM', text: 'False alarm', icon: X }];

/**
 * Human review of a trend: Confirm / False alarm label toggles (clicking the active one clears it), and Dismiss or,
 * for a trend a user dismissed, Restore with the dismissal reason.
 * @param trend Trend shown on the detail page.
 * @param topic The trend's topic, renamed by the rename control; without it the trend's own title is renamed.
 */
export function TrendReview({ trend, topic }: { trend: Trend; topic?: Topic }) {
  const t = useT();
  const label = useAnalyticsAction(), visibility = useAnalyticsAction(), [dismissing, setDismissing] = useState(false);
  const userDismissed = trend.dismissed_by === 'USER';
  return <Panel title="Review" description="Label the trend for evaluation, or dismiss it if it is not a real trend. Every action is kept in the history and can be undone.">
    <div className="detail-pair"><span>{t('Title and analysis')}</span><div className="badge-row"><EditControls collection="trends" id={trend.id} shown={trendTitle(trend, topic)} override={trend.title_override} requestedAt={trend.reanalyze_requested_at}
      renameTopic={topic ? { id: topic.id, override: topic.name_override } : undefined}/></div></div>
    <div className="detail-pair"><span>{t('Label')}</span><div className="badge-row" role="group" aria-label={t('Trend label')}>
      {labelChoices.map(({ value, text, icon: Icon }) => {
        const active = trend.label?.value === value;
        return <Button key={value} variant={active ? 'primary' : 'secondary'} aria-pressed={active} disabled={label.isPending}
          onClick={() => label.mutate(labelTrendAction(trend.id, active ? null : value))}><Icon size={14}/>{t(text)}</Button>;
      })}
      {trend.label && <small className="muted">{t('Labelled {time}', { time: date(trend.label.at) })}</small>}
    </div></div>
    <div className="detail-pair"><span>{t('Dismissal')}</span><div className="badge-row">
      {userDismissed ? <>
        <Badge value="DISMISSED">{t('Dismissed by user')} · {t(reasonName(trend.dismissal?.reason))}</Badge>
        {trend.dismissal?.note && <small className="muted">{trend.dismissal.note}</small>}
        <Button variant="secondary" busy={visibility.isPending} onClick={() => visibility.mutate(restoreTrendAction(trend.id))}><RotateCcw size={14}/>{t('Restore')}</Button>
      </> : trend.status === 'DISMISSED' ? <small className="muted">{t('Dismissed by the pipeline')}</small>
        : <Button variant="danger" onClick={() => setDismissing(true)}><Ban size={14}/>{t('Dismiss')}</Button>}
    </div></div>
    {!dismissing && Boolean(label.error || visibility.error) && <ErrorBox error={label.error || visibility.error}/>}
    {dismissing && <ReasonModal title="Dismiss trend" description="The trend moves to Dismissed and keeps its current status for Restore." reasons={dismissReasons}
      confirmLabel="Dismiss trend" busy={visibility.isPending} error={visibility.error} onClose={() => setDismissing(false)}
      onConfirm={(reason, note) => visibility.mutate(dismissTrendAction(trend.id, { reason, note }), { onSuccess: () => setDismissing(false) })}/>}
  </Panel>;
}

/** Inspect a complete episode using the real v0.3 detection signals (z, posts vs usual, channels/sources). */
/**
 * What the topic was when the trend opened, next to what it is now (plan v0.7 T3). Topics change name and
 * scope as their posts change, so a trend can sit on a topic that no longer describes it.
 *
 * @param trend Trend shown.
 * @param topic Its topic now, if loaded.
 */
export function TopicAtOpenNote({ trend, topic }: { trend: Trend; topic?: Topic }) {
  const t = useT();
  const opened = trend.topic_at_open;
  if (!opened) return null;
  const now = topic?.category_override?.value ?? topic?.analysis?.scope ?? null;
  const drifted = Boolean(opened.scope && now && opened.scope !== now);
  return <div className="topic-at-open">
    <small>{t('TOPIC WHEN THE TREND OPENED')}</small>
    <span>{opened.name ?? '—'}</span>
    <div className="badge-row">{opened.scope ? <Badge value={opened.scope}/> : <span className="muted">{t('Not analyzed yet')}</span>}{drifted && <><span className="muted">{t('now')}</span><Badge value={now ?? undefined}/></>}</div>
    {drifted && <p className="panel-note">{t('The topic changed after this trend opened, so its current name and summary may describe something else.')}</p>}
  </div>;
}

const stanceHeadings: Record<string, string> = {
  RIDE: 'Recommended to ride this trend',
  CAUTIOUS: 'Proceed with caution',
  AVOID: 'Avoid for brand safety',
  MONITOR: 'Routine monitoring',
  WATCH: 'Watch closely',
  INTERVENE: 'Early warning / intervention needed',
};

export function SuggestedActionsSection({ analysis }: { analysis: TrendAnalysis }) {
  const [tab, setTab] = useState<'marketing' | 'social_management'>('marketing'), t = useT();
  const guidance = analysis.guidance;
  const hasGuidance = Boolean(guidance && (guidance.marketing || guidance.social_management));
  if (!hasGuidance) {
    if (!analysis.recommendations.length) return null;
    return <><h3 className="section-label">{t('Suggested actions')}</h3><ul className="clean-list action-list">{analysis.recommendations.map(text => <li key={text}>{text}</li>)}</ul></>;
  }
  const active = tab === 'marketing' ? guidance?.marketing : guidance?.social_management;
  const stance = active?.stance ?? null;
  const tone = toneOf(stance);
  const confidence = stance && active?.probabilities ? active.probabilities[stance as keyof typeof active.probabilities] : undefined;
  return <div className="guidance-section">
    <h3 className="section-label">{t('Suggested actions')}</h3>
    <div className="step-tabs sub-tabs" role="tablist" aria-label="Suggested action audiences">
      <button type="button" role="tab" aria-selected={tab === 'marketing'} className={tab === 'marketing' ? 'selected' : ''} onClick={() => setTab('marketing')}>{t('Marketing')}</button>
      <button type="button" role="tab" aria-selected={tab === 'social_management'} className={tab === 'social_management' ? 'selected' : ''} onClick={() => setTab('social_management')}>{t('Social management')}</button>
    </div>
    {active ? <div className="guidance-box" role="tabpanel">
      {(stance || active.rationale) && <div className={`guidance-callout tone-${tone}`}>
        {stance && <div className="guidance-callout-head">
          <strong>{t(stanceHeadings[stance] ?? statusNames[stance] ?? stance)}</strong>
          {confidence != null && <small>{t('{pct}% confidence', { pct: Math.round(confidence * 100) })}</small>}
        </div>}
        {active.rationale && <p className="body-copy guidance-rationale">{active.rationale}</p>}
      </div>}
      {active.actions.length > 0 && <ul className="clean-list action-list">{active.actions.map(text => <li key={text}>{text}</li>)}</ul>}
    </div> : <p className="muted">{t('No guidance available for this audience.')}</p>}
  </div>;
}

export function TrendDetailPage() {
  const { id } = useParams(), { data, query } = useAnalyticsDetail('trends', id), t = useT();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const trend = data.trends.find(item => item.id === id);
  if (!trend) return <><BackLink to="/admin/trends">{t('Trends')}</BackLink><Empty title="Trend not found" description="The trend may have been archived, or it belonged to a demo dataset that was reset."/></>;
  const latest = trend.observations.at(-1), detection = latest?.detection, topic = data.topics.find(item => item.id === trend.topic_id);
  const activeSources = Object.values(latest?.sources || {}).filter(v => v > 0).length;
  const surpriseSeries = trend.observations.map(o => ({ at: o.at, z: o.detection?.z ?? null }));
  const analysis = trend.analysis, odds = analysis ? riskOdds(analysis) : '', storyOdds = analysis ? onStoryOdds(analysis) : '';
  const topicScope = topic?.category_override?.value ?? topic?.analysis?.scope ?? null;
  return <>
    <BackLink to="/admin/trends">{t('Trends')}</BackLink>
    <PageHeading title={trendTitle(trend, topic)} description={[t('Opened {time}', { time: date(trend.created_at) }), analysis ? t('Last analysis {time}', { time: date(analysis.generated_at) }) : null, t('Last observed {time} (UTC+7)', { time: date(trend.updated_at) })].filter(Boolean).join(' · ')} action={<div className="badge-row"><Badge value={trend.status}/>{topic && <DomainBadge topic={topic}/>}<WaveBadge trend={trend}/><OnStoryBadge analysis={analysis}/><LabelBadge trend={trend}/></div>}/>
    <div className="trend-topic-banner">
      <span className="trend-topic-label">{t('Topic')}</span>
      <Link to={`/admin/topics/${trend.topic_id}`} className="trend-topic-link"><span>{topic ? topicTitle(topic) : trend.topic_id}</span><ArrowRight size={14}/></Link>
      {topicScope && <Badge value={topicScope}/>}
    </div>
    <Panel title="Now" description="The latest development and summary of the trend.">
      {analysis ? <>
        {analysis.development && <p className="trend-now-headline">{analysis.development}</p>}
        {analysis.summary ? <p className="body-copy analysis-summary">{analysis.summary}</p> : <p className="muted">{t('The model returned no summary for this trend.')}</p>}
      </> : <Empty title="Analysis unavailable" description="The trend has not been analyzed yet."/>}
    </Panel>
    <StoryDevelopment trend={trend}/>
    <TrendReview trend={trend} topic={topic}/>
    <div className="stats-grid">
      <Stat label={t('Unusual activity')} value={formatDecimal(detection?.z)} detail={detection?.z == null ? 'Not enough history to compare' : 'How far above the usual level for this hour on earlier days (z-score)'}/>
      <Stat label={t('Posts in the last {hours}h', { hours: detection?.window_hours ?? 6 })} value={number(latest?.items)} note={detection?.expected != null ? t('Usual for this time: {value}', { value: formatDecimal(detection.expected) }) : undefined} detail={detection?.expected == null ? 'Not a total over the full history' : undefined}/>
      <Stat label={t('Spread')} value={detection ? t('{count} channels', { count: number(detection.channels) }) : `${activeSources} / ${sources.length}`} detail={t('{count} platforms in the latest window', { count: activeSources })}/>
      <Stat label={t('Risk level')} value={<Badge value={analysis?.risk}/>} detail={analysis ? t(analysis.risk ? 'From the analysis' : 'Risk undecided') : t('Not analyzed yet')}/>
    </div>
    <LifecycleTimeline trend={trend} topic={topic}/>
    <div className="two-col wide-left">
      <Panel title={t('Unusual activity across windows')} description={t('How far each window rose above its usual level (z-score); gaps are windows without enough baseline history.')}><TimelineChart data={surpriseSeries} series={[{ key: 'z', label: t('Unusual activity') }]}/></Panel>
      <Panel title={t('Source distribution')} description={t(trend.episode ? 'Posts over the whole episode' : 'Posts in the latest window')}><SourceChart counts={trendActivity(trend).sources}/><div className="panel-note">{t('Collection covers selected channels and keywords, not whole platforms.')}</div></Panel>
    </div>
    <EngagementPanel engagement={trend.engagement} items={data.items} scope="trend"/>
    <TopCommentsPanel comments={trend.top_comments}/>
    <div className="two-col wide-left">
      <Panel title={t('Analysis')} description={analysis ? `${analysis.model} · ${date(analysis.generated_at)}` : undefined}>{analysis ? <>
        {analysis.sentiment && <div className="sentiment-block">
          <div className="sentiment-bar">{Object.entries(analysis.sentiment).map(([key, value]) => <span key={key} className={key} style={{ width: `${value * 100}%` }}/>)}</div>
          <div className="sentiment-labels">
            <span><i className="dot positive"/>{t('Positive')} <strong>{number(Math.round(analysis.sentiment.positive * 100))}%</strong></span>
            <span><i className="dot neutral"/>{t('Neutral')} <strong>{number(Math.round(analysis.sentiment.neutral * 100))}%</strong></span>
            <span><i className="dot negative"/>{t('Negative')} <strong>{number(Math.round(analysis.sentiment.negative * 100))}%</strong></span>
          </div>
        </div>}
        {odds && <div className="detail-pair"><span>{t('Risk probabilities')}</span><span>{odds}</span></div>}
        {(analysis.on_story || storyOdds) && <div className="detail-pair"><span>{t('Story alignment')}</span><span className="badge-row">{analysis.on_story && <Badge value={analysis.on_story}/>}{storyOdds && <small className="muted">{storyOdds}</small>}</span></div>}
        {(analysis.entities?.length ?? 0) > 0 && <><h3 className="section-label">{t('Entities')}</h3><div className="keyword-chips">{(analysis.entities ?? []).map(entity => <span className="chip" key={entity}>{entity}</span>)}</div></>}
        <SuggestedActionsSection analysis={analysis}/>
      </> : <Empty title="Analysis unavailable" description="Sentiment and risk are not inferred when analysis is unavailable."/>}</Panel>
      <DetectionPanel detection={detection} checkedAt={latest?.at} fallback={latest ? { items: latest.items } : undefined} footer={<TopicAtOpenNote trend={trend} topic={topic}/>}/>
    </div>
    <StoryTimeline trendId={trend.id}/>
    <SpreadPanel dynamics={trend.dynamics}/>
    {(trend.waves?.length ?? 0) > 0 && <Panel title={t('Waves')} description={`Each time the topic heated up again within this trend. Current 24h share: ${shareText(trend.share_24h)}`}><WaveList trend={trend}/></Panel>}
    <Panel title={t('Evidence')} description={t('Posts selected as evidence for this episode.')}><EvidenceCards items={data.items.filter(item => trend.evidence_ids.includes(item.id))}/></Panel>
    <ActionHistory subjectId={trend.id}/>
    <Panel title={t('Other episodes of this topic')}><TrendTable trends={data.trends.filter(item => item.topic_id === trend.topic_id && item.id !== trend.id)} topics={topic ? [topic] : undefined} compact empty={{ title: 'No other episodes' }}/></Panel>
  </>;
}

/** Select the server-paginated live view while preserving isolated demo behavior. */
export function TrendsPage(){const {mode}=usePreferences();return mode==="hybrid"?<RemoteAnalyticsList collection="trends"/>:<DemoTrendsPage/>;}
