import { usePreferences } from '../../app/context';
import { RemoteAnalyticsList } from '../analytics/remote-list';
import { useAnalyticsDetail } from '../../data/analytics-queries';
import { useState } from 'react';
import { Eye, EyeOff, Pencil } from 'lucide-react';
import { RecordRow } from '../../components/records';
import { Link, useParams } from 'react-router';
import { hideTopicAction, unhideTopicAction, useAnalytics, useAnalyticsAction, useUpdateTopicCategory } from '../../data/analytics-api';
import { sources, type Item, type Topic, type TopicCategory, type TopicLifecycle, type TopicTab, type Trend } from '../../data/contracts';
import { Badge, BackLink, Button, Empty, ErrorBox, Modal, PAGE_SIZE, PageHeading, Pagination, Panel, Stat, pageMeta, QueryState, statusNames } from '../../components/ui';
import { DailySourceBars, SourceChart, SourceMix, Sparkline } from '../../components/charts';
import { date, day, number, pageNumber, searchKey } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { useFilters } from '../../lib/hooks';
import { AnalyticsFilters, type SortOptions } from '../analytics/filters';
import { coherenceOdds, dailyTotals, DetectionPanel, EvidenceCards, KeywordChips, KeywordWeights, llmTopicCategory, noiseReason, QualityBadge, topicCategory, topicTitle } from '../analytics/parts';
import { openTrendOf, openTrendStatuses, TrendTable } from '../trends/pages';
import { ActionHistory, EditControls, hideReasons, ReasonModal, reasonName } from '../analytics/manual-actions';
import { AnalysisHistory } from './analysis-history';
import { TopicScraperKeywords } from '../scrapers/topic-keywords';
import { TopicPublicationPanel } from '../public-site/page';
import { DomainBadge, DomainReview, matchesDomain } from '../analytics/domains';
import { EngagementPanel } from '../analytics/engagement';

/** Status filter of the Topics tab: the status of the topic's open trend, or `NONE` for topics that are not trending. */
const topicTrendOptions: SortOptions = [['', 'All topics'], ...openTrendStatuses.map(status => [status, `Trend: ${statusNames[status]}`] as const), ['NONE', 'Not trending']];
const topicSortOptions: SortOptions = [['size', 'Most posts'], ['recent', 'Recently evaluated'], ['name', 'Name A–Z']];
const categoryChoices: { value: TopicCategory; label: string; hint: string }[] = [
  { value: 'EVENT', label: 'Event', hint: 'A specific event, news story, or discussion peak tied to a point in time (e.g. a concert, policy debate, or market shock).' },
  { value: 'GENERAL', label: 'General', hint: 'An ongoing broad subject or everyday interest without one specific event (e.g. general football, education, or business news).' },
  { value: 'NOISE', label: 'Noise', hint: 'Incoherent cluster, ads/commercial listings, or casual chit-chat — kept out of main topic lists.' },
];
/** Tab of the Topics screen: a category bucket, or `HIDDEN` for topics a human hid from those buckets. */
type TopicListTab = TopicTab | 'HIDDEN';
const tabLabels: Record<TopicListTab, string> = { EVENT: 'Events', GENERAL: 'General', NOISE: 'Noise', UNANALYZED: 'Unanalyzed', HIDDEN: 'Hidden' };
const tabHints: Record<TopicListTab, string> = {
  HIDDEN: 'Topics hidden by a reviewer (spam, duplicates, out of scope). They stay stored with their history; Unhide returns one to its category.',
  EVENT: 'Specific events or time-bound stories. Use Reclassify on any row—or open a topic—if the LLM mislabeled it.',
  GENERAL: 'Ongoing general subjects without a single event. Reclassify to Event if a cluster is actually a concrete story.',
  NOISE: 'Incoherent clusters, commercial ads, or casual chit-chat hidden from main lists. Reclassify to restore a valid topic.',
  UNANALYZED: 'Clusters waiting for the Analyze topics step. You can still classify them manually before the LLM runs.',
};

