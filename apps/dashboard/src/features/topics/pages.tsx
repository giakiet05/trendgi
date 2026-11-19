import { RecordRow } from '../../components/records';
import { Link, useParams } from 'react-router';
import { useAnalytics } from '../../data/analytics-api';
import { sources, type Item, type Topic, type Trend } from '../../data/contracts';
import { Badge, BackLink, CheckField, Empty, PAGE_SIZE, PageHeading, Pagination, Panel, Stat, pageMeta, QueryState, statusNames } from '../../components/ui';
import { DailySourceBars, SourceChart, SourceMix, Sparkline } from '../../components/charts';
import { date, day, number, pageNumber, percent, searchKey } from '../../lib/format';
import { useFilters } from '../../lib/hooks';
import { AnalyticsFilters, type SortOptions } from '../analytics/filters';
import { CoherenceBadge, coherenceOdds, dailyTotals, EvidenceCards, KeywordChips, KeywordWeights, topicTitle } from '../analytics/parts';
import { openTrendOf, openTrendStatuses, TrendTable } from '../trends/pages';

/** Status filter of the Topics tab: the status of the topic's open trend, or `NONE` for topics that are not trending. */
const topicTrendOptions: SortOptions = [['', 'All topics'], ...openTrendStatuses.map(status => [status, `Trend: ${statusNames[status]}`] as const), ['NONE', 'Not trending']];
const topicSortOptions: SortOptions = [['size', 'Most posts'], ['recent', 'Recently evaluated'], ['name', 'Name A–Z']];

/**
 * Filter topics by search (name, LLM name and summary, keywords), source, open trend status and LLM flag, then sort (largest first by default).
 * @param trends Trend episodes, used by the `status` param: an open trend status, or `NONE` for topics without an open trend.
 */
export function filterTopics(topics: Topic[], trends: Trend[], params: URLSearchParams): Topic[] {
  const query = searchKey(params.get('q') || ''), source = params.get('source') as Item['source'] | null, status = params.get('status');
  const hideFlagged = params.get('hide_flagged') === '1';
  const matchesTrend = (topic: Topic) => {
    if (!status) return true;
    const open = openTrendOf(topic.id, trends);
    return status === 'NONE' ? !open : open?.status === status;
  };
  const selected = topics.filter(topic => searchKey(`${topic.name} ${topic.analysis?.name ?? ''} ${topic.analysis?.summary ?? ''} ${topic.keywords.map(k => k.term).join(' ')}`).includes(query)
    && (!source || (topic.sources[source] ?? 0) > 0) && matchesTrend(topic) && !(hideFlagged && topic.analysis?.flagged));
  const sort = params.get('sort') || 'size';
  return selected.sort((a, b) => sort === 'name' ? topicTitle(a).localeCompare(topicTitle(b), 'vi')
    : sort === 'recent' ? (b.observations.at(-1)?.at || '').localeCompare(a.observations.at(-1)?.at || '') || b.size - a.size
    : b.size - a.size || topicTitle(a).localeCompare(topicTitle(b), 'vi'));
}

/** Badge of a topic's open trend that links to the episode; nothing when the topic is not trending. */
export function TrendBadgeLink({ trend }: { trend?: Trend }) {
  if (!trend) return null;
  return <Link className="badge-link" to={`/user/trends/${trend.id}`} aria-label={`Trend ${statusNames[trend.status]}: ${trend.title}`}><Badge value={trend.status}/></Link>;
}

/** Badges under a topic name: its open trend first (linked), then the coherence warning; renders nothing when neither applies. */
function TopicBadges({ topic, trend }: { topic: Topic; trend?: Trend }) {
  const warns = topic.analysis?.flagged || topic.analysis?.coherence === 'MIXED';
  if (!trend && !warns) return null;
  return <div className="topic-badges"><TrendBadgeLink trend={trend}/><CoherenceBadge analysis={topic.analysis}/></div>;
}

