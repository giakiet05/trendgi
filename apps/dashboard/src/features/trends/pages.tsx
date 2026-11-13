import { RecordCard, RecordRow } from '../../components/records';
import { ExternalLink } from 'lucide-react';
import { Link, useParams } from 'react-router';
import { useAnalytics } from '../../data/analytics-api';
import type { Item, Trend } from '../../data/contracts';
import { Badge, BackLink, Empty, PageHeading, Pagination, Panel, Stat, SourceBadge, pageMeta, QueryState } from '../../components/ui';
import { SourceChart, TimelineChart } from '../../components/charts';
import { date, inPeriod, number, pageNumber, safeLink, searchKey } from '../../lib/format';
import { useFilters } from '../../lib/hooks';
import { AnalyticsFilters } from '../analytics/filters';

export const trendStatuses = ['CANDIDATE','RISING','PEAKED','FALLING','ENDED','DISMISSED','ARCHIVED'];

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
  return selected.sort((a,b) => params.get('sort') === 'name' ? a.title.localeCompare(b.title, 'vi') : params.get('sort') === 'score' ? (b.observations.at(-1)?.score ?? -1) - (a.observations.at(-1)?.score ?? -1) || a.id.localeCompare(b.id) : b.updated_at.localeCompare(a.updated_at));
}

/** Present a ranked collection with explicit score absence and supporting sources. */
export function TrendTable({ trends, compact = false }: { trends: Trend[]; compact?: boolean }) {
  if (!trends.length) return <Empty title="No matching trends"/>;
  return <div className="table-wrap"><table><thead><tr><th className="rank-cell">#</th><th>Trends</th><th>Status</th><th>TrendScore</th>{!compact && <th>Observed sources</th>}<th>Items / window</th><th>Updated</th></tr></thead><tbody>{trends.map((trend, index) => { const latest = trend.observations.at(-1); return <RecordRow key={trend.id} to={`/user/trends/${trend.id}`}><td className="rank-cell">{String(index+1).padStart(2,'0')}</td><td><Link className="record-title" to={`/user/trends/${trend.id}`}>{trend.title}</Link><small>{trend.analysis ? 'Analysis and evidence available' : 'Waiting for sufficient data'}</small></td><td><Badge value={trend.status}/></td><td><span className="score">{number(latest?.score)}</span>{latest?.score != null && <span className="score-max"> /100</span>}</td>{!compact && <td><div className="source-stack">{Object.entries(latest?.sources || {}).filter(([,value]) => value > 0).map(([source]) => <SourceBadge key={source} source={source as Item['source']}/>)}</div></td>}<td className="numeric">{number(latest?.items)}</td><td className="muted nowrap">{date(trend.updated_at)}</td></RecordRow>; })}</tbody></table></div>;
}

/** Browse all lifecycle episodes with URL-backed search, filters, and pagination. */
export function TrendsPage() {
  const { data, query, live } = useAnalytics(), filters = useFilters();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const results = filterTrends(data.trends, data.items, filters.params), page = pageNumber(filters.params.get('page'));
  return <><PageHeading live={live} title="Trends" description="Trend episodes and their latest observed status."/><Panel><AnalyticsFilters {...filters} statuses={trendStatuses} risk/><TrendTable trends={results.slice((page-1)*8,page*8)}/><Pagination page={pageMeta(results.length,page)} onPage={value => filters.set('page',String(value))}/></Panel></>;
}

/** Show bounded evidence with original text and links explicitly marked synthetic. */
export function EvidenceCards({ items }: { items: Item[] }) {
  if (!items.length) return <Empty title="No evidence available"/>;
  return <div className="evidence-grid">{items.map(item => { const metrics = item.observations.at(-1)?.metrics; return <RecordCard className="evidence-card" key={item.id} to={`/user/items/${item.id}`}><div className="flex-between"><SourceBadge source={item.source}/><span className="muted text-xs">{date(item.collected_at)}</span></div><Link className="evidence-title" to={`/user/items/${item.id}`}>{item.title || 'Untitled post'}</Link><p className="clamp-3">{item.text || 'No text content available.'}</p><div className="evidence-author">{item.author}</div><div className="evidence-metrics"><span>Views <strong>{number(metrics?.views)}</strong></span><span>Likes <strong>{number(metrics?.likes)}</strong></span><span>Comments <strong>{number(metrics?.comments)}</strong></span></div><a className="text-link" href={safeLink(item.url)} target="_blank" rel="noreferrer">Open source website <ExternalLink size={12}/></a></RecordCard>; })}</div>;
}