/**
 * Filter topics by search (name, LLM name and summary, keywords), source, open trend status and optional tab bucket,
 * then sort (largest first by default).
 * @param trends Trend episodes, used by the `status` param: an open trend status, or `NONE` for topics without an open trend.
 * @param params URL search params (`q`, `source`, `status`, `sort`, `tab`, `activity`, `domain`). `domain` keeps one
 * effective domain or `UNCLASSIFIED` (plan v0.9.1 3.13). `tab=HIDDEN` keeps only hidden topics,
 * a category tab keeps only visible topics of that category, and no tab keeps every topic. `activity` keeps one lifecycle
 * status (`ALL` or missing keeps every status).
 */
export function filterTopics(topics: Topic[], trends: Trend[], params: URLSearchParams): Topic[] {
  const query = searchKey(params.get('q') || ''), source = params.get('source') as Item['source'] | null, status = params.get('status');
  const activity = params.get('activity');
  const tab = params.get('tab') as TopicListTab | null;
  const matchesTab = (topic: Topic) => !tab || (tab === 'HIDDEN' ? Boolean(topic.hidden) : !topic.hidden && topicCategory(topic) === tab);
  const matchesTrend = (topic: Topic) => {
    if (!status) return true;
    const open = openTrendOf(topic.id, trends);
    return status === 'NONE' ? !open : open?.status === status;
  };
  const selected = topics.filter(topic => searchKey(`${topic.name} ${topic.analysis?.name ?? ''} ${topic.analysis?.summary ?? ''} ${topic.keywords.map(k => k.term).join(' ')}`).includes(query)
    && (!source || (topic.sources[source] ?? 0) > 0) && matchesTrend(topic) && matchesTab(topic) && matchesDomain(topic, params.get('domain'))
    && (!activity || activity === 'ALL' || topicLifecycle(topic) === activity));
  const sort = params.get('sort') || 'size';
  return selected.sort((a, b) => sort === 'name' ? topicTitle(a).localeCompare(topicTitle(b), 'vi')
    : sort === 'recent' ? (b.observations.at(-1)?.at || '').localeCompare(a.observations.at(-1)?.at || '') || b.size - a.size
    : b.size - a.size || topicTitle(a).localeCompare(topicTitle(b), 'vi'));
}

/** Lifecycle status of a topic; topics written before lifecycles existed count as ACTIVE. */
export function topicLifecycle(topic: Topic): TopicLifecycle {
  return topic.lifecycle_status ?? 'ACTIVE';
}

/**
 * Count topics per lifecycle status (plan v0.7 section 3.1, v0.8 V4).
 * @param topics Topics of one namespace.
 * @returns The number of ACTIVE, DORMANT and ARCHIVED topics; every status is present, zero when none.
 */
export function countTopicsByLifecycle(topics: Topic[]): Record<TopicLifecycle, number> {
  const counts: Record<TopicLifecycle, number> = { ACTIVE: 0, DORMANT: 0, ARCHIVED: 0 };
  for (const topic of topics) counts[topicLifecycle(topic)] += 1;
  return counts;
}

/**
 * Describe the topics that no run continues any more, for the detail line under an active-topic count.
 * @param counts Topic counts per lifecycle status.
 * @returns For example "3 dormant · 12 archived".
 */
export function inactiveTopicsLabel(counts: Record<TopicLifecycle, number>): string {
  return `${number(counts.DORMANT)} dormant · ${number(counts.ARCHIVED)} archived`;
}

/**
 * Badge linking a duplicate topic to the topic its posts moved into (plan v0.9.1 3.7, ADR-0044).
 * @param topic Topic shown on the detail page.
 * @returns The link badge, or null when the topic is not marked absorbed.
 */
export function AbsorbedBadgeLink({ topic }: { topic: Topic }) {
  const t = useT();
  if (!topic.absorbed_into) return null;
  const share = Math.round(topic.absorbed_into.share * 100);
  return <Link className="badge-link" to={`/admin/topics/${topic.absorbed_into.topic_id}`}
    title={t("{share}% of this topic's posts moved into another topic that covers the same story; open that topic.", { share })}>
    <Badge value="DORMANT">{t('Merged into another topic')}</Badge></Link>;
}

