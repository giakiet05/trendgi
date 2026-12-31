import { useState } from 'react';
import { Download, Eye, EyeOff } from 'lucide-react';
import { Link } from 'react-router';
import { useAnalyticsList, type AnalyticsListItem } from '../../data/analytics-queries';
import { analyticsExportUrl, hideTopicAction, trendLabelsCsvUrl, unhideTopicAction, useActiveNamespace, useAnalyticsAction } from '../../data/analytics-api';
import { Badge, Button, Empty, ErrorBox, Field, PageHeading, Pagination, Panel, QueryState, statusNames } from '../../components/ui';
import { RecordRow } from '../../components/records';
import { SourceMix, Sparkline } from '../../components/charts';
import { usePreferences } from '../../app/context';
import { useFilters } from '../../lib/hooks';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import type { TopicTab } from '../../data/contracts';
import { AnalyticsFilters, topicSortOptions, trendSortOptions, type SortOptions } from './filters';
import { DomainName } from './domains';
import { EngagementCell } from './engagement';
import { hideReasons, ReasonModal, reasonName } from './manual-actions';

const pageSizes = [10, 25, 50, 100];

/** Supported page sizes are restored independently for each list, with session fallback on storage denial. */
export function usePageSize(collection: string) {
  const key = `thesis.dashboard.page-size.${collection}`;
  const [size, setSize] = useState(() => { try { const value = Number(localStorage.getItem(key)); return pageSizes.includes(value) ? value : 25; } catch { return 25; } });
  const [error, setError] = useState<string | null>(null);
  /** Persist a supported preference; failed storage does not prevent using the selected size. */
  function save(value: number) { if (!pageSizes.includes(value)) return; setSize(value); try { localStorage.setItem(key, String(value)); } catch { setError('Could not save preferences. Changes still apply for this session.'); } }
  return { size, save, error };
}

const topicTabs: readonly { value: TopicTab; label: string; hint: string }[] = [
  { value: 'ALL', label: 'All', hint: 'Every topic that is not hidden.' },
  { value: 'CONFIRMED', label: 'Confirmed', hint: 'Topics the LLM judged to be one story. Only these get a permanent name and a summary, and they open a trend as soon as they are big enough.' },
  { value: 'UNCONFIRMED', label: 'Unconfirmed', hint: 'Topics made while the LLM was off. They carry the title of a post and must also grow fast to open a trend.' },
  { value: 'HIDDEN', label: 'Hidden', hint: 'Topics a reviewer hid (spam, duplicates, out of scope). They stay stored with their history; Unhide returns one to the lists.' },
];

const topicStatusOptions: SortOptions = [['', 'All topics'], ['EMERGING', 'Trend: Emerging'], ['RISING', 'Trend: Rising'], ['FALLING', 'Trend: Falling'], ['NONE', 'Not trending']];
const trendStatusOptions: SortOptions = [['', 'Open trends'], ['EMERGING', 'Emerging'], ['RISING', 'Rising'], ['FALLING', 'Falling'], ['ENDED', 'Ended'], ['DISMISSED', 'Dismissed'], ['USER_DISMISSED', 'Dismissed by user'], ['ALL', 'All statuses']];

/** Days a trend is still called "just ended". */
const JUST_ENDED_MS = 3 * 24 * 60 * 60 * 1000;

/**
 * Text of a trend's status: an ended trend is "Just ended" for three days, then "Ended".
 * @param trend Status and end time of the trend.
 * @param now Current time in epoch milliseconds.
 */
export function trendStatusText(trend: { status?: string | null; ended_at?: string | null }, now = Date.now()): string {
  if (trend.status === 'ENDED' && trend.ended_at && now - Date.parse(trend.ended_at) <= JUST_ENDED_MS) return 'Just ended';
  return statusNames[trend.status ?? ''] ?? trend.status ?? 'Not available';
}

/** Status badge of a trend. @param trend Status and end time of the trend. */
export function TrendStatusBadge({ trend }: { trend: { status?: string | null; ended_at?: string | null } }) {
  const t = useT();
  return <Badge value={trend.status}>{t(trendStatusText(trend))}</Badge>;
}

/** Badge of a topic the review step took down or merged away. @param reason Why it was taken down. */
export function RemovedBadge({ reason }: { reason: string }) {
  const t = useT();
  return reason === 'DUPLICATE' ? <Badge value="MERGED">{t('Merged into another topic')}</Badge> : <Badge value="REMOVED">{t('Taken down')}</Badge>;
}

/** Posts of the last 24 hours with the change from the 24 hours before; the change is hidden when there were none before. */
function PostsDelta({ row }: { row: Pick<AnalyticsListItem, 'posts_24h' | 'previous_posts_24h'> }) {
  const t = useT(), change = row.previous_posts_24h > 0 ? Math.round((row.posts_24h / row.previous_posts_24h - 1) * 100) : null;
  return <><strong>{number(row.posts_24h)}</strong>{change !== null && change !== 0 && <small className="muted" title={t('{count} posts in the 24 hours before', { count: number(row.previous_posts_24h) })}> {change > 0 ? '+' : ''}{number(change)}%</small>}</>;
}

