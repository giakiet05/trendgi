import { RecordRow } from '../../components/records';
import { Link, useParams } from 'react-router';
import { useAnalytics } from '../../data/analytics-api';
import { sources, type Item, type Topic, type Trend, type TrendStatus } from '../../data/contracts';
import { Badge, BackLink, Empty, PAGE_SIZE, PageHeading, Pagination, Panel, Stat, SourceBadge, pageMeta, QueryState, statusNames } from '../../components/ui';
import { SourceChart, TimelineChart } from '../../components/charts';
import { date, inPeriod, number, pageNumber, searchKey } from '../../lib/format';
import { useFilters } from '../../lib/hooks';
import { AnalyticsFilters, trendSortOptions, type SortOptions } from '../analytics/filters';
import { DetectionPanel, EvidenceCards, formatDecimal, topicTitle } from '../analytics/parts';

export const trendStatuses: TrendStatus[] = ['CANDIDATE', 'RISING', 'PEAKED', 'FALLING', 'ENDED', 'DISMISSED', 'ARCHIVED'];

/** Statuses of an episode that is still going on; the others are closed and only shown on request. */
export const openTrendStatuses: TrendStatus[] = ['CANDIDATE', 'RISING', 'PEAKED', 'FALLING'];

/** Status filter of the Trends tab: open episodes by default (CANDIDATE included, to see early signals), `ALL`, or one status. */
const trendStatusOptions: SortOptions = [['', 'Open trends'], ['ALL', 'All statuses'], ...trendStatuses.map(status => [status, statusNames[status]] as const)];

/**
 * Pick the open trend episode of a topic, the most recently updated one if several are open.
 * @param topicId Topic whose episodes are searched.
 * @param trends All trend episodes of the snapshot.
 * @returns The open episode, or undefined when the topic is not trending.
 */
export function openTrendOf(topicId: string, trends: Trend[]): Trend | undefined {
  return trends.filter(trend => trend.topic_id === topicId && openTrendStatuses.includes(trend.status)).sort((a, b) => b.updated_at.localeCompare(a.updated_at))[0];
}

/** Explains an empty trend list when nothing has been detected yet, as opposed to filters hiding results. */
export const noTrendsYet = 'A trend needs several evaluations over consecutive 6-hour windows. Until then every topic stays "Insufficient data" and no trend is created.';

/**
 * Filter only observed records; missing surprise values sort after real values (including negative z).
 * Without a `status` param only open episodes are kept; `status=ALL` keeps every lifecycle state.
 */
export function filterTrends(trends: Trend[], items: Item[], params: URLSearchParams): Trend[] {
  const query = searchKey(params.get('q') || ''), status = params.get('status') || '';
  const selected = trends.filter(trend => {
    const latest = trend.observations.at(-1);
    return searchKey(trend.title).includes(query) && (status === 'ALL' || (status ? trend.status === status : openTrendStatuses.includes(trend.status))) &&
      (!params.get('source') || items.some(item => trend.evidence_ids.includes(item.id) && item.source === params.get('source'))) &&
      (!params.get('risk') || (params.get('risk') === 'NONE' ? !trend.analysis : trend.analysis?.risk === params.get('risk'))) &&
      inPeriod(latest?.at || trend.updated_at, params.get('from') || undefined, params.get('to') || undefined);
  });
  const surpriseOf = (trend: Trend) => trend.observations.at(-1)?.detection?.z ?? Number.NEGATIVE_INFINITY;
  return selected.sort((a, b) => params.get('sort') === 'name' ? a.title.localeCompare(b.title, 'vi')
    : params.get('sort') === 'surprise' ? surpriseOf(b) - surpriseOf(a) || a.id.localeCompare(b.id)
    : b.updated_at.localeCompare(a.updated_at));
}

/**
 * Present a ranked collection with explicit surprise (z), posts vs usual baseline, and supporting sources.
 * @param topics When given, a Topic column links each episode back to its topic.
 */
export function TrendTable({ trends, topics, compact = false, empty }: { trends: Trend[]; topics?: Topic[]; compact?: boolean; empty?: { title: string; description?: string } }) {
  if (!trends.length) return <Empty title={empty?.title ?? 'No matching trends'} description={empty?.description}/>;
  return <div className="table-wrap"><table><thead><tr><th className="rank-cell">#</th><th>Trend</th>{topics && <th>Topic</th>}<th>Status</th><th className="numeric">Surprise (z)</th>{!compact && <th>Sources</th>}<th className="numeric">Posts / window</th><th>Updated</th></tr></thead><tbody>
    {trends.map((trend, index) => {
      const latest = trend.observations.at(-1), detection = latest?.detection, topic = topics?.find(t => t.id === trend.topic_id);
      return <RecordRow key={trend.id} to={`/user/trends/${trend.id}`}>
        <td className="rank-cell">{String(index + 1).padStart(2, '0')}</td>
        <td><Link className="record-title" to={`/user/trends/${trend.id}`}>{trend.title}</Link><small>{trend.analysis ? 'Analysis available' : 'Not analyzed yet'}</small></td>
        {topics && <td className="topic-link-cell">{topic ? <Link to={`/user/topics/${topic.id}`}>{topicTitle(topic)}</Link> : <span className="muted">Topic no longer listed</span>}</td>}
        <td><Badge value={trend.status}/></td>
        <td className="numeric"><span className="score">{formatDecimal(detection?.z)}</span></td>
        {!compact && <td><div className="source-stack">{Object.entries(latest?.sources || {}).filter(([, value]) => value > 0).map(([source]) => <SourceBadge key={source} source={source as Item['source']}/>)}</div></td>}
        <td className="numeric">{number(latest?.items)}{detection?.expected != null && <small className="muted"> vs {formatDecimal(detection.expected)}</small>}</td>
        <td className="muted nowrap">{date(trend.updated_at)}</td>
      </RecordRow>;
    })}
  </tbody></table></div>;
}