/** Badge of a topic's open trend that links to the episode; nothing when the topic is not trending. */
export function TrendBadgeLink({ trend }: { trend?: Trend }) {
  if (!trend) return null;
  return <Link className="badge-link" to={`/admin/trends/${trend.id}`} aria-label={`Trend ${statusNames[trend.status]}: ${trend.title}`}><Badge value={trend.status}/></Link>;
}

/**
 * Modal dialog for reclassifying one topic between Event, General, and Noise with explicit guidance per bucket.
 * @param topic Topic currently being reviewed, or null when closed.
 * @param onClose Callback invoked after saving, resetting, or dismissing the modal.
 */
function ReclassifyModal({ topic, onClose }: { topic: Topic | null; onClose: () => void }) {
  const t = useT();
  const updateCategory = useUpdateTopicCategory();
  const current = topic ? topicCategory(topic) : 'EVENT';
  const [selected, setSelected] = useState<TopicCategory>(current === 'UNANALYZED' ? 'EVENT' : current);
  if (!topic) return null;
  const llmBucket = llmTopicCategory(topic), overridden = Boolean(topic.category_override);
  const unchanged = current !== 'UNANALYZED' && selected === current;
  return <Modal
    open
    onOpenChange={open => { if (!open) onClose(); }}
    title="Reclassify topic"
    description={`${topicTitle(topic)} · ${topic.analysis ? t('LLM classified as {bucket}', { bucket: t(tabLabels[llmBucket]) }) : t('Not analyzed by LLM yet')}`}
  >
    <div className="category-options" role="radiogroup" aria-label={t('Choose topic category')}>
      {categoryChoices.map(choice => (
        <label key={choice.value} className={`category-option ${selected === choice.value ? 'selected' : ''}`}>
          <input type="radio" name="topic-category" value={choice.value} checked={selected === choice.value} onChange={() => setSelected(choice.value)}/>
          <div>
            <strong>{t(choice.label)}</strong>
            <p>{t(choice.hint)}</p>
          </div>
        </label>
      ))}
    </div>
    {updateCategory.error && <ErrorBox error={updateCategory.error}/>}
    <div className="modal-footer-split">
      <div>{overridden && <Button variant="ghost" busy={updateCategory.isPending} onClick={() => updateCategory.mutate({ topicId: topic.id, category: null }, { onSuccess: onClose })}>{t('Reset to LLM')}</Button>}</div>
      <div className="form-actions">
        <Button variant="secondary" disabled={updateCategory.isPending} onClick={onClose}>{t('Cancel')}</Button>
        <Button variant="primary" disabled={unchanged} busy={updateCategory.isPending} onClick={() => updateCategory.mutate({ topicId: topic.id, category: selected }, { onSuccess: onClose })}>{t('Save category')}</Button>
      </div>
    </div>
  </Modal>;
}

/**
 * Dialog that hides one topic from the category tabs with a reason and an optional note.
 * @param topic Topic to hide.
 * @param onClose Called after hiding or when the dialog is dismissed.
 */
function HideTopicModal({ topic, onClose }: { topic: Topic; onClose: () => void }) {
  const t = useT(), action = useAnalyticsAction();
  return <ReasonModal title="Hide topic" description={`${topicTitle(topic)} · ${t('moves to the Hidden tab and can be unhidden later.')}`} reasons={hideReasons}
    confirmLabel="Hide topic" busy={action.isPending} error={action.error} onClose={onClose}
    onConfirm={(reason, note) => action.mutate(hideTopicAction(topic.id, { reason, note }), { onSuccess: onClose })}/>;
}

/** Button that returns a hidden topic to its category tab. @param topic Hidden topic. */
function UnhideButton({ topic }: { topic: Topic }) {
  const t = useT(), action = useAnalyticsAction();
  return <Button variant="ghost" className="review-btn" busy={action.isPending} aria-label={`Unhide ${topicTitle(topic)}`} title={action.error instanceof Error ? action.error.message : t('Return this topic to its category tab')}
    onClick={() => action.mutate(unhideTopicAction(topic.id))}><Eye size={13}/>{t('Unhide')}</Button>;
}

