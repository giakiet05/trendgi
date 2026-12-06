import { useState } from 'react';
import { ArrowDownUp } from 'lucide-react';
import { useTrendAnalyses } from '../../data/analytics-api';
import type { TrendAnalysisRecord } from '../../data/contracts';
import { Badge, Button, Empty, Panel, QueryState } from '../../components/ui';
import { usePreferences } from '../../app/context';
import { date } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Readable reason a trend was analyzed again. */
const reasonText: Record<string, string> = {
  'new or changed': 'New or updated',
  requested: 'Requested by a user',
};

/** Maximum analyses shown before collapsing intermediate runs behind a toggle. */
const COLLAPSE_THRESHOLD = 6;

/** Number of most recent analyses kept visible alongside the opening analysis when collapsed. */
const RECENT_VISIBLE_COUNT = 4;

/** Chronological display order for the story timeline. */
export type TimelineOrder = 'newest' | 'oldest';

/** Change flags comparing one analysis record against the immediately preceding chronological record. */
export interface StoryStepChange {
  titleChanged: boolean;
  onStoryChanged: boolean;
  statusChanged: boolean;
}

/** One analysis enriched with its chronological index, change flags, and milestone status. */
export interface TimelineEntry {
  analysis: TrendAnalysisRecord;
  index: number;
  change: StoryStepChange;
  milestone: boolean;
}

/**
 * Resolves the headline shown for a timeline step: the step's development line (plan v0.9.1 3.17), else the
 * model's headline of older analyses, else the trend title.
 *
 * @param analysis One stored trend analysis record.
 * @returns The display headline, or null when none is present.
 */
export function stepHeadline(analysis: TrendAnalysisRecord): string | null {
  const development = analysis.development?.trim();
  if (development) return development;
  const fresh = analysis.model_title?.trim();
  if (fresh) return fresh;
  const locked = analysis.title?.trim();
  return locked || null;
}

/**
 * Detects which timeline steps introduced a new headline, status, or story-alignment verdict.
 *
 * @param analyses Trend analysis history ordered oldest first.
 * @returns Parallel array of change flags for each step.
 */
export function storyChanges(analyses: TrendAnalysisRecord[]): StoryStepChange[] {
  return analyses.map((analysis, index) => {
    if (index === 0) return { titleChanged: false, onStoryChanged: false, statusChanged: false };
    const previous = analyses[index - 1];
    const currentTitle = stepHeadline(analysis);
    const previousTitle = stepHeadline(previous);
    const titleChanged = Boolean(currentTitle && previousTitle && currentTitle !== previousTitle);
    const onStoryChanged = Boolean(analysis.on_story && previous.on_story && analysis.on_story !== previous.on_story);
    const statusChanged = Boolean(analysis.status && previous.status && analysis.status !== previous.status);
    return { titleChanged, onStoryChanged, statusChanged };
  });
}

/**
 * Builds enriched timeline entries (oldest first), marking opening, latest, and change steps as milestones.
 *
 * @param analyses Trend analysis history ordered oldest first.
 * @returns Enriched entries in chronological order.
 */
export function buildTimelineEntries(analyses: TrendAnalysisRecord[]): TimelineEntry[] {
  const changes = storyChanges(analyses);
  return analyses.map((analysis, index) => {
    const change = changes[index];
    const milestone = index === 0 || index === analyses.length - 1 ||
      change.titleChanged || change.onStoryChanged || change.statusChanged;
    return { analysis, index, change, milestone };
  });
}

/**
 * Splits timeline entries into visible items and a collapsed middle count when history exceeds the threshold.
 *
 * @param entries Enriched entries ordered oldest first.
 * @param order Display order (`newest` puts the latest step first; `oldest` puts the opening step first).
 * @param showAll When true, returns every entry without collapsing.
 * @returns Leading entries, hidden middle count, and trailing entries (the opening step in newest-first mode).
 */
export function selectVisibleEntries(
  entries: TimelineEntry[],
  order: TimelineOrder,
  showAll: boolean,
): { head: TimelineEntry[]; hiddenCount: number; tail: TimelineEntry[] } {
  if (showAll || entries.length <= COLLAPSE_THRESHOLD) {
    const ordered = order === 'newest' ? [...entries].reverse() : entries;
    return { head: ordered, hiddenCount: 0, tail: [] };
  }
  const opening = entries[0];
  const recent = entries.slice(-RECENT_VISIBLE_COUNT);
  const hiddenCount = entries.length - 1 - RECENT_VISIBLE_COUNT;
  if (order === 'newest') {
    return { head: [...recent].reverse(), hiddenCount, tail: [opening] };
  }
  return { head: [opening], hiddenCount, tail: recent };
}