/** Hide (with a reason) or Unhide a topic from its row or its page. @param topic Topic fields the action needs. */
export function HideControl({ topic, variant = 'ghost' }: { topic: { id: string; name: string; hidden?: unknown }; variant?: 'ghost' | 'secondary' }) {
  const t = useT(), action = useAnalyticsAction(), [hiding, setHiding] = useState(false);
  if (topic.hidden) return <>
    <Button variant={variant} className="review-btn" busy={action.isPending} aria-label={`${t('Unhide')} ${topic.name}`} onClick={() => action.mutate(unhideTopicAction(topic.id))}><Eye size={13}/>{t('Unhide')}</Button>
    <ErrorBox error={action.error}/>
  </>;
  return <>
    <Button variant={variant} className="review-btn" aria-label={`${t('Hide')} ${topic.name}`} title={t('Hide this topic from every list')} onClick={() => { action.reset(); setHiding(true); }}><EyeOff size={13}/>{t('Hide')}</Button>
    {hiding && <ReasonModal title="Hide topic" description={`${topic.name}: ${t('moves to the Hidden tab, its open trend ends at the next run, and it can be unhidden later.')}`} reasons={hideReasons} confirmLabel="Hide topic"
      busy={action.isPending} error={action.error} onClose={() => setHiding(false)} onConfirm={(reason, note) => action.mutate(hideTopicAction(topic.id, { reason, note }), { onSuccess: () => setHiding(false) })}/>}
  </>;
}

/** Topic rows: domain, trend, activity, size and source mix. */
function TopicRows({ rows, review }: { rows: AnalyticsListItem[]; review: boolean }) {
  const t = useT();
  return <div className="table-wrap"><table><thead><tr>
    <th>{t('Topic')}</th><th>{t('Domain')}</th><th>{t('Trend')}</th><th className="numeric">{t('Posts (24h)')}</th><th className="numeric">{t('Posts')}</th><th>{t('Sources')}</th><th>{t('Daily posts')}</th>{review && <th>{t('Review')}</th>}
  </tr></thead><tbody>{rows.map(row => <RecordRow key={row.id} to={`/admin/topics/${row.id}`}>
    <td className="topic-cell"><Link className="record-title" to={`/admin/topics/${row.id}`}>{row.name}</Link>
      <div className="badge-row">{row.hidden && <span title={row.hidden.note || undefined}><Badge value="HIDDEN">{t(reasonName(row.hidden.reason))}</Badge></span>}{row.removed && <RemovedBadge reason={row.removed}/>}{row.archived && <span title={t('Made by the previous pipeline; kept for reading only.')}><Badge value="ARCHIVED">{t('Previous pipeline')}</Badge></span>}{row.stale_unanalyzed && <span title={t('No LLM analysis yet and absent from the latest completed run; its posts may have moved to another topic.')}><Badge value="DEGRADED">{t('Unanalyzed · stale')}</Badge></span>}{!row.confirmed && !row.archived && <small className="muted">{t('Not confirmed by the LLM')}</small>}</div></td>
    <td><DomainName domain={row.domain}/></td>
    <td>{row.open_trend_id ? <Link className="badge-link" to={`/admin/trends/${row.open_trend_id}`}><TrendStatusBadge trend={row}/></Link> : <span className="muted">—</span>}</td>
    <td className="numeric"><PostsDelta row={row}/></td>
    <td className="numeric">{number(row.size)}</td>
    <td className="mix-cell"><SourceMix counts={row.sources}/></td>
    <td><Sparkline values={row.sparkline ?? []} width={116}/></td>
    {review && <td className="review-cell" onClick={event => event.stopPropagation()}>{!row.removed && <HideControl topic={row}/>}</td>}
  </RecordRow>)}</tbody></table></div>;
}

/** What the score is made of (ADR-0058). */
const scoreHint = 'From 0 to 100 against the leading open trend: 50% posts in 24 hours, 25% interactions, 25% all posts.';