/**
 * Topic rows with dedicated columns for cluster quality (or noise reason), trend status, volume, source mix,
 * daily sparkline, and explicit Reclassify / Hide actions (Unhide on the Hidden tab).
 * @param onHide Opens the Hide dialog for a topic; omitted hides the Hide button.
 */
export function TopicTable({ topics, trends, tab = 'EVENT', compact = false, onReview, onHide }: {
  topics: Topic[];
  trends: Trend[];
  tab?: TopicListTab;
  compact?: boolean;
  onReview?: (topic: Topic) => void;
  onHide?: (topic: Topic) => void;
}) {
  const t = useT();
  if (!topics.length) return <Empty title="No matching topics"/>;
  const isNoise = tab === 'NOISE', isHidden = tab === 'HIDDEN';
  return <div className="table-wrap"><table><thead><tr>
    <th>{t('Topic')}</th>
    {!compact && !isNoise && <th>{t('Domain')}</th>}
    {!compact && <th>{t(isNoise || isHidden ? 'Reason' : 'Quality')}</th>}
    {!compact && <th>{t('Trend')}</th>}
    <th className="numeric">{t('Posts')}</th>
    <th>{t('Sources')}</th>
    {!compact && <th>{t('Daily posts')}</th>}
    {!compact && onReview && <th>{t('Review')}</th>}
  </tr></thead><tbody>
    {topics.map(topic => {
      const openTrend = openTrendOf(topic.id, trends);
      return <RecordRow key={topic.id} to={`/admin/topics/${topic.id}`}>
        <td className="topic-cell">
          <Link className="record-title" to={`/admin/topics/${topic.id}`}>{topicTitle(topic)}</Link>
          <KeywordChips keywords={topic.analysis?.name ? topic.keywords : topic.keywords.slice(3)} limit={4}/>
        </td>
        {!compact && !isNoise && <td><DomainBadge topic={topic}/></td>}
        {!compact && <td>{isHidden ? <span title={topic.hidden?.note || undefined}><Badge value="HIDDEN">{t(reasonName(topic.hidden?.reason))}</Badge></span>
          : isNoise ? <Badge value="NOISE">{t(noiseReason(topic))}</Badge> : <QualityBadge analysis={topic.analysis}/>}</td>}
        {!compact && <td>{openTrend ? <TrendBadgeLink trend={openTrend}/> : <span className="muted">—</span>}</td>}
        <td className="numeric strong">{number(topic.size)}</td>
        <td className="mix-cell"><SourceMix counts={topic.sources}/></td>
        {!compact && <td><Sparkline values={dailyTotals(topic)} width={116}/></td>}
        {!compact && onReview && <td className="review-cell" onClick={e => e.stopPropagation()}>
          <div className="category-control">
            {isHidden ? <UnhideButton topic={topic}/> : <><Button
              variant="ghost"
              className="review-btn"
              aria-label={`Reclassify ${topicTitle(topic)}`}
              title={t('Move this topic between Event, General, and Noise')}
              onClick={() => onReview(topic)}
            >
              <Pencil size={13}/>{t('Reclassify')}
            </Button>
            {onHide && <Button variant="ghost" className="review-btn" aria-label={`Hide ${topicTitle(topic)}`} title={t('Hide this topic from the category tabs')} onClick={() => onHide(topic)}><EyeOff size={13}/>{t('Hide')}</Button>}
            {topic.category_override && <span className="reviewed-tag" title={t('Overridden by human · LLM: {bucket}', { bucket: t(tabLabels[llmTopicCategory(topic)]) })}>{t('Edited')}</span>}</>}
          </div>
        </td>}
      </RecordRow>;
    })}
  </tbody></table></div>;
}