/** Topic rows: keywords, size, source mix and the shape of daily activity; a trend badge beside the name marks topics that are trending. */
export function TopicTable({ topics, trends, compact = false }: { topics: Topic[]; trends: Trend[]; compact?: boolean }) {
  if (!topics.length) return <Empty title="No matching topics"/>;
  return <div className="table-wrap"><table><thead><tr><th>Topic</th><th className="numeric">Posts</th><th>Sources</th>{!compact && <th>Daily posts</th>}</tr></thead><tbody>
    {topics.map(topic => <RecordRow key={topic.id} to={`/user/topics/${topic.id}`}>
      <td className="topic-cell"><Link className="record-title" to={`/user/topics/${topic.id}`}>{topicTitle(topic)}</Link><TopicBadges trend={openTrendOf(topic.id, trends)} topic={topic}/><KeywordChips keywords={topic.analysis?.name ? topic.keywords : topic.keywords.slice(3)} limit={4}/></td>
      <td className="numeric strong">{number(topic.size)}</td>
      <td className="mix-cell"><SourceMix counts={topic.sources}/></td>
      {!compact && <td><Sparkline values={dailyTotals(topic)}/></td>}
    </RecordRow>)}
  </tbody></table></div>;
}

/** Browse topics, largest first: what people post about, regardless of whether it is trending. */
export function TopicsPage() {
  const { data, query } = useAnalytics(), filters = useFilters();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const filtered = filterTopics(data.topics, data.trends, filters.params), page = pageNumber(filters.params.get('page'));
  return <>
    <PageHeading title="Topics" description="Groups of posts about the same subject, found by clustering. A topic is not a trend: trends are attention episodes of a topic."/>
    <Panel>
      <AnalyticsFilters {...filters} statusOptions={topicTrendOptions} sortOptions={topicSortOptions} dates={false}/>
      {data.topics.some(topic => topic.analysis?.flagged) && <CheckField label="Hide topics flagged as incoherent" value={filters.params.get('hide_flagged') === '1'} onChange={value => filters.set('hide_flagged', value ? '1' : '')}/>}
      {data.topics.length ? <TopicTable topics={filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)} trends={data.trends}/> : <Empty title="No topics yet" description="Topics appear after the first pipeline run with the Processing stage."/>}
      <Pagination page={pageMeta(filtered.length, page)} onPage={value => filters.set('page', String(value))}/>
    </Panel>
  </>;
}

/** What the LLM read in the cluster: summary, coherence with probabilities, and scope. */
function AnalysisPanel({ topic }: { topic: Topic }) {
  const analysis = topic.analysis;
  if (!analysis) return <Panel title="LLM analysis"><Empty title="Not analyzed yet" description="Topics get a name, a summary and a coherence check after the Analyze topics step runs."/></Panel>;
  return <Panel title="LLM analysis" description={`${analysis.model} · ${date(analysis.analyzed_at)}`}>
    {analysis.summary ? <p className="topic-summary">{analysis.summary}</p> : <p className="muted">The model returned no summary for this topic.</p>}
    <div className="detail-pair"><span>Coherence</span>{analysis.coherence ? <Badge value={analysis.coherence}/> : <span className="muted">—</span>}</div>
    <div className="detail-pair"><span>Probabilities</span><span>{coherenceOdds(analysis)}</span></div>
    <div className="detail-pair"><span>Kind of subject</span>{analysis.scope ? <Badge value={analysis.scope}/> : <span className="muted">—</span>}</div>
    {analysis.flagged && <p className="panel-note">Flagged as a likely incoherent cluster. Check the random sample before relying on this topic.</p>}
  </Panel>;
}