/** Trend rows ranked by the current sort: status, score, activity, peak, sources and life span. The score is left out when every row is closed. */
function TrendRows({ rows, offset, compact }: { rows: AnalyticsListItem[]; offset: number; compact: boolean }) {
  const t = useT(), scored = rows.some(row => row.score != null);
  return <div className="table-wrap"><table><thead><tr>
    <th className="trend-rank">#</th><th>{t('Trend')}</th>{!compact && <th>{t('Domain')}</th>}<th>{t('Status')}</th>{scored && <th className="numeric" title={t(scoreHint)}>{t('Score')}</th>}<th className="numeric">{t('Posts (24h)')}</th><th className="numeric">{t('Peak')}</th>{!compact && <th className="numeric">{t('Channels')}</th>}<th>{t('Sources')}</th>{!compact && <th className="numeric">{t('Engagement')}</th>}<th>{t('Opened')}</th><th>{t('Ended')}</th>
  </tr></thead><tbody>{rows.map((row, index) => <RecordRow key={row.id} to={`/admin/trends/${row.id}`}>
    <td className="trend-rank">{offset + index + 1}</td>
    <td className="topic-cell"><Link className="record-title" to={`/admin/trends/${row.id}`}>{row.name}</Link></td>
    {!compact && <td><DomainName domain={row.domain}/></td>}
    <td><div className="badge-row"><TrendStatusBadge trend={row}/>{row.label && <span title={row.label.note || undefined}><Badge value={row.label.value}/></span>}</div></td>
    {scored && <td className="numeric">{row.score != null ? <strong>{row.score.toFixed(1)}</strong> : '—'}</td>}
    <td className="numeric"><PostsDelta row={row}/></td>
    <td className="numeric">{number(row.peak_posts)}</td>
    {!compact && <td className="numeric">{number(row.channels_24h)}</td>}
    <td className="mix-cell"><SourceMix counts={row.sources}/></td>
    {!compact && <td className="numeric"><EngagementCell engagement={row.engagement}/></td>}
    <td className="muted nowrap">{date(row.started_at)}</td><td className="muted nowrap">{row.ended_at ? date(row.ended_at) : '—'}</td>
  </RecordRow>)}</tbody></table></div>;
}

/**
 * Table of list rows, the same in live and demo mode.
 * @param offset Rank of the first row minus one.
 * @param compact Leaves out secondary trend columns for panels.
 * @param review Whether topic rows offer Hide / Unhide.
 * @param empty Text shown without rows.
 */
export function AnalyticsRows({ collection, rows, offset = 0, compact = false, review = false, empty }: { collection: 'topics' | 'trends'; rows: AnalyticsListItem[]; offset?: number; compact?: boolean; review?: boolean; empty?: { title: string; description?: string } }) {
  if (!rows.length) return <Empty title={empty?.title ?? (collection === 'topics' ? 'No matching topics' : 'No matching trends')} description={empty?.description}/>;
  return collection === 'topics' ? <TopicRows rows={rows} review={review}/> : <TrendRows rows={rows} offset={offset} compact={compact}/>;
}

/** Browse topics or trends one page at a time; live lists are filtered, sorted and paginated by the database. */
export function AnalyticsListPage({ collection }: { collection: 'topics' | 'trends' }) {
  const t = useT(), { mode } = usePreferences(), filters = useFilters(), preference = usePageSize(collection), topics = collection === 'topics', namespace = useActiveNamespace();
  const params = new URLSearchParams(filters.params), requested = params.get('tab');
  const tab = topicTabs.find(entry => entry.value === requested) ?? topicTabs[0];
  if (topics) { params.set('tab', tab.value); if (!params.get('activity')) params.set('activity', 'ACTIVE'); } else params.delete('tab');
  const { data, query } = useAnalyticsList(collection, params, preference.size);
  const actions = mode === 'hybrid' && <div className="badge-row">
    <a className="button ghost" href={analyticsExportUrl(collection, params, 'csv', namespace)} download><Download size={14}/>{t('Export CSV')}</a>
    <a className="button ghost" href={analyticsExportUrl(collection, params, 'json', namespace)} download><Download size={14}/>{t('Export JSON')}</a>
    {!topics && <a className="button secondary" href={trendLabelsCsvUrl} download><Download size={14}/>{t('Export labels')}</a>}
  </div>;
  return <>
    <PageHeading title={topics ? 'Topics' : 'Trends'} description={topics ? 'Stories followed across runs. A topic keeps its name and identity for life; its posts and figures change.' : 'Topics that are hot right now. A topic that cools down and heats up again gets a new trend.'} action={actions || undefined}/>
    <Panel>
      {topics && <>
        <div className="topic-tabs" role="tablist" aria-label={t('Topic lists')}>{topicTabs.map(entry => <button key={entry.value} type="button" role="tab" aria-selected={tab === entry} className={`topic-tab ${tab === entry ? 'active' : ''}`} onClick={() => filters.set('tab', entry.value === 'ALL' ? '' : entry.value)}>
          <span>{t(entry.label)}</span><span className="tab-count">{number(data?.counts[entry.value] ?? 0)}</span></button>)}</div>
        <p className="tab-hint">{t(tab.hint)}</p>
      </>}
      <AnalyticsFilters {...filters} statusOptions={topics ? topicStatusOptions : trendStatusOptions} sortOptions={topics ? topicSortOptions : trendSortOptions} activity={topics} dates={!topics} labels={!topics} risk sentiment domain/>
      <Field label="Records per page"><select value={preference.size} onChange={event => { preference.save(Number(event.target.value)); filters.set('page', '1'); }}>{pageSizes.map(size => <option key={size} value={size}>{size}</option>)}</select></Field>
      {preference.error && <p role="alert">{t(preference.error)}</p>}
      {data ? <>
        <AnalyticsRows collection={collection} rows={data.items} offset={(data.page.number - 1) * data.page.size} review={topics}/>
        <Pagination page={data.page} onPage={page => filters.set('page', String(page))}/>
      </> : <QueryState query={query}>{null}</QueryState>}
    </Panel>
  </>;
}