/** Browse topics separated into Events, General, and Noise tabs (plus Unanalyzed only when present), with human category review. */
function DemoTopicsPage() {
  const t = useT(), { data, query } = useAnalytics(), filters = useFilters();
  const [reviewTopicId, setReviewTopicId] = useState<string | null>(null), [hideTopicId, setHideTopicId] = useState<string | null>(null);
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const baseParams = new URLSearchParams(filters.params);
  baseParams.delete('tab');
  // Topics no run continues any more stay stored; the list shows active ones unless another activity is chosen.
  if (!baseParams.get('activity')) baseParams.set('activity', 'ACTIVE');
  const baseFiltered = filterTopics(data.topics, data.trends, baseParams);
  const counts: Record<TopicListTab, number> = { EVENT: 0, GENERAL: 0, NOISE: 0, UNANALYZED: 0, HIDDEN: 0 };
  for (const topic of baseFiltered) counts[topic.hidden ? 'HIDDEN' : topicCategory(topic)]++;
  const totalUnanalyzed = data.topics.filter(tp => !tp.hidden && topicCategory(tp) === 'UNANALYZED').length;
  const visibleTabs: TopicListTab[] = totalUnanalyzed > 0 ? ['EVENT', 'GENERAL', 'NOISE', 'UNANALYZED', 'HIDDEN'] : ['EVENT', 'GENERAL', 'NOISE', 'HIDDEN'];
  const requestedTab = filters.params.get('tab') as TopicListTab | null;
  const activeTab: TopicListTab = requestedTab && visibleTabs.includes(requestedTab) ? requestedTab : 'EVENT';
  const filtered = baseFiltered.filter(topic => activeTab === 'HIDDEN' ? Boolean(topic.hidden) : !topic.hidden && topicCategory(topic) === activeTab);
  const page = pageNumber(filters.params.get('page'));
  const reviewTopic = reviewTopicId ? data.topics.find(tp => tp.id === reviewTopicId) ?? null : null;
  const hideTopic = hideTopicId ? data.topics.find(tp => tp.id === hideTopicId) : undefined;
  return <>
    <PageHeading title="Topics" description="Semantic clusters grouped into Events, General subjects, and Noise. Review or reclassify any topic without losing the original LLM judgement."/>
    <Panel>
      <div className="topic-tabs" role="tablist" aria-label={t('Topic categories')}>
        {visibleTabs.map(tab => (
          <button
            key={tab}
            type="button"
            role="tab"
            aria-selected={activeTab === tab}
            className={`topic-tab ${activeTab === tab ? 'active' : ''}`}
            onClick={() => filters.set('tab', tab === 'EVENT' ? '' : tab)}
          >
            <span>{t(tabLabels[tab])}</span>
            <span className="tab-count">{number(counts[tab])}</span>
          </button>
        ))}
      </div>
      <p className="tab-hint">{t(tabHints[activeTab])}</p>
      <AnalyticsFilters {...filters} statusOptions={topicTrendOptions} sortOptions={topicSortOptions} dates={false} activity domain/>
      {data.topics.length ? (
        <TopicTable
          topics={filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)}
          trends={data.trends}
          tab={activeTab}
          onReview={topic => setReviewTopicId(topic.id)}
          onHide={topic => setHideTopicId(topic.id)}
        />
      ) : <Empty title="No topics yet" description="Topics appear after the first pipeline run with the Processing stage."/>}
      <Pagination page={pageMeta(filtered.length, page)} onPage={value => filters.set('page', String(value))}/>
    </Panel>
    <ReclassifyModal key={reviewTopic?.id ?? 'closed'} topic={reviewTopic} onClose={() => setReviewTopicId(null)}/>
    {hideTopic && <HideTopicModal key={hideTopic.id} topic={hideTopic} onClose={() => setHideTopicId(null)}/>}
  </>;
}

/**
 * Hide / Unhide control of the topic detail page, with the hide reason and note when the topic is hidden.
 * @param topic Topic shown on the page.
 */
function VisibilityControl({ topic }: { topic: Topic }) {
  const t = useT(), [hiding, setHiding] = useState(false);
  if (topic.hidden) return <div className="badge-row">
    <span title={topic.hidden.note || undefined}><Badge value="HIDDEN">{t('Hidden')} · {t(reasonName(topic.hidden.reason))}</Badge></span>
    <UnhideButton topic={topic}/>
  </div>;
  return <>
    <Button variant="secondary" onClick={() => setHiding(true)}><EyeOff size={14}/>{t('Hide')}</Button>
    {hiding && <HideTopicModal topic={topic} onClose={() => setHiding(false)}/>}
  </>;
}

