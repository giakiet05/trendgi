import { RecordRow } from '../../components/records';
import { ExternalLink } from 'lucide-react';
import { Link, useParams } from 'react-router';
import { useAnalytics } from '../../data/analytics-api';
import { BackLink, Empty, PageHeading, Panel, Pagination, SourceBadge, Stat, pageMeta, QueryState } from '../../components/ui';
import { TimelineChart } from '../../components/charts';
import { date, inPeriod, itemTitle, number, pageNumber, safeLink, searchKey } from '../../lib/format';
import { useFilters } from '../../lib/hooks';
import { AnalyticsFilters } from '../analytics/filters';

/** Posts are short rows, so this list shows more per page than the topic and trend lists. */
const ITEM_PAGE_SIZE = 20;

/** Explore the posts carried by the snapshot (topic samples and trend evidence), not the whole collection. */
export function ItemsPage() {
  const { data, query } = useAnalytics(), filters = useFilters(), params = filters.params;
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const topicName = new Map(data.topics.map(topic => [topic.id, topic.name]));
  const filtered = data.items.filter(item => searchKey(`${item.title || ''} ${item.text || ''} ${item.author}`).includes(searchKey(params.get('q') || ''))
    && (!params.get('source') || item.source === params.get('source'))
    && (!params.get('topic') || (params.get('topic') === 'unassigned' ? item.topic_id === null : item.topic_id === params.get('topic')))
    && inPeriod(item.published_at ?? item.collected_at, params.get('from') || undefined, params.get('to') || undefined))
    .sort((a, b) => (b.published_at ?? b.collected_at).localeCompare(a.published_at ?? a.collected_at));
  const page = pageNumber(params.get('page')), rows = filtered.slice((page - 1) * ITEM_PAGE_SIZE, page * ITEM_PAGE_SIZE);
  return <>
    <PageHeading title="Explore items" description="Representative and sampled posts of every topic, plus trend evidence. This is a sample, not the full collection."/>
    <Panel>
      <AnalyticsFilters {...filters} topics={data.topics}/>
      {rows.length ? <div className="table-wrap"><table><thead><tr><th>Post</th><th>Source</th><th>Topic</th><th>Published</th><th className="numeric">Views</th></tr></thead><tbody>
        {rows.map(item => <RecordRow key={item.id} to={`/admin/items/${item.id}`}>
          <td className="post-cell"><Link className="record-title" to={`/admin/items/${item.id}`}>{itemTitle(item)}</Link><small>{item.author}</small></td>
          <td><SourceBadge source={item.source}/></td>
          <td>{item.topic_id ? <Link className="chip chip-link" to={`/admin/topics/${item.topic_id}`}>{topicName.get(item.topic_id) || item.topic_id}</Link> : <span className="muted">Unassigned</span>}</td>
          <td className="nowrap muted">{date(item.published_at)}</td>
          <td className="numeric">{item.observations.at(-1)?.metrics.views == null ? <span className="muted">—</span> : number(item.observations.at(-1)?.metrics.views)}</td>
        </RecordRow>)}
      </tbody></table></div> : <Empty title="No matching items"/>}
      <Pagination page={pageMeta(filtered.length, page, ITEM_PAGE_SIZE)} onPage={value => filters.set('page', String(value))}/>
    </Panel>
  </>;
}

/** Preserve original content and distinguish publication time from collection time. */
export function ItemDetailPage() {
  const { id } = useParams(), { data, query } = useAnalytics();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const item = data.items.find(i => i.id === id);
  if (!item) return <><BackLink to="/admin/items">Explore items</BackLink><Empty title="Item not found"/></>;
  const metrics = item.observations.at(-1)?.metrics, link = safeLink(item.url);
  const series = [{ key: 'views', label: 'Views' }, { key: 'likes', label: 'Likes' }, { key: 'comments', label: 'Comments' }, { key: 'shares', label: 'Shares' }] as const;
  const available = series.filter(s => item.observations.some(o => o.metrics[s.key] != null));
  const topic = data.topics.find(t => t.id === item.topic_id);
  return <>
    <BackLink to="/admin/items">Explore items</BackLink>
    <PageHeading title={itemTitle(item)} description={item.author} action={<SourceBadge source={item.source}/>}/>
    {available.length > 0 && <div className="stats-grid">{available.map(s => <Stat key={s.key} label={s.label} value={number(metrics?.[s.key])} detail="Latest observed snapshot"/>)}</div>}
    <div className="two-col wide-left">
      <Panel title="Original content"><div className="original-text">{item.text || 'No text content available.'}</div>{link && <a className="button secondary inline-flex mt" href={link} target="_blank" rel="noreferrer">Open original <ExternalLink size={14}/></a>}</Panel>
      <Panel title="Collection details"><dl className="definition-list">
        <dt>Author</dt><dd>{item.author}</dd>
        <dt>Source</dt><dd><SourceBadge source={item.source}/></dd>
        <dt>Published at</dt><dd>{date(item.published_at)}</dd>
        <dt>Collected at</dt><dd>{date(item.collected_at)}</dd>
        <dt>Language</dt><dd>{item.language || 'Not available'}</dd>
        <dt>Discovery</dt><dd>{item.discovery.method}</dd>
        <dt>Seed target</dt><dd>{item.discovery.target || '—'}</dd>
        <dt>Keyword</dt><dd>{item.discovery.query || '—'}</dd>
        <dt>Topic</dt><dd>{item.topic_id ? <Link className="chip chip-link" to={`/admin/topics/${item.topic_id}`}>{topic?.name || item.topic_id}</Link> : 'Unassigned'}</dd>
      </dl></Panel>
    </div>
    <Panel title="Metric history" description="Only observed metrics are plotted. Missing values are not treated as zero.">
      {available.length ? <>
        <TimelineChart data={item.observations.map(o => ({ at: o.at, ...o.metrics }))} series={[...available]}/>
        <div className="table-wrap"><table><thead><tr><th>Observed at</th>{available.map(s => <th key={s.key} className="numeric">{s.label}</th>)}</tr></thead><tbody>
          {item.observations.map(o => <tr key={o.at}><td>{date(o.at)}</td>{available.map(s => <td key={s.key} className="numeric">{number(o.metrics[s.key])}</td>)}</tr>)}
        </tbody></table></div>
      </> : <Empty title="Metrics unavailable" description="RSS posts have no public engagement metrics; the content is still used for topics."/>}
    </Panel>
  </>;
}