/** Browse all lifecycle episodes with URL-backed search, filters, and pagination. */
export function TrendsPage() {
  const { data, query } = useAnalytics(), filters = useFilters();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const results = filterTrends(data.trends, data.items, filters.params), page = pageNumber(filters.params.get('page'));
  const empty = data.trends.length ? undefined : { title: 'No trends yet', description: noTrendsYet };
  return <>
    <PageHeading title="Trends" description="Which topics are drawing attention right now, and at which stage. Ended, dismissed and archived episodes are under the Status filter."/>
    <Panel>
      <AnalyticsFilters {...filters} statusOptions={trendStatusOptions} risk sortOptions={trendSortOptions}/>
      <TrendTable trends={results.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)} topics={data.topics} empty={empty}/>
      <Pagination page={pageMeta(results.length, page)} onPage={value => filters.set('page', String(value))}/>
    </Panel>
  </>;
}

/** Inspect a complete episode using the real v0.3 detection signals (z, posts vs usual, channels/sources). */
export function TrendDetailPage() {
  const { id } = useParams(), { data, query } = useAnalytics();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const trend = data.trends.find(t => t.id === id);
  if (!trend) return <><BackLink to="/user/trends">Trends</BackLink><Empty title="Trend not found" description="The trend may have been archived, or it belonged to a demo dataset that was reset."/></>;
  const latest = trend.observations.at(-1), detection = latest?.detection, topic = data.topics.find(t => t.id === trend.topic_id);
  const activeSources = Object.values(latest?.sources || {}).filter(v => v > 0).length;
  const surpriseSeries = trend.observations.map(o => ({ at: o.at, z: o.detection?.z ?? null }));
  return <>
    <BackLink to="/user/trends">Trends</BackLink>
    <PageHeading title={trend.title} description={`Last observed ${date(trend.updated_at)} (UTC+7)`} action={<Badge value={trend.status}/>}/>
    <div className="stats-grid">
      <Stat label="Surprise (z-score)" value={formatDecimal(detection?.z)} detail={detection?.z == null ? 'Not enough history to compare' : 'Poisson z-score vs same hour on earlier days'}/>
      <Stat label={`Posts in the last ${detection?.window_hours ?? 6}h`} value={number(latest?.items)} note={detection?.expected != null ? `Usual for this time: ${formatDecimal(detection.expected)}` : undefined} detail={detection?.expected == null ? 'Not a total over the full history' : undefined}/>
      <Stat label="Spread" value={detection ? `${number(detection.channels)} channels` : `${activeSources} / ${sources.length} sources`} detail={`${activeSources} / ${sources.length} platforms in the latest window`}/>
      <Stat label="Risk level" value={<Badge value={trend.analysis?.risk}/>} detail={trend.analysis ? 'From the analysis' : 'Not analyzed yet'}/>
    </div>
    <div className="two-col wide-left">
      <Panel title="Surprise (z) across windows" description="Gaps are windows without enough baseline history."><TimelineChart data={surpriseSeries} series={[{ key: 'z', label: 'Surprise (z)' }]}/><div className="status-timeline">{trend.observations.map(o => <div key={o.at}><Badge value={o.status}/><small>{date(o.at)}</small></div>)}</div></Panel>
      <Panel title="Source distribution" description="Posts in the latest window"><SourceChart counts={latest?.sources || {}}/><div className="panel-note">Collection covers selected channels and keywords, not whole platforms.</div></Panel>
    </div>
    <div className="two-col">
      <Panel title="Summary and analysis" description={trend.analysis ? `${trend.analysis.model} · ${date(trend.analysis.generated_at)}` : undefined}>{trend.analysis ? <>
        <p className="body-copy">{trend.analysis.summary}</p>
        <div className="sentiment-bar">{Object.entries(trend.analysis.sentiment).map(([key, value]) => <span key={key} className={key} style={{ width: `${value * 100}%` }}/>)}</div>
        <div className="sentiment-labels"><span>Positive {number(trend.analysis.sentiment.positive * 100)}%</span><span>Neutral {number(trend.analysis.sentiment.neutral * 100)}%</span><span>Negative {number(trend.analysis.sentiment.negative * 100)}%</span></div>
        <h3 className="section-label">Suggested actions</h3><ul className="clean-list">{trend.analysis.recommendations.map(text => <li key={text}>{text}</li>)}</ul>
      </> : <Empty title="Analysis unavailable" description="Sentiment and risk are not inferred when analysis is unavailable."/>}</Panel>
      <DetectionPanel detection={detection} checkedAt={latest?.at} fallback={latest ? { items: latest.items } : undefined} footer={<div className="related-topic"><small>RELATED TOPIC</small><Link to={`/user/topics/${trend.topic_id}`}>{topic ? topicTitle(topic) : trend.topic_id}</Link></div>}/>
    </div>
    <Panel title="Evidence" description="Posts selected as evidence for this episode."><EvidenceCards items={data.items.filter(item => trend.evidence_ids.includes(item.id))}/></Panel>
    <Panel title="Other episodes of this topic"><TrendTable trends={data.trends.filter(t => t.topic_id === trend.topic_id && t.id !== trend.id)} compact empty={{ title: 'No other episodes' }}/></Panel>
  </>;
}