/** What the LLM read in the cluster (summary, coherence, scope) plus a guided Reclassify button that opens the review modal. */
function AnalysisPanel({ topic }: { topic: Topic }) {
  const t = useT(), [editing, setEditing] = useState(false);
  const analysis = topic.analysis;
  const effective = topicCategory(topic), llmBucket = llmTopicCategory(topic), overridden = Boolean(topic.category_override);
  const activeHint = categoryChoices.find(choice => choice.value === effective)?.hint ?? tabHints.UNANALYZED;
  return <>
    <Panel title="LLM analysis & review" description={analysis ? `${analysis.model} · ${date(analysis.analyzed_at)}` : 'Not analyzed by LLM yet'}>
      {analysis ? (
        <>
          {analysis.summary ? <p className="topic-summary">{analysis.summary}</p> : <p className="muted">{t('The model returned no summary for this topic.')}</p>}
          {(analysis.key_points?.length ?? 0) > 0 && <>
            <h3 className="section-label">{t('Key points')}</h3>
            <ul className="clean-list">{(analysis.key_points ?? []).map(point => <li key={point}>{point}</li>)}</ul>
          </>}
        </>
      ) : <p className="muted body-copy">{t('Topics receive an automatic name, summary, coherence and category check when the Analyze topics step runs. You can still classify it manually below.')}</p>}
      <div className="detail-pair">
        <span>{t('Category')}</span>
        <div className="category-review-col">
          <div className="category-review">
            {effective === 'UNANALYZED' ? <Badge value="UNKNOWN">{t('Unanalyzed')}</Badge> : <Badge value={effective}/>}
            <Button variant="ghost" className="review-btn" onClick={() => setEditing(true)} title={t('Move this topic between Event, General, and Noise')}><Pencil size={13}/>{t('Reclassify')}</Button>
            {overridden && <span className="reviewed-tag">{t('Edited')}</span>}
            <small className="muted">{overridden ? t('Human override · LLM: {bucket}', { bucket: t(tabLabels[llmBucket]) }) : t(analysis ? 'Classified by LLM' : 'Not classified yet')}</small>
          </div>
          <p className="category-hint">{t(activeHint)}</p>
        </div>
      </div>
      <DomainReview topic={topic}/>
      {analysis && <>
        <div className="detail-pair"><span>{t('Coherence')}</span>{analysis.coherence ? <Badge value={analysis.coherence}/> : <span className="muted">—</span>}</div>
        <div className="detail-pair"><span>{t('Probabilities')}</span><span>{coherenceOdds(analysis)}</span></div>
        <div className="detail-pair"><span>{t('LLM raw scope')}</span>{analysis.scope ? <Badge value={analysis.scope}/> : <span className="muted">—</span>}</div>
        {analysis.flagged && <p className="panel-note">{t('Flagged by the LLM ({reason}). Check the random sample or click Reclassify above if this is a valid subject.', { reason: t(noiseReason({ analysis, category_override: null })) })}</p>}
      </>}
    </Panel>
    <ReclassifyModal key={editing ? topic.id : 'closed'} topic={editing ? topic : null} onClose={() => setEditing(false)}/>
  </>;
}

