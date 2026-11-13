import { RecordRow } from '../../components/records';
import { Link, useParams } from 'react-router';
import { useAnalytics } from '../../data/analytics-api';
import { Badge, BackLink, Empty, PageHeading, Pagination, Panel, Stat, pageMeta, QueryState } from '../../components/ui';
import { TimelineChart } from '../../components/charts';
import { date, inPeriod, number, pageNumber, percent, searchKey } from '../../lib/format';
import { useFilters } from '../../lib/hooks';
import { AnalyticsFilters } from '../analytics/filters';
import { EvidenceCards, TrendTable } from '../trends/pages';

/** Browse semantic topics separately from their attention episodes. */
export function TopicsPage() {
  const { data, query, live } = useAnalytics(), filters = useFilters(), params = filters.params;
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const filtered = data.topics.filter(topic => {
    const latest = topic.observations.at(-1);
    return searchKey(topic.name).includes(searchKey(params.get('q') || '')) && (!params.get('status') || latest?.status === params.get('status')) && (!params.get('source') || data.items.some(i => i.topic_id === topic.id && i.source === params.get('source'))) && inPeriod(latest?.at || topic.created_at, params.get('from') || undefined, params.get('to') || undefined);
  }).sort((a,b) => params.get('sort') === 'name' ? a.name.localeCompare(b.name,'vi') : (b.observations.at(-1)?.at || '').localeCompare(a.observations.at(-1)?.at || ''));
  const page = pageNumber(params.get('page')), rows = filtered.slice((page-1)*8,page*8);
  return <><PageHeading live={live} title="Topic" description="A topic groups semantically related content. One topic can produce several trend episodes."/><Panel><AnalyticsFilters {...filters} sort={false} statuses={['INSUFFICIENT_DATA','LOW_POTENTIAL','STABLE_TOPIC','POTENTIAL_TOPIC']}/>{rows.length ? <div className="table-wrap"><table><thead><tr><th>Topic</th><th>Latest assessment</th><th>Data sufficiency</th><th>Item</th><th>Independent authors</th><th>Updated</th></tr></thead><tbody>{rows.map(topic => { const latest = topic.observations.at(-1); return <RecordRow key={topic.id} to={`/user/topics/${topic.id}`}><td><Link className="record-title" to={`/user/topics/${topic.id}`}>{topic.name}</Link><small>{topic.observations.length} observations</small></td><td><Badge value={latest?.status}/></td><td><Badge value={latest?.enough_data}/></td><td>{number(latest?.items)}</td><td>{number(latest?.authors)}</td><td className="muted nowrap">{date(latest?.at)}</td></RecordRow>; })}</tbody></table></div> : <Empty title="No matching topics"/>}<Pagination page={pageMeta(filtered.length,page)} onPage={value => filters.set('page',String(value))}/></Panel></>;
}

/** Show immutable evaluations, coverage, membership, and related trend episodes. */
export function TopicDetailPage() {
  const { id } = useParams(), { data, query, live } = useAnalytics();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const topic = data.topics.find(t => t.id === id);
  if (!topic) return <><BackLink to="/user/topics">Topic list</BackLink><Empty title="Topic not found"/></>;
  const latest = topic.observations.at(-1);
  return <><BackLink to="/user/topics">Topic list</BackLink><PageHeading live={live} title={topic.name} description={`Tracked since ${date(topic.created_at)}`} action={<Badge value={latest?.status}/>}/><div className="stats-grid"><Stat label="Items / latest window" value={number(latest?.items)} detail="Related items at the latest assessment"/><Stat label="Independent authors" value={number(latest?.authors)} detail="When author identity is available"/><Stat label="Platform count" value={number(latest?.platforms)} detail="Within the monitored demo scope"/><Stat label="Authors outside seeds" value={percent(latest?.outside_seed_ratio)} detail="Share of identified authors"/></div><div className="two-col wide-left"><Panel title="Topic activity"><TimelineChart data={topic.observations} series={[{key:'items',label:'Item'},{key:'authors',label:'Independent authors',color:'#b4956a'}]}/></Panel><Panel title="Assessment quality"><div className="detail-pair"><span>Sufficient data</span><Badge value={latest?.enough_data}/></div><div className="detail-pair"><span>Activity direction</span><Badge value={latest?.direction}/></div><p className="body-copy muted">{latest?.coverage}</p><ul className="clean-list">{latest?.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul></Panel></div><Panel title="Assessment history"><div className="table-wrap"><table><thead><tr><th>Observed at</th><th>Result</th><th>Sufficient data</th><th>Activity</th><th>Item</th><th>Author</th></tr></thead><tbody>{[...topic.observations].reverse().map(o => <tr key={o.id}><td>{date(o.at)}</td><td><Badge value={o.status}/></td><td><Badge value={o.enough_data}/></td><td><Badge value={o.direction}/></td><td>{number(o.items)}</td><td>{number(o.authors)}</td></tr>)}</tbody></table></div></Panel><Panel title="Trend episodes"><TrendTable trends={data.trends.filter(t => t.topic_id === topic.id)} compact/></Panel><Panel title="Related items"><EvidenceCards items={data.items.filter(item => item.topic_id === topic.id)}/></Panel></>;
}
