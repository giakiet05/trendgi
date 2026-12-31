import { ArrowRight } from 'lucide-react';
import { Link, useParams } from 'react-router';
import { useAnalyticsDetail } from '../../data/analytics-queries';
import { trendRow } from '../../data/demo-lists';
import { sources, type Item, type Topic } from '../../data/contracts';
import { dailyTotals, isOpenTrend, topicName } from '../../data/topics';
import { Badge, BackLink, Empty, Facts, LevelText, PageHeading, Panel, QueryState, Stat } from '../../components/ui';
import { DailySourceBars, SourceChart } from '../../components/charts';
import { date, day, number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { AnalyticsListPage, AnalyticsRows, HideControl, RemovedBadge, TrendStatusBadge } from '../analytics/list';
import { DomainReview } from '../analytics/domains';
import { EngagementPanel, TopCommentsPanel } from '../analytics/engagement';
import { ActionHistory, ReanalyzeTopic, reasonName, RenameTopic } from '../analytics/manual-actions';
import { EvidenceCards, itemsOf } from '../analytics/parts';
import { TopicScraperKeywords } from '../scrapers/topic-keywords';
import { TopicPublicationPanel } from '../public-site/page';
import { ActivityTimeline, RunFigures, SpreadPanel } from './activity';
import { AnalysisHistory } from './analysis-history';
import { RemovedNotice, TopicChecks } from './checks';
import { TopicPartsPanel } from './parts';
import { StoryPanel, SuggestedActions } from './story';

/** What the LLM wrote about the topic, its fixed identity, and the grades of public reaction. */
function AnalysisPanel({ topic }: { topic: Topic }) {
  const t = useT(), analysis = topic.analysis;
  const graded = (value: string | null | undefined) => value ? <LevelText value={value}/> : <span className="muted">{t(analysis?.review_status === 'PENDING' ? 'Waiting for the next run' : 'Not analyzed yet')}</span>;
  return <Panel title="Analysis" description={analysis ? <Facts items={[<>{t('Written by')} <strong>{analysis.model}</strong></>, date(analysis.analyzed_at)]}/> : 'Not analyzed by LLM yet'}>
    {analysis ? <>
      {analysis.development && <p className="trend-now-headline">{analysis.development}</p>}
      {analysis.summary ? <p className="topic-summary">{analysis.summary}</p> : <p className="muted">{t('The model returned no summary for this topic.')}</p>}
    </> : <>
      <p className="muted body-copy">{t(topic.confirmed ? 'The LLM is off or has not written this topic yet.' : 'The LLM writes a topic after it confirms it as one story.')}</p>
      {topic.stale_unanalyzed && <p className="muted body-copy">{t('This topic did not appear in the latest completed run; its posts may have been merged into another topic and its counts reflect an earlier snapshot.')}</p>}
    </>}
    {topic.subject && <div className="detail-pair"><span>{t('Who or what')}</span><span>{topic.subject}</span></div>}
    {topic.matter && <div className="detail-pair"><span>{t('What it is about')}</span><span>{topic.matter}</span></div>}
    <DomainReview topic={topic}/>
    <div className="detail-pair"><span>{t('Sentiment')}</span>{graded(analysis?.sentiment)}</div>
    <div className="detail-pair"><span>{t('Media risk')}</span>{graded(analysis?.risk)}</div>
    {analysis?.risk && analysis.risk_reason && <p className="muted body-copy">{analysis.risk_reason}</p>}
    {analysis && analysis.entities.length > 0 && <><h3 className="section-label">{t('Entities')}</h3><div className="keyword-chips">{analysis.entities.map(entity => <span className="chip" key={entity}>{entity}</span>)}</div></>}
    {analysis && <SuggestedActions analysis={analysis}/>}
  </Panel>;
}

/** Posts the LLM chose to represent the topic, with the titles it gave them; left out when there are none. */
function PickedPosts({ topic, items }: { topic: Topic; items: Item[] }) {
  const selected = topic.analysis?.selected_posts ?? [];
  if (!selected.length) return null;
  const titles = Object.fromEntries(selected.map(post => [post.item_id, post.display_title]));
  return <Panel title="Posts picked by the LLM"><EvidenceCards items={itemsOf(items, selected.map(post => post.item_id))} titles={titles}/></Panel>;
}

/** Everything about one story: what it is, how it developed, how much it is discussed and when it was trending. */
export function TopicDetailPage() {
  const t = useT(), { id } = useParams(), { data, query } = useAnalyticsDetail('topics', id);
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const topic = data.topics.find(entry => entry.id === id);
  if (!topic) return <><BackLink to="/admin/topics">Topics</BackLink><Empty title="Topic not found"/></>;
  const name = topicName(topic), latest = topic.observations.at(-1), totals = dailyTotals(topic), peak = totals.length ? totals.indexOf(Math.max(...totals)) : -1;
  const trends = data.trends.filter(trend => trend.topic_id === topic.id).sort((a, b) => b.started_at.localeCompare(a.started_at)), open = trends.find(isOpenTrend);
  return <>
    <BackLink to="/admin/topics">Topics</BackLink>
    <PageHeading title={name} description={<Facts items={[<>{t('First seen')} <strong>{date(topic.created_at)}</strong></>, <>{t('Last seen')} <strong>{date(topic.last_seen_at)}</strong></>, topic.name_override && <>{t('Generated name')} <strong>{topic.name}</strong></>]}/>} action={<div className="badge-row">
      {topic.archived ? <span title={t('Made by the previous pipeline; kept for reading only.')}><Badge value="ARCHIVED">{t('Previous pipeline')}</Badge></span>
        : topic.removed ? <RemovedBadge reason={topic.removed.reason}/> : topic.lifecycle_status && topic.lifecycle_status !== 'ACTIVE' && <span title={t('No run has continued this topic for over a day (dormant) or eight days (archived).')}><Badge value={topic.lifecycle_status}>{t(topic.lifecycle_status === 'DORMANT' ? 'Dormant' : 'Archived')}</Badge></span>}
      {!topic.archived && !topic.confirmed && <Badge value="UNKNOWN">{t('Not confirmed by the LLM')}</Badge>}
      {open && <Link className="badge-link" to={`/admin/trends/${open.id}`}><TrendStatusBadge trend={open}/></Link>}
      {topic.hidden && <span title={topic.hidden.note || undefined}><Badge value="HIDDEN">{t('Hidden')}: {t(reasonName(topic.hidden.reason))}</Badge></span>}
      {!topic.removed && <HideControl topic={{ id: topic.id, name, hidden: topic.hidden }} variant="secondary"/>}<RenameTopic topic={topic}/>{!topic.archived && !topic.removed && <ReanalyzeTopic topic={topic}/>}
    </div>}/>
    <RemovedNotice topic={topic}/>
    <div className="stats-grid">
      <Stat label="Posts (24h)" value={number(latest?.posts_24h)} note={latest ? t('{count} posts in the 24 hours before', { count: number(latest.previous_posts_24h) }) : undefined}/>
      <Stat label="Posts" value={number(topic.size)} detail="All posts of the topic so far"/>
      <Stat label="Channels (24h)" value={number(latest?.channels_24h)} note={t('{count} of {total} sources', { count: latest ? Object.values(latest.sources_24h).filter(count => count > 0).length : '—', total: sources.length })}/>
      <Stat label="Busiest day" value={peak >= 0 ? day(topic.daily[peak].date) : '—'} note={peak >= 0 ? t('{count} posts published', { count: number(totals[peak]) }) : undefined}/>
    </div>
    <AnalysisPanel topic={topic}/>
    <TopicPartsPanel topic={topic} items={data.items}/>
    <StoryPanel topic={topic} trends={trends}/>
    <ActivityTimeline observations={topic.observations}/>
    <Panel title="Trends of this topic" description="Each time the topic was hot. A topic that heats up again gets a new trend."><AnalyticsRows collection="trends" rows={trends.map(trend => trendRow(trend, topic))} compact empty={{ title: 'No trends', description: 'This topic has not been hot enough to open a trend.' }}/></Panel>
    <SpreadPanel dynamics={topic.dynamics}/>
    <PickedPosts topic={topic} items={data.items}/>
    <RunFigures observations={topic.observations}/>
    <div className="two-col wide-left">
      <Panel title="Posts per day" description="By publication day (UTC+7) and source.">{topic.daily.length ? <DailySourceBars days={topic.daily}/> : <Empty title="No dated posts"/>}</Panel>
      <Panel title="Source mix" description="Posts of this topic per platform."><SourceChart counts={topic.sources}/></Panel>
    </div>
    <EngagementPanel engagement={topic.engagement} items={data.items}/>
    <TopCommentsPanel comments={topic.top_comments}/>
    <TopicScraperKeywords topicId={topic.id}/>
    {topic.anchor_ids.length > 0 && <Panel title="Anchor posts" description="Posts the topic's identity was written from. New clusters are compared with them."><EvidenceCards items={itemsOf(data.items, topic.anchor_ids)}/></Panel>}
    <Panel title="Representative posts" description="Posts nearest the centre of the topic."><EvidenceCards items={itemsOf(data.items, topic.representative_ids)}/></Panel>
    <Panel title="Random sample" description="Random members of the topic. Read them to judge whether it is one story."><EvidenceCards items={itemsOf(data.items, topic.sample_ids)}/></Panel>
    <TopicPublicationPanel topicId={topic.id} candidate={trends.length > 0}/>
    <AnalysisHistory topicId={topic.id}/>
    <TopicChecks topicId={topic.id}/>
    <ActionHistory subjectId={topic.id}/>
  </>;
}

/** Topics screen. */
export function TopicsPage() { return <AnalyticsListPage collection="topics"/>; }

/** Banner linking a trend to its topic, which holds the whole story. */
export function TopicBanner({ topic, topicId }: { topic?: Topic; topicId: string }) {
  const t = useT();
  return <div className="trend-topic-banner"><span className="trend-topic-label">{t('Topic')}</span>
    <Link to={`/admin/topics/${topicId}`} className="trend-topic-link"><span>{topic ? topicName(topic) : topicId}</span><ArrowRight size={14}/></Link>
    <small className="muted">{t('The story, its developments, sentiment and suggested actions are on the topic page.')}</small></div>;
}