/** Renders one timeline step; non-milestone intermediate steps collapse into a compact expandable row. */
function TimelineStep({ entry }: { entry: TimelineEntry }) {
  const t = useT();
  const { analysis, change, milestone } = entry;
  const { titleChanged, onStoryChanged } = change;
  const drifted = analysis.on_story === 'DRIFTED' || analysis.on_story === 'ABSORBED';
  const highlighted = titleChanged || onStoryChanged;
  const dotClass = drifted ? 'story-dot drifted' : highlighted ? 'story-dot changed' : 'story-dot';
  const stepClass = drifted ? 'story-step drifted' : highlighted ? 'story-step changed' : 'story-step';
  const headline = stepHeadline(analysis);

  if (!milestone) {
    return <li className={`${stepClass} compact`}>
      <span className={dotClass} aria-hidden="true"/>
      <details className="story-step-body story-step-compact">
        <summary className="story-compact-summary">
          <time className="story-step-time">{date(analysis.evaluated_at)}</time>
          <span className="badge-row">
            {analysis.status && <Badge value={analysis.status}/>}
            {analysis.on_story && <Badge value={analysis.on_story}/>}
          </span>
          <span className="story-compact-title">{headline ?? '—'}</span>
          <small className="muted story-step-reason">{t(reasonText[analysis.reason] ?? analysis.reason)}</small>
        </summary>
        <div className="story-compact-body">
          {analysis.summary && <p className="story-step-summary">{analysis.summary}</p>}
          {analysis.key_events.length > 0 && <ul className="clean-list event-list">
            {analysis.key_events.map(event => <li key={event}>{event}</li>)}
          </ul>}
        </div>
      </details>
    </li>;
  }

  return <li className={stepClass}>
    <span className={dotClass} aria-hidden="true"/>
    <div className="story-step-body">
      <div className="story-step-head">
        <time className="story-step-time">{date(analysis.evaluated_at)}</time>
        <div className="badge-row">
          {analysis.status && <Badge value={analysis.status}/>}
          {analysis.on_story && <Badge value={analysis.on_story}/>}
          {analysis.risk && <Badge value={analysis.risk}/>}
          {analysis.sentiment_choice && <Badge value={analysis.sentiment_choice}/>}
        </div>
        <small className="muted story-step-reason">{t(reasonText[analysis.reason] ?? analysis.reason)}</small>
      </div>
      <div className="story-step-title-row">
        <strong className="story-step-title">{headline ?? '—'}</strong>
        {titleChanged && <span className="story-change-tag">{t('Headline updated')}</span>}
        {onStoryChanged && <span className="story-change-tag">{t('Alignment changed')}</span>}
      </div>
      {analysis.summary && <p className="story-step-summary">{analysis.summary}</p>}
      {analysis.key_events.length > 0 && <details className="story-step-events">
        <summary>{t('Key events')} ({analysis.key_events.length})</summary>
        <ul className="clean-list event-list">
          {analysis.key_events.map(event => <li key={event}>{event}</li>)}
        </ul>
      </details>}
    </div>
  </li>;
}

/** Vertical story timeline with milestone expansion and collapsed middle runs. */
export function StoryTimelineList({ analyses, order = 'newest' }: { analyses: TrendAnalysisRecord[]; order?: TimelineOrder }) {
  const t = useT();
  const [showAll, setShowAll] = useState(false);
  if (!analyses.length) {
    return <Empty title="No analysis history" description="Analyses are recorded for each run that evaluates this trend; older trends only show their latest analysis."/>;
  }
  const entries = buildTimelineEntries(analyses);
  const canCollapse = entries.length > COLLAPSE_THRESHOLD;
  const { head, hiddenCount, tail } = selectVisibleEntries(entries, order, showAll);
  return <>
    <ol className="story-timeline">
      {head.map(entry => <TimelineStep key={entry.analysis.run_id} entry={entry}/>)}
      {hiddenCount > 0 && <li className="story-step story-step-gap">
        <span className="story-dot gap" aria-hidden="true"/>
        <button type="button" className="story-expand-btn" onClick={() => setShowAll(true)}>
          {t(hiddenCount === 1 ? 'Show {count} earlier analysis' : 'Show {count} earlier analyses', { count: hiddenCount })}
        </button>
      </li>}
      {tail.map(entry => <TimelineStep key={entry.analysis.run_id} entry={entry}/>)}
    </ol>
    {canCollapse && showAll && <div className="story-timeline-footer">
      <button type="button" className="story-expand-btn" onClick={() => setShowAll(false)}>
        {t('Collapse earlier analyses')}
      </button>
    </div>}
  </>;
}

/**
 * Panel showing the story timeline of a trend across LLM analyses (plan v0.9 3.17).
 * Defaults to newest first with a toggle to switch to oldest first; hybrid mode only.
 *
 * @param trendId Trend identifier.
 */
export function StoryTimeline({ trendId }: { trendId: string }) {
  const t = useT(), { mode } = usePreferences();
  const [order, setOrder] = useState<TimelineOrder>('newest');
  const query = useTrendAnalyses(trendId);
  if (mode !== 'hybrid') return null;
  const toggle = (query.data?.length ?? 0) > 1
    ? <Button variant="secondary" onClick={() => setOrder(current => (current === 'newest' ? 'oldest' : 'newest'))}>
        <ArrowDownUp size={13}/>{t(order === 'newest' ? 'Newest first' : 'Oldest first')}
      </Button>
    : undefined;
  return <Panel
    title="Story timeline"
    description="Key milestones from each LLM analysis of this trend. Repeated intermediate runs stay compact until clicked."
    action={toggle}
  >
    <QueryState query={query}>{query.data && <StoryTimelineList analyses={query.data} order={order}/>}</QueryState>
  </Panel>;
}
