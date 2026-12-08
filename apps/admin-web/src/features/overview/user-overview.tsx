import { usePreferences } from '../../app/context';
import { RemoteInsights } from './remote-insights';
import { RecordCard } from '../../components/records';
import { ArrowRight } from 'lucide-react';
import { Link } from 'react-router';
import { useAnalytics } from '../../data/analytics-api';
import { sources, type Source, type Topic, type TopicDay } from '../../data/contracts';
import { Badge, Empty, PageHeading, Panel, Stat, QueryState } from '../../components/ui';
import { ActivityBars, DailySourceBars, SourceChart, SourceMix } from '../../components/charts';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { filterTrends, noTrendsYet, TrendTable, trendScore } from '../trends/pages';
import { topicTitle, trendTitle } from '../analytics/parts';
import { countTopicsByLifecycle, inactiveTopicsLabel, topicLifecycle } from '../topics/pages';

/** Sum per-source counts of all topics: posts that belong to some topic. */
function sourceTotals(topics: Topic[]): Partial<Record<Source, number>> {
  return Object.fromEntries(sources.map(source => [source, topics.reduce((sum, topic) => sum + (topic.sources[source] ?? 0), 0)]));
}

/** Merge the daily activity of all topics into one series per local day, oldest first. */
function mergedDays(topics: Topic[]): TopicDay[] {
  const byDate = new Map<string, Partial<Record<Source, number>>>();
  for (const entry of topics.flatMap(topic => topic.daily)) {
    const counts = byDate.get(entry.date) ?? {};
    for (const source of sources) counts[source] = (counts[source] ?? 0) + (entry.counts[source] ?? 0);
    byDate.set(entry.date, counts);
  }
  return [...byDate.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([dateKey, counts]) => ({ date: dateKey, counts }));
}

/** Summarize what is discussed (topics) before what is trending, without counting missing data as zero. */
function DemoUserOverview() {
  const t = useT();
  const { data, query } = useAnalytics();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const trends = filterTrends(data.trends, data.items, new URLSearchParams('status=ALL'), data.topics);
  // Open trends only, best TrendScore first (plan v0.8 Q6: ended trends belong to the history, not the ranking).
  const leaderboard = filterTrends(data.trends, data.items, new URLSearchParams('sort=score'), data.topics).slice(0, 8);
  const rising = trends.filter(tr => tr.status === 'RISING'), highlight = rising[0];
  const highlightTopic = highlight ? data.topics.find(tp => tp.id === highlight.topic_id) : undefined;
  const topicCounts = countTopicsByLifecycle(data.topics);
  // Ranking only topics a run still continues, like the Topics list does by default.
  const largest = data.topics.filter(topic => topicLifecycle(topic) === 'ACTIVE').sort((a, b) => b.size - a.size).slice(0, 6);
  const posts = data.topics.reduce((sum, topic) => sum + topic.size, 0);
  const days = mergedDays(data.topics);
  return <>
    <PageHeading title="Insights" description="What is being discussed across the monitored sources, and which topics are trending." action={<span className="updated">{t('Last evaluation')} · {data.updated_at ? date(data.updated_at) : t('not evaluated yet')}</span>}/>
    <div className="stats-grid">
      <Stat label="Active topics" value={number(topicCounts.ACTIVE)} detail={inactiveTopicsLabel(topicCounts)}/>
      <Stat label="Posts in topics" value={number(posts)} detail="Posts that belong to a topic"/>
      <Stat label="Trend episodes" value={number(trends.length)} detail="All lifecycle states"/>
      <Stat label="Rising trends" value={number(rising.length)} detail="Currently in the RISING state"/>
    </div>
    <div className="two-col wide-left">
      <Panel title="Largest topics" description="Active topics with the most posts." action={<Link className="text-link" to="/admin/topics">{t('All topics')} <ArrowRight size={14}/></Link>}>
        {largest.length ? <ol className="topic-ranking">{largest.map(topic => <li key={topic.id}>
          <Link className="record-title" to={`/admin/topics/${topic.id}`}>{topicTitle(topic)}</Link>
          <SourceMix counts={topic.sources}/>
          <strong className="numeric">{number(topic.size)}</strong>
        </li>)}</ol> : data.topics.length ? <Empty title="No active topics" description="No run has continued any topic in the last day."/> : <Empty title="No topics yet" description="Topics appear after the first pipeline run with the Processing stage."/>}
      </Panel>
      <Panel title="Posts by source" description="Posts that belong to a topic, per platform."><SourceChart counts={sourceTotals(data.topics)}/><div className="panel-note">{t('Collection covers selected channels and keywords, not whole platforms.')}</div></Panel>
    </div>
    <Panel title="Posts per day" description="Publication day (UTC+7) of posts in all topics, by source.">{days.length ? <DailySourceBars days={days} height={260}/> : <Empty title="No dated posts"/>}</Panel>
    {trends.length ? <div className="two-col wide-left">
      <Panel title="Rising trend" action={<Link className="text-link" to="/admin/trends?status=RISING">{t('All rising')} <ArrowRight size={14}/></Link>}>
        {highlight ? <RecordCard as="div" className="spotlight" to={`/admin/trends/${highlight.id}`}>
          <div><Badge value={highlight.status}/><Link to={`/admin/trends/${highlight.id}`}><h2>{trendTitle(highlight, highlightTopic)}</h2></Link><p>{highlight.analysis?.summary || t('Not analyzed yet.')}</p></div>
          <div className="spotlight-score"><span>{trendScore(highlight) === null ? '—' : Math.round(trendScore(highlight)!)}</span><small>{t('Trend score')}</small><ActivityBars data={highlight.observations.map(o => ({ at: o.at, items: o.items }))}/></div>
        </RecordCard> : <Empty title="No rising trend" description="No trend is currently in the RISING state."/>}
      </Panel>
      <Panel title="Trend leaderboard" description="Open trends ranked by TrendScore: burst, velocity, spread, platform coverage and engagement (docs/trend.md section 12)."
        action={<Link className="text-link" to="/admin/trends">{t('All trends')} <ArrowRight size={14}/></Link>}>
        <TrendTable trends={leaderboard} topics={data.topics} compact empty={{ title: 'No open trend', description: 'Every trend has ended; the leaderboard lists open trends only.' }}/>
      </Panel>
    </div> : <Panel title="Trends"><Empty title="No trends yet" description={noTrendsYet}/></Panel>}
  </>;
}

/** Live Insights reads global aggregates; demo keeps the synthetic snapshot. */
export function UserOverview(){const {mode}=usePreferences();return mode==="hybrid"?<RemoteInsights/>:<DemoUserOverview/>;}
