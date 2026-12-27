import { useState } from 'react';
import { Ban, Check, RotateCcw, X } from 'lucide-react';
import { useParams } from 'react-router';
import { dismissTrendAction, labelTrendAction, restoreTrendAction, useAnalyticsAction } from '../../data/analytics-api';
import { useAnalyticsDetail } from '../../data/analytics-queries';
import { trendRow } from '../../data/demo-lists';
import { sources, type Trend, type TrendEndReason, type TrendLabelValue } from '../../data/contracts';
import { topicDomain, topicName } from '../../data/topics';
import { Badge, BackLink, Button, Empty, ErrorBox, LevelText, PageHeading, Panel, QueryState, Stat } from '../../components/ui';
import { SourceChart } from '../../components/charts';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { AnalyticsListPage, AnalyticsRows, TrendStatusBadge } from '../analytics/list';
import { DomainName } from '../analytics/domains';
import { ActionHistory, dismissReasons, ReasonModal, reasonName } from '../analytics/manual-actions';
import { ActivityTimeline, openingText, RunFigures } from '../topics/activity';
import { TopicBanner } from '../topics/pages';

const labelChoices: { value: TrendLabelValue; text: string; icon: typeof Check }[] = [{ value: 'CONFIRMED', text: 'Confirm', icon: Check }, { value: 'FALSE_ALARM', text: 'False alarm', icon: X }];

/** Why a trend ended, in plain words. */
const endText: Record<TrendEndReason, string> = {
  COOLED_DOWN: 'Too few posts for several runs in a row.',
  TOPIC_HIDDEN: 'A reviewer hid the topic.',
  TOPIC_REMOVED: 'The review step took the topic down because its posts were no longer about its story.',
  TOPIC_MERGED: 'The topic was merged into another one that already had an open trend.',
  ARCHIVED: 'Closed when the pipeline was replaced.',
};

/**
 * Human review of a trend: Confirm / False alarm label toggles (clicking the active one clears it), and Dismiss or,
 * for a trend a user dismissed, Restore with the dismissal reason.
 * @param trend Trend shown on the detail page.
 */
export function TrendReview({ trend }: { trend: Trend }) {
  const t = useT(), label = useAnalyticsAction(), visibility = useAnalyticsAction(), [dismissing, setDismissing] = useState(false);
  return <Panel title="Review" description="Label the trend for evaluation, or dismiss it if it is not a real trend. Every action is kept in the history and can be undone.">
    <div className="detail-pair"><span>{t('Label')}</span><div className="badge-row" role="group" aria-label={t('Trend label')}>
      {labelChoices.map(({ value, text, icon: Icon }) => {
        const active = trend.label?.value === value;
        return <Button key={value} variant={active ? 'primary' : 'secondary'} aria-pressed={active} disabled={label.isPending}
          onClick={() => label.mutate(labelTrendAction(trend.id, active ? null : value))}><Icon size={14}/>{t(text)}</Button>;
      })}
      {trend.label && <small className="muted">{t('Labelled {time}', { time: date(trend.label.at) })}</small>}
    </div></div>
    <div className="detail-pair"><span>{t('Dismissal')}</span><div className="badge-row">
      {trend.status === 'DISMISSED' ? <>
        <Badge value="DISMISSED">{t('Dismissed by user')} · {t(reasonName(trend.dismissal?.reason))}</Badge>
        {trend.dismissal?.note && <small className="muted">{trend.dismissal.note}</small>}
        <Button variant="secondary" busy={visibility.isPending} onClick={() => visibility.mutate(restoreTrendAction(trend.id))}><RotateCcw size={14}/>{t('Restore')}</Button>
      </> : <Button variant="danger" onClick={() => setDismissing(true)}><Ban size={14}/>{t('Dismiss')}</Button>}
    </div></div>
    {!dismissing && Boolean(label.error || visibility.error) && <ErrorBox error={label.error || visibility.error}/>}
    {dismissing && <ReasonModal title="Dismiss trend" description="The trend moves to Dismissed and keeps its current status for Restore." reasons={dismissReasons}
      confirmLabel="Dismiss trend" busy={visibility.isPending} error={visibility.error} onClose={() => setDismissing(false)}
      onConfirm={(reason, note) => visibility.mutate(dismissTrendAction(trend.id, { reason, note }), { onSuccess: () => setDismissing(false) })}/>}
  </Panel>;
}