/** Inspect a complete episode without synthesizing scores or lifecycle decisions. */
export function TrendDetailPage() {
  const { id } = useParams(), { data, query, live } = useAnalytics();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const trend = data.trends.find(t => t.id === id);
  if (!trend) return <><BackLink to="/user/trends">Trend list</BackLink><Empty title="Trend not found" description="This record may belong to a demo dataset that was reset."/></>;
  const latest = trend.observations.at(-1), topic = data.topics.find(t => t.id === trend.topic_id);
  return <><BackLink to="/user/trends">Trend list</BackLink><PageHeading live={live} title={trend.title} description={`Last observed ${date(trend.updated_at)} · UTC+7`} action={<Badge value={trend.status}/>}/>
    <div className="stats-grid"><Stat label="TrendScore" value={number(latest?.score)} detail="Experimental score supplied by the data provider"/><Stat label="Items in the latest window" value={number(latest?.items)} detail="Not a total over the full history"/><Stat label="Sources with observations" value={Object.values(latest?.sources || {}).filter(v => v > 0).length} detail="Within the monitored sources"/><Stat label="Risk level" value={<Badge value={trend.analysis?.risk}/>} detail={trend.analysis ? 'Demo analysis result' : 'Not analyzed yet'}/></div>
    <div className="two-col wide-left"><Panel title="Activity across windows" description="Gaps represent observations without a score."><TimelineChart data={trend.observations} series={[{ key:'score',label:'TrendScore' }]}/><div className="status-timeline">{trend.observations.map(o => <div key={o.at}><Badge value={o.status}/><small>{date(o.at)}</small></div>)}</div></Panel><Panel title="Source distribution" description="Items in the latest observation window"><SourceChart counts={latest?.sources || {}}/><div className="panel-note">Collection coverage is limited. Counts do not represent entire platforms.</div></Panel></div>
    <div className="two-col"><Panel title="Summary and analysis" description={trend.analysis ? `${trend.analysis.model} · ${date(trend.analysis.generated_at)}` : undefined}>{trend.analysis ? <><p className="body-copy">{trend.analysis.summary}</p><div className="sentiment-bar">{Object.entries(trend.analysis.sentiment).map(([key,value]) => <span key={key} className={key} style={{width:`${value*100}%`}}/>)}</div><div className="sentiment-labels"><span>Positive {number(trend.analysis.sentiment.positive*100)}%</span><span>Neutral {number(trend.analysis.sentiment.neutral*100)}%</span><span>Negative {number(trend.analysis.sentiment.negative*100)}%</span></div><h3 className="section-label">Suggested actions</h3><ul className="clean-list">{trend.analysis.recommendations.map(text => <li key={text}>{text}</li>)}</ul></> : <Empty title="Analysis unavailable" description="Sentiment and risk are not inferred when analysis is unavailable."/>}</Panel><Panel title="Assessment signals"><div className="component-grid">{[['Burst',latest?.burst],['Velocity',latest?.velocity],['Spread',latest?.spread]].map(([label,value]) => <div key={String(label)}><span>{label}</span><strong>{number(value as number | null)}</strong></div>)}</div><ul className="clean-list">{latest?.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul><div className="related-topic"><small>RELATED TOPIC</small><Link to={`/user/topics/${trend.topic_id}`}>{topic?.name || trend.topic_id}</Link></div></Panel></div>
    <Panel title="Representative evidence" description="Synthetic content and illustrative source links are used in this demo."><EvidenceCards items={data.items.filter(item => trend.evidence_ids.includes(item.id))}/></Panel>
    <Panel title="Other trend episodes for this topic"><TrendTable trends={data.trends.filter(t => t.topic_id === trend.topic_id && t.id !== trend.id)} compact/></Panel>
  </>;
}
