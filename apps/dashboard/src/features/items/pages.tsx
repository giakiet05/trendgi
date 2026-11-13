import { RecordRow } from '../../components/records';
import { ExternalLink } from 'lucide-react';
import { Link, useParams } from 'react-router';
import { useAnalytics } from '../../data/analytics-api';
import { BackLink, Empty, PageHeading, Panel, Pagination, SourceBadge, Stat, pageMeta, QueryState } from '../../components/ui';
import { TimelineChart } from '../../components/charts';
import { date, inPeriod, number, pageNumber, safeLink, searchKey } from '../../lib/format';
import { useFilters } from '../../lib/hooks';
import { AnalyticsFilters } from '../analytics/filters';

/** Explore accepted synthetic items, including unassigned content and missing metrics. */
export function ItemsPage() {
  const { data, query, live } = useAnalytics(), filters = useFilters(), params = filters.params;
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const filtered = data.items.filter(item => searchKey(`${item.title || ''} ${item.text || ''} ${item.author}`).includes(searchKey(params.get('q') || '')) && (!params.get('source') || item.source === params.get('source')) && (!params.get('topic') || (params.get('topic') === 'unassigned' ? item.topic_id === null : item.topic_id === params.get('topic'))) && inPeriod(item.collected_at, params.get('from') || undefined, params.get('to') || undefined)).sort((a,b) => b.collected_at.localeCompare(a.collected_at));
  const page = pageNumber(params.get('page')), rows = filtered.slice((page-1)*8,page*8);
  return <><PageHeading live={live} title="Explore items" description="Sample items accepted after preprocessing. This is not the full Kafka record set."/><Panel><AnalyticsFilters {...filters} topics={data.topics} sort={false}/>{rows.length ? <div className="table-wrap"><table><thead><tr><th>Content</th><th>Source</th><th>Topic</th><th>Latest views</th><th>Collected at</th></tr></thead><tbody>{rows.map(item => <RecordRow key={item.id} to={`/user/items/${item.id}`}><td><Link className="record-title" to={`/user/items/${item.id}`}>{item.title || 'Untitled post'}</Link><small>{item.author}</small></td><td><SourceBadge source={item.source}/></td><td>{item.topic_id ? <Link className="text-link" to={`/user/topics/${item.topic_id}`}>{data.topics.find(t => t.id === item.topic_id)?.name || item.topic_id}</Link> : <span className="muted">Unassigned</span>}</td><td>{number(item.observations.at(-1)?.metrics.views)}</td><td className="nowrap muted">{date(item.collected_at)}</td></RecordRow>)}</tbody></table></div> : <Empty title="No matching items"/>}<Pagination page={pageMeta(filtered.length,page)} onPage={value => filters.set('page',String(value))}/></Panel></>;
}

/** Preserve original content and distinguish publication time from collection time. */
export function ItemDetailPage() {
  const { id } = useParams(), { data, query, live } = useAnalytics();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const item = data.items.find(i => i.id === id);
  if (!item) return <><BackLink to="/user/items">Item catalog</BackLink><Empty title="Item not found"/></>;
  const metrics = item.observations.at(-1)?.metrics;
  const series = [{key:'views',label:'Views'},{key:'likes',label:'Likes'},{key:'comments',label:'Comments'},{key:'shares',label:'Shares'}];
  const available = series.filter(s => item.observations.some(o => o.metrics[s.key as keyof typeof o.metrics] != null));
  return <><BackLink to="/user/items">Item catalog</BackLink><PageHeading live={live} title={item.title || 'Untitled post'} description={item.author} action={<SourceBadge source={item.source}/>}/><div className="stats-grid">{series.map(s => <Stat key={s.key} label={s.label} value={number(metrics?.[s.key as keyof NonNullable<typeof metrics>])} detail="Latest observed snapshot"/>)}</div><div className="two-col wide-left"><Panel title="Original content"><div className="original-text">{item.text || 'No text content available.'}</div><a className="button secondary inline-flex mt" href={safeLink(item.url)} target="_blank" rel="noreferrer">Open source website <ExternalLink size={14}/></a></Panel><Panel title="Collection details"><dl className="definition-list"><dt>Author</dt><dd>{item.author}</dd><dt>Source</dt><dd><SourceBadge source={item.source}/></dd><dt>Published at</dt><dd>{date(item.published_at)}</dd><dt>Collected at</dt><dd>{date(item.collected_at)}</dd><dt>Language</dt><dd>{item.language || 'Not available'}</dd><dt>Discovery method</dt><dd>{item.discovery.method}</dd><dt>Seed target</dt><dd>{item.discovery.target || 'None'}</dd><dt>Keyword</dt><dd>{item.discovery.query || 'None'}</dd></dl>{item.topic_id && <Link className="text-link" to={`/user/topics/${item.topic_id}`}>View related topic</Link>}</Panel></div><Panel title="Metric history" description="Only observed metrics are plotted. Missing values are not treated as zero.">{available.length ? <TimelineChart data={item.observations.map(o => ({ at:o.at, ...o.metrics }))} series={available}/> : <Empty title="Metrics unavailable" description="RSS content can be useful even when engagement metrics are unavailable."/>}<div className="table-wrap"><table><thead><tr><th>Observed at</th>{series.map(s => <th key={s.key}>{s.label}</th>)}</tr></thead><tbody>{item.observations.map(o => <tr key={o.at}><td>{date(o.at)}</td>{series.map(s => <td key={s.key}>{number(o.metrics[s.key as keyof typeof o.metrics])}</td>)}</tr>)}</tbody></table></div></Panel></>;
}
