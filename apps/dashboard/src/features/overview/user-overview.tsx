import { RecordCard } from '../../components/records';
import { ArrowRight, Radio } from 'lucide-react';
import { Link } from 'react-router';
import { useAnalytics } from '../../data/analytics-api';
import { Badge, Empty, PageHeading, Panel, Stat, QueryState } from '../../components/ui';
import { ActivityBars, SourceChart, TimelineChart } from '../../components/charts';
import { date, inPeriod, number } from '../../lib/format';
import { useFilters } from '../../lib/hooks';
import { AnalyticsFilters } from '../analytics/filters';
import { filterTrends, TrendTable } from '../trends/pages';

/** Summarize the selected synthetic scope without counting missing observations as zero. */
export function UserOverview() {
  const { data, query, live } = useAnalytics(), filters = useFilters();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const trends = filterTrends(data.trends, data.items, filters.params);
  const rising = trends.filter(t => t.status === 'RISING');
  const items = data.items.filter(item => (!filters.params.get('source') || item.source === filters.params.get('source')) && inPeriod(item.collected_at, filters.params.get('from') || undefined, filters.params.get('to') || undefined));
  const topics = data.topics.filter(topic => items.some(item => item.topic_id === topic.id));
  const counts = Object.fromEntries(['threads','tiktok','youtube','news'].map(source => [source, items.filter(item => item.source === source).length]));
  const observationTimes = [...new Set(trends.flatMap(t => t.observations.map(o => o.at.slice(0,13))))].sort().slice(-12);
  const activity = observationTimes.map(hour => ({ at:`${hour}:00:00Z`, items: trends.reduce((sum,t) => sum + t.observations.filter(o => o.at.startsWith(hour)).reduce((s,o) => s+o.items,0),0) }));
  const highlight = rising[0];
  return <><PageHeading live={live} title="Overview" description="Topic, trend, and item statistics by source and time range." action={<span className="updated"><Radio size={14}/>{live ? 'Backend data' : 'Demo data'} · {data.updated_at ? date(data.updated_at) : 'not evaluated yet'}</span>}/>
    <div className="overview-filter"><AnalyticsFilters {...filters} search={false} sort={false}/><span className="muted text-xs">Scope: {filters.params.get('from') || 'all demo history'} {filters.params.get('to') ? `→ ${filters.params.get('to')}` : ''}</span></div>
    <div className="stats-grid"><Stat label="Topics with stored demo items" value={topics.length} detail="Within the selected source and time range"/><Stat label="Trend episodes" value={trends.length} detail="All lifecycle states within the selected scope"/><Stat label="Rising trends" value={rising.length} detail="RISING status supplied by the data provider"/><Stat label="Stored demo items" value={number(items.length)} detail="Synthetic items for exploring the interface"/></div>
    <div className="two-col wide-left"><Panel title="Activity over time" description="Reported activity per demo window; not a unique-item total.">{activity.length ? <TimelineChart data={activity} series={[{key:'items',label:'Activity / window'}]} height={250}/> : <Empty/>}</Panel><Panel title="Content sources" description="Distribution of stored demo items"><SourceChart counts={counts}/><div className="panel-note">Four independent sources. Missing coverage does not mean no discussion.</div></Panel></div>
    <div className="two-col wide-left"><Panel title="Rising trends" description="Rising episodes within the monitored scope" action={<Link className="text-link" to="/user/trends?status=RISING">View all <ArrowRight size={14}/></Link>}>{highlight ? <RecordCard as="div" className="spotlight" to={`/user/trends/${highlight.id}`}><div><Badge value={highlight.status}/><Link to={`/user/trends/${highlight.id}`}><h2>{highlight.title}</h2></Link><p>{highlight.analysis?.summary || 'Waiting for sufficient data to analyze.'}</p></div><div className="spotlight-score"><span>{number(highlight.observations.at(-1)?.score)}</span><small>TrendScore demo</small><ActivityBars data={highlight.observations.map(o => ({at:o.at,items:o.items}))}/></div></RecordCard> : <Empty title="No rising trends match the filters"/>}</Panel><Panel title="Topics needing more observations" description="These are not confirmed trends"><div className="topic-notes">{data.topics.filter(t => t.observations.at(-1)?.enough_data !== 'TRUE' && topics.some(topic => topic.id === t.id)).map(topic => <Link to={`/user/topics/${topic.id}`} key={topic.id}><span>{topic.name}</span><Badge value="INSUFFICIENT_DATA"/></Link>)}</div><p className="panel-note">Semantic similarity alone does not establish a trend.</p></Panel></div>
    <Panel title="Recently updated trends" description="Sorted by most recent observation" action={<Link className="text-link" to="/user/trends">View list <ArrowRight size={14}/></Link>}><TrendTable trends={trends.slice(0,5)}/></Panel>
  </>;
}