/** Figures of one hot spell: why it opened, how it moved run by run and why it ended. The story is on the topic page. */
export function TrendDetailPage() {
  const { id } = useParams(), { data, query } = useAnalyticsDetail('trends', id), t = useT();
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const trend = data.trends.find(entry => entry.id === id);
  if (!trend) return <><BackLink to="/admin/trends">Trends</BackLink><Empty title="Trend not found" description="It may belong to another data series."/></>;
  const topic = data.topics.find(entry => entry.id === trend.topic_id), summary = topic?.analysis?.summary ?? trend.summary;
  const others = data.trends.filter(entry => entry.topic_id === trend.topic_id && entry.id !== trend.id).sort((a, b) => b.started_at.localeCompare(a.started_at));
  return <>
    <BackLink to="/admin/trends">Trends</BackLink>
    <PageHeading title={topic ? topicName(topic) : trend.name} description={[t('Opened {time}', { time: date(trend.started_at) }), trend.ended_at ? t('Ended {time}', { time: date(trend.ended_at) }) : null, trend.observed_at ? t('Last observed {time} (UTC+7)', { time: date(trend.observed_at) }) : null].filter(Boolean).join(' · ')}
      action={<div className="badge-row"><TrendStatusBadge trend={trend}/><DomainName domain={topic ? topicDomain(topic) : trend.domain}/>{trend.label && <Badge value={trend.label.value}/>}</div>}/>
    <TopicBanner topic={topic} topicId={trend.topic_id}/>
    {summary && <Panel title="Summary"><p className="body-copy analysis-summary">{summary}</p></Panel>}
    <div className="stats-grid">
      <Stat label="Posts (24h)" value={number(trend.posts_24h)} note={t('{count} posts in the 24 hours before', { count: number(trend.previous_posts_24h) })}/>
      <Stat label="Peak" value={number(trend.peak_posts)} note={trend.peak_at ? t('Posts in 24 hours, at {time}', { time: date(trend.peak_at) }) : undefined}/>
      <Stat label="Channels (24h)" value={number(trend.channels_24h)} note={t('{count} of {total} sources', { count: Object.values(trend.sources_24h).filter(count => count > 0).length, total: sources.length })}/>
      <Stat label="Media risk" value={<LevelText value={topic?.analysis?.risk ?? trend.risk}/>} detail="From the topic's analysis" note={topic?.analysis?.risk ? topic.analysis.risk_reason ?? undefined : undefined}/>
    </div>
    <ActivityTimeline observations={trend.observations}/>
    <div className="two-col">
      <Panel title="Why it opened and ended">
        <div className="detail-pair"><span>{t('Opened')}</span><span>{trend.open_reason ? t(openingText[trend.open_reason]) : t('Not recorded')}</span></div>
        {trend.open_threshold != null && <div className="detail-pair"><span>{t('Posts needed in 24 hours')}</span><span>{number(trend.open_threshold)}</span></div>}
        <div className="detail-pair"><span>{t('Ended')}</span><span>{trend.end_reason ? t(endText[trend.end_reason] ?? trend.end_reason) : t(trend.status === 'DISMISSED' ? 'Dismissed by user' : 'Still open')}</span></div>
        {!trend.ended_at && trend.low_streak > 0 && <p className="panel-note">{t('Below the closing level for {count} runs in a row.', { count: number(trend.low_streak) })}</p>}
      </Panel>
      <Panel title="Sources in 24 hours"><SourceChart counts={trend.sources_24h}/><div className="panel-note">{t('Collection covers selected channels and keywords, not whole platforms.')}</div></Panel>
    </div>
    <RunFigures observations={trend.observations}/>
    <TrendReview trend={trend}/>
    <Panel title="Other trends of this topic"><AnalyticsRows collection="trends" rows={others.map(entry => trendRow(entry, topic))} compact empty={{ title: 'No other trends' }}/></Panel>
    <ActionHistory subjectId={trend.id}/>
  </>;
}

/** Trends screen. */
export function TrendsPage() { return <AnalyticsListPage collection="trends"/>; }