/** Explain the latest trend screening in words; it is the gate a topic passes before a trend episode is opened, not a verdict on the topic. */
function TrendScreeningPanel({ topic }: { topic: Topic }) {
  const latest = topic.observations.at(-1);
  if (!latest) return <Panel title="Trend screening"><Empty title="Not screened yet" description="The topic has not been through a trend evaluation."/></Panel>;
  return <Panel title="Trend screening" description={`Checked ${date(latest.at)} · whether the topic shows enough activity to become a trend`}>
    <div className="detail-pair"><span>Result</span><Badge value={latest.status}/></div>
    <div className="detail-pair"><span>Enough data</span><Badge value={latest.enough_data}/></div>
    <div className="detail-pair"><span>Activity direction</span><Badge value={latest.direction}/></div>
    <div className="detail-pair"><span>Posts in the latest window</span><strong>{number(latest.items)}</strong></div>
    <div className="detail-pair"><span>Authors outside seed channels</span><strong>{percent(latest.outside_seed_ratio)}</strong></div>
    {latest.reasons.length > 0 && <ul className="clean-list">{latest.reasons.map(reason => <li key={reason}><code>{reason}</code></li>)}</ul>}
    <p className="panel-note">{latest.coverage}</p>
  </Panel>;
}

/** Show what a topic is about (keywords, posts), how big it is and when it was discussed. */
export function TopicDetailPage() {
  const { id } = useParams(), { data, query } = useAnalytics();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const topic = data.topics.find(t => t.id === id);
  if (!topic) return <><BackLink to="/user/topics">Topics</BackLink><Empty title="Topic not found" description="It may have disappeared in a later clustering run."/></>;
  const totals = dailyTotals(topic), peak = totals.length ? totals.indexOf(Math.max(...totals)) : -1;
  const itemsOf = (ids: string[]) => ids.map(itemId => data.items.find(item => item.id === itemId)).filter((item): item is Item => Boolean(item));
  const sourcesWithPosts = sources.filter(source => (topic.sources[source] ?? 0) > 0).length, openTrend = openTrendOf(topic.id, data.trends);
  return <>
    <BackLink to="/user/topics">Topics</BackLink>
    <PageHeading title={topicTitle(topic)} description={`First discovered ${date(topic.created_at)}${topic.analysis?.name ? ` · keywords: ${topic.name}` : ''}`} action={<TrendBadgeLink trend={openTrend}/>}/>
    <div className="stats-grid">
      <Stat label="Posts" value={number(topic.size)} detail="Members in the latest clustering run"/>
      <Stat label="Sources" value={`${sourcesWithPosts} / ${sources.length}`} detail="Platforms with at least one post"/>
      <Stat label="Busiest day" value={peak >= 0 ? day(topic.daily[peak].date) : '—'} note={peak >= 0 ? `${number(totals[peak])} posts published` : undefined}/>
      <Stat label="Evaluations" value={number(topic.observations.length)} detail="Trend evaluations of this topic"/>
    </div>
    <AnalysisPanel topic={topic}/>
    <div className="two-col wide-left">
      <Panel title="Posts per day" description="By publication day (UTC+7) and source.">{topic.daily.length ? <DailySourceBars days={topic.daily}/> : <Empty title="No dated posts"/>}</Panel>
      <Panel title="Keywords" description="Most distinctive terms of the topic (c-TF-IDF)."><KeywordWeights keywords={topic.keywords}/></Panel>
    </div>
    <div className="two-col">
      <Panel title="Source mix" description="Posts of this topic per platform."><SourceChart counts={topic.sources}/></Panel>
      <TrendScreeningPanel topic={topic}/>
    </div>
    <Panel title="Trend episodes"><TrendTable trends={data.trends.filter(t => t.topic_id === topic.id)} compact empty={{ title: 'No trend episodes', description: 'This topic has not been detected as trending.' }}/></Panel>
    <Panel title="Representative posts" description="Posts nearest the centre of the topic."><EvidenceCards items={itemsOf(topic.representative_ids)}/></Panel>
    <Panel title="Random sample" description="Random members of the topic. Read them to judge whether the topic is coherent."><EvidenceCards items={itemsOf(topic.sample_ids)}/></Panel>
  </>;
}
