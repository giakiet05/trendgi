import { RecordRow } from '../../components/records';
import { Link, useParams } from 'react-router';
import { useAnalytics } from '../../data/analytics-api';
import type { Item, Trend } from '../../data/contracts';
import { Badge, BackLink, Empty, PAGE_SIZE, PageHeading, Pagination, Panel, Stat, SourceBadge, pageMeta, QueryState } from '../../components/ui';
import { SourceChart, TimelineChart } from '../../components/charts';
import { date, inPeriod, number, pageNumber, searchKey } from '../../lib/format';
import { useFilters } from '../../lib/hooks';
import { AnalyticsFilters, trendSortOptions } from '../analytics/filters';
import { EvidenceCards, topicTitle } from '../analytics/parts';

export const trendStatuses = ['CANDIDATE', 'RISING', 'PEAKED', 'FALLING', 'ENDED', 'DISMISSED', 'ARCHIVED'];

/** Explains an empty trend list when nothing has been detected yet, as opposed to filters hiding results. */
export const noTrendsYet = 'A trend needs several evaluations over consecutive 6-hour windows. Until then every topic stays "Insufficient data" and no trend is created.';

/** Filter only observed records; missing scores sort after real zero scores. */
export function filterTrends(trends: Trend[], items: Item[], params: URLSearchParams): Trend[] {
  const query = searchKey(params.get('q') || '');
  const selected = trends.filter(trend => {
    const latest = trend.observations.at(-1);
    return searchKey(trend.title).includes(query) && (!params.get('status') || trend.status === params.get('status')) &&
      (!params.get('source') || items.some(item => trend.evidence_ids.includes(item.id) && item.source === params.get('source'))) &&
      (!params.get('risk') || (params.get('risk') === 'NONE' ? !trend.analysis : trend.analysis?.risk === params.get('risk'))) &&
      inPeriod(latest?.at || trend.updated_at, params.get('from') || undefined, params.get('to') || undefined);
  });
  return selected.sort((a, b) => params.get('sort') === 'name' ? a.title.localeCompare(b.title, 'vi') : params.get('sort') === 'score' ? (b.observations.at(-1)?.score ?? -1) - (a.observations.at(-1)?.score ?? -1) || a.id.localeCompare(b.id) : b.updated_at.localeCompare(a.updated_at));
}

