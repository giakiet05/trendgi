import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { request } from '../../data/client';
import { useActiveNamespace } from '../../data/analytics-api';
import type { Source, TopicDay } from '../../data/contracts';
import type { AnalyticsListItem } from '../../data/analytics-queries';
import { ActivityBars, DailySourceBars, SourceChart, SourceMix } from '../../components/charts';
import { Badge, Empty, PageHeading, Panel, QueryState, Stat } from '../../components/ui';
import { AnalyticsRows } from '../analytics/remote-list';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Global aggregate DTO avoids loading topic/trend detail to build the Insights dashboard. */
interface Insights { counts: Record<string, number>; posts: number; trends: number; rising: number; sources: Partial<Record<Source, number>>; daily: TopicDay[]; topics: AnalyticsListItem[]; leaderboard: AnalyticsListItem[]; updated_at: string | null; highlight: { row: AnalyticsListItem; summary: string | null; activity: { at: string; items: number }[] } | null }

/** Fetch bounded rankings and global aggregates independently of list and detail API queries. */
export function RemoteInsights() {
  const t = useT(), namespace = useActiveNamespace();
  const query = useQuery({ queryKey: ['analytics', 'insights', namespace], staleTime: 0, refetchOnWindowFocus: true, queryFn: async ({ signal }) => (await request<Insights>(`/api/v1/admin/analytics/insights${namespace ? `?namespace=${encodeURIComponent(namespace)}` : ''}`, { signal })).data });
  const data = query.data;
  return <><PageHeading title="Insights" description="What is being discussed across the monitored sources, and which topics are trending." action={<span>{t('Last evaluation')} · {data?.updated_at ? date(data.updated_at) : t('not evaluated yet')}</span>}/><QueryState query={query}>{data && <>
    <div className="stats-grid"><Stat label="Active topics" value={number(data.counts.ACTIVE)} detail={`${number(data.counts.DORMANT)} dormant · ${number(data.counts.ARCHIVED)} archived`}/><Stat label="Posts in topics" value={number(data.posts)} detail="Posts that belong to a topic"/><Stat label="Trend episodes" value={number(data.trends)} detail="All lifecycle states"/><Stat label="Rising trends" value={number(data.rising)} detail="Currently in the RISING state"/></div>
    <div className="two-col wide-left"><Panel title="Largest topics" description="Active topics with the most posts." action={<Link to="/admin/topics">{t('All topics')}</Link>}>{data.topics.length ? <ol className="topic-ranking">{data.topics.map(topic => <li key={topic.id}><Link className="record-title" to={`/admin/topics/${topic.id}`}>{topic.name}</Link><SourceMix counts={topic.sources}/><strong>{number(topic.size)}</strong></li>)}</ol> : <Empty title="No active topics"/>}</Panel><Panel title="Posts by source"><SourceChart counts={data.sources}/><div className="panel-note">{t('Collection covers selected channels and keywords, not whole platforms.')}</div></Panel></div>
    <Panel title="Posts per day" description="Publication day (UTC+7) of posts in all topics, by source.">{data.daily.length ? <DailySourceBars days={data.daily} height={260}/> : <Empty title="No dated posts"/>}</Panel>
    <Panel title="Rising trend" action={<Link to="/admin/trends?status=RISING">{t('All rising')}</Link>}>{data.highlight ? <div className="spotlight"><div><Badge value={data.highlight.row.status}/><Link to={`/admin/trends/${data.highlight.row.id}`}><h2>{data.highlight.row.name}</h2></Link><p>{data.highlight.summary || t('Not analyzed yet.')}</p></div><div className="spotlight-score"><span>{number(data.highlight.row.size)}</span><small>{t('Posts')}</small><ActivityBars data={data.highlight.activity}/></div></div> : <Empty title="No rising trend" description="No trend is currently in the RISING state."/>}</Panel>
    <Panel title="Trend leaderboard" description="Open trends ranked by lifecycle stage, multi-platform coverage, volume and engagement." action={<Link to="/admin/trends">{t('All trends')}</Link>}><AnalyticsRows collection="trends" rows={data.leaderboard}/></Panel>
  </>}</QueryState></>;
}
