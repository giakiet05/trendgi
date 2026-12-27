import { ArrowRight } from 'lucide-react';
import { Link } from 'react-router';
import { useInsights } from '../../data/analytics-queries';
import { ActivityBars, DailySourceBars, SourceChart, SourceMix } from '../../components/charts';
import { Empty, Facts, LevelText, PageHeading, Panel, QueryState, Stat } from '../../components/ui';
import { AnalyticsRows, TrendStatusBadge } from '../analytics/list';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** What is discussed (topics) before what is trending, from global aggregates. */
export function UserOverview() {
  const t = useT(), { data, query } = useInsights();
  if (!data) return <><PageHeading title="Insights" description="What is being discussed across the monitored sources, and which topics are trending."/><QueryState query={query}>{null}</QueryState></>;
  const top = data.highlight;
  return <>
    <PageHeading title="Insights" description="What is being discussed across the monitored sources, and which topics are trending." action={<span className="updated">{t('Last evaluation')}: {data.updated_at ? date(data.updated_at) : t('not evaluated yet')}</span>}/>
    <div className="stats-grid">
      <Stat label="Active topics" value={number(data.counts.ACTIVE)} note={<Facts items={[t('{count} dormant', { count: number(data.counts.DORMANT) }), t('{count} archived', { count: number(data.counts.ARCHIVED) })]}/>}/>
      <Stat label="Posts in topics" value={number(data.posts)} detail="Posts that belong to a topic"/>
      <Stat label="Trends so far" value={number(data.trends)} detail="Open and ended"/>
      <Stat label="Rising trends" value={number(data.rising)} detail="More posts than the day before" note={data.emerging ? t('{count} more emerging', { count: number(data.emerging) }) : undefined}/>
    </div>
    <div className="two-col wide-left">
      <Panel title="Largest topics" description="Active topics with the most posts." action={<Link className="text-link" to="/admin/topics">{t('All topics')} <ArrowRight size={14}/></Link>}>
        {data.topics.length ? <ol className="topic-ranking">{data.topics.map(topic => <li key={topic.id}>
          <Link className="record-title" to={`/admin/topics/${topic.id}`}>{topic.name}</Link><SourceMix counts={topic.sources}/><strong className="numeric">{number(topic.size)}</strong>
        </li>)}</ol> : <Empty title="No topics yet" description="Topics appear after the first pipeline run with the Processing stage."/>}
      </Panel>
      <Panel title="Posts by source" description="Posts that belong to a topic, per platform."><SourceChart counts={data.sources}/><div className="panel-note">{t('Collection covers selected channels and keywords, not whole platforms.')}</div></Panel>
    </div>
    <Panel title="Posts per day" description="Publication day (UTC+7) of posts in all topics, by source.">{data.daily.length ? <DailySourceBars days={data.daily} height={260}/> : <Empty title="No dated posts"/>}</Panel>
    <Panel title="Hottest rising trend" action={<Link className="text-link" to="/admin/trends?status=RISING">{t('All rising')} <ArrowRight size={14}/></Link>}>
      {top ? <div className="spotlight">
        <div><TrendStatusBadge trend={top.row}/><Link to={`/admin/trends/${top.row.id}`}><h2>{top.row.name}</h2></Link><p>{top.summary || t('Not analyzed yet.')}</p></div>
        <div className="spotlight-score"><span>{number(top.row.posts_24h)}</span><small>{t('Posts (24h)')}</small><ActivityBars data={top.activity.map(run => ({ at: run.at, items: run.posts }))}/></div>
      </div> : <Empty title="No rising trend" description="No open trend is rising right now."/>}
    </Panel>
    <Panel title="Public reaction" description="Active topics by the reaction the LLM read in their posts.">{Object.keys(data.sentiment).length ? <div className="badge-row">{['POSITIVE', 'NEUTRAL', 'NEGATIVE'].filter(value => data.sentiment[value]).map(value => <span key={value}><LevelText value={value}/> {number(data.sentiment[value])}</span>)}</div> : <Empty title="Not graded yet" description="Reactions are graded when the LLM is on."/>}</Panel>
    <Panel title="Trend leaderboard" description="Open trends with the highest score." action={<Link className="text-link" to="/admin/trends">{t('All trends')} <ArrowRight size={14}/></Link>}>
      <AnalyticsRows collection="trends" rows={data.leaderboard} compact empty={{ title: 'No open trend', description: 'A trend opens when a topic has enough posts, channels and sources in 24 hours.' }}/>
    </Panel>
  </>;
}