/** Show what a topic is about (keywords, posts), how big it is and when it was discussed. */
export function TopicDetailPage() {
  const t = useT(), { id } = useParams(), { data, query } = useAnalyticsDetail('topics', id);
  if (!data) return <QueryState query={query}>{null}</QueryState>;
  const topic = data.topics.find(tp => tp.id === id);
  if (!topic) return <><BackLink to="/admin/topics">Topics</BackLink><Empty title="Topic not found" description="It may have disappeared in a later clustering run."/></>;
  const totals = dailyTotals(topic), peak = totals.length ? totals.indexOf(Math.max(...totals)) : -1;
  const itemsOf = (ids: string[]) => ids.map(itemId => data.items.find(item => item.id === itemId)).filter((item): item is Item => Boolean(item));
  const sourcesWithPosts = sources.filter(source => (topic.sources[source] ?? 0) > 0).length, openTrend = openTrendOf(topic.id, data.trends);
  const latest = topic.observations.at(-1);
  return <>
    <BackLink to="/admin/topics">Topics</BackLink>
    <PageHeading title={topicTitle(topic)} description={`${t('First discovered {time}', { time: date(topic.created_at) })}${topic.last_seen_at ? ` · ${t('last seen {time}', { time: date(topic.last_seen_at) })}` : ''}${topic.analysis?.name ? ` · ${t('keywords')}: ${topic.name}` : ''}${topic.embedding_model ? ` · embedding ${topic.embedding_model}` : ''}`} action={<div className="badge-row">{topicLifecycle(topic) !== 'ACTIVE' && <span title={t('No run has continued this topic for over a day (dormant) or eight days (archived).')}><Badge value={topicLifecycle(topic)}>{t(topicLifecycle(topic) === 'DORMANT' ? 'Dormant' : 'Archived')}</Badge></span>}<AbsorbedBadgeLink topic={topic}/><TrendBadgeLink trend={openTrend}/><VisibilityControl topic={topic}/><EditControls collection="topics" id={topic.id} shown={topicTitle(topic)} override={topic.name_override} requestedAt={topic.reanalyze_requested_at}/></div>}/>
    <div className="stats-grid">
      <Stat label="Posts" value={number(topic.size)} detail="Members in the latest clustering run"/>
      <Stat label="Sources" value={`${sourcesWithPosts} / ${sources.length}`} detail="Platforms with at least one post"/>
      <Stat label="Busiest day" value={peak >= 0 ? day(topic.daily[peak].date) : '—'} note={peak >= 0 ? t('{count} posts published', { count: number(totals[peak]) }) : undefined}/>
      <Stat label="Evaluations" value={number(topic.observations.length)} detail="Trend evaluations of this topic"/>
    </div>
    <AnalysisPanel topic={topic}/>
    <div className="two-col wide-left">
      <Panel title="Posts per day" description="By publication day (UTC+7) and source.">{topic.daily.length ? <DailySourceBars days={topic.daily}/> : <Empty title="No dated posts"/>}</Panel>
      <Panel title="Keywords" description="Most distinctive terms of the topic (c-TF-IDF)."><KeywordWeights keywords={topic.keywords}/></Panel>
    </div>
    <div className="two-col">
      <Panel title="Source mix" description="Posts of this topic per platform."><SourceChart counts={topic.sources}/></Panel>
      <DetectionPanel detection={latest?.detection} checkedAt={latest?.at} fallback={latest ? { status: latest.status, items: latest.items, note: latest.coverage } : undefined}/>
    </div>
    <EngagementPanel engagement={topic.engagement} items={data.items} scope="topic"/>
    <TopicScraperKeywords topicId={topic.id}/>
    <Panel title="Trend episodes"><TrendTable trends={data.trends.filter(t => t.topic_id === topic.id)} topics={[topic]} compact empty={{ title: 'No trend episodes', description: 'This topic has not been detected as trending.' }}/></Panel>
    <Panel title="Representative posts" description="Posts nearest the centre of the topic."><EvidenceCards items={itemsOf(topic.representative_ids)}/></Panel>
    <Panel title="Random sample" description="Random members of the topic. Read them to judge whether the topic is coherent."><EvidenceCards items={itemsOf(topic.sample_ids)}/></Panel>
    <TopicPublicationPanel topicId={topic.id}/>
    <AnalysisHistory topicId={topic.id}/>
    <ActionHistory subjectId={topic.id}/>
  </>;
}

/** Select the server-paginated live view while preserving isolated demo behavior. */
export function TopicsPage(){const {mode}=usePreferences();return mode==="hybrid"?<RemoteAnalyticsList collection="topics"/>:<DemoTopicsPage/>;}