/** Present a ranked collection with explicit score absence and supporting sources. */
export function TrendTable({ trends, compact = false, empty }: { trends: Trend[]; compact?: boolean; empty?: { title: string; description?: string } }) {
  if (!trends.length) return <Empty title={empty?.title ?? 'No matching trends'} description={empty?.description}/>;
  return <div className="table-wrap"><table><thead><tr><th className="rank-cell">#</th><th>Trend</th><th>Status</th><th>TrendScore</th>{!compact && <th>Sources</th>}<th className="numeric">Posts / window</th><th>Updated</th></tr></thead><tbody>
    {trends.map((trend, index) => {
      const latest = trend.observations.at(-1);
      return <RecordRow key={trend.id} to={`/user/trends/${trend.id}`}>
        <td className="rank-cell">{String(index + 1).padStart(2, '0')}</td>
        <td><Link className="record-title" to={`/user/trends/${trend.id}`}>{trend.title}</Link><small>{trend.analysis ? 'Analysis available' : 'Not analyzed yet'}</small></td>
        <td><Badge value={trend.status}/></td>
        <td><span className="score">{latest?.score == null ? '—' : number(latest.score)}</span>{latest?.score != null && <span className="score-max"> /100</span>}</td>
        {!compact && <td><div className="source-stack">{Object.entries(latest?.sources || {}).filter(([, value]) => value > 0).map(([source]) => <SourceBadge key={source} source={source as Item['source']}/>)}</div></td>}
        <td className="numeric">{number(latest?.items)}</td>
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
    <PageHeading title="Trends" description="Attention episodes of topics and their latest lifecycle status."/>
    <Panel>
      <AnalyticsFilters {...filters} statuses={trendStatuses} risk sortOptions={trendSortOptions}/>
      <TrendTable trends={results.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)} empty={empty}/>
      <Pagination page={pageMeta(results.length, page)} onPage={value => filters.set('page', String(value))}/>
    </Panel>
  </>;
}

/** Inspect a complete episode without synthesizing scores or lifecycle decisions. */
export function TrendDetailPage() {
  const { id } = useParams(), { data, query } = useAnalytics();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const trend = data.trends.find(t => t.id === id);
  if (!trend) return <><BackLink to="/user/trends">Trends</BackLink><Empty title="Trend not found" description="The trend may have been archived, or it belonged to a demo dataset that was reset."/></>;
  const latest = trend.observations.at(-1), topic = data.topics.find(t => t.id === trend.topic_id);
  return <>
    <BackLink to="/user/trends">Trends</BackLink>
    <PageHeading title={trend.title} description={`Last observed ${date(trend.updated_at)} (UTC+7)`} action={<Badge value={trend.status}/>}/>
    <div className="stats-grid">
      <Stat label="TrendScore" value={latest?.score == null ? '—' : number(latest.score)} detail="Experimental score of the latest window"/>
      <Stat label="Posts in the latest window" value={number(latest?.items)} detail="Not a total over the full history"/>
      <Stat label="Sources with posts" value={Object.values(latest?.sources || {}).filter(v => v > 0).length} detail="In the latest window"/>
      <Stat label="Risk level" value={<Badge value={trend.analysis?.risk}/>} detail={trend.analysis ? 'From the analysis' : 'Not analyzed yet'}/>
    </div>
    <div className="two-col wide-left">
      <Panel title="Score across windows" description="Gaps are windows without a score."><TimelineChart data={trend.observations} series={[{ key: 'score', label: 'TrendScore' }]}/><div className="status-timeline">{trend.observations.map(o => <div key={o.at}><Badge value={o.status}/><small>{date(o.at)}</small></div>)}</div></Panel>
      <Panel title="Source distribution" description="Posts in the latest window"><SourceChart counts={latest?.sources || {}}/><div className="panel-note">Collection covers selected channels and keywords, not whole platforms.</div></Panel>
    </div>
    <div className="two-col">
      <Panel title="Summary and analysis" description={trend.analysis ? `${trend.analysis.model} · ${date(trend.analysis.generated_at)}` : undefined}>{trend.analysis ? <>
        <p className="body-copy">{trend.analysis.summary}</p>
        <div className="sentiment-bar">{Object.entries(trend.analysis.sentiment).map(([key, value]) => <span key={key} className={key} style={{ width: `${value * 100}%` }}/>)}</div>
        <div className="sentiment-labels"><span>Positive {number(trend.analysis.sentiment.positive * 100)}%</span><span>Neutral {number(trend.analysis.sentiment.neutral * 100)}%</span><span>Negative {number(trend.analysis.sentiment.negative * 100)}%</span></div>
        <h3 className="section-label">Suggested actions</h3><ul className="clean-list">{trend.analysis.recommendations.map(text => <li key={text}>{text}</li>)}</ul>
      </> : <Empty title="Analysis unavailable" description="Sentiment and risk are not inferred when analysis is unavailable."/>}</Panel>
      <Panel title="Assessment signals">
        <div className="component-grid">{([['Burst', latest?.burst], ['Velocity', latest?.velocity], ['Spread', latest?.spread]] as const).map(([label, value]) => <div key={label}><span>{label}</span><strong>{number(value)}</strong></div>)}</div>
        <ul className="clean-list">{latest?.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
        <div className="related-topic"><small>RELATED TOPIC</small><Link to={`/user/topics/${trend.topic_id}`}>{topic ? topicTitle(topic) : trend.topic_id}</Link></div>
      </Panel>
    </div>
    <Panel title="Evidence" description="Posts selected as evidence for this episode."><EvidenceCards items={data.items.filter(item => trend.evidence_ids.includes(item.id))}/></Panel>
    <Panel title="Other episodes of this topic"><TrendTable trends={data.trends.filter(t => t.topic_id === trend.topic_id && t.id !== trend.id)} compact empty={{ title: 'No other episodes' }}/></Panel>
  </>;
}
