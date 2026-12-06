import { useState } from 'react';
import { ArrowDownUp } from 'lucide-react';
import { useTrendAnalyses } from '../../data/analytics-api';
import type { StoryEvent, Trend, TrendAnalysisRecord, TrendObservation } from '../../data/contracts';
import { Badge, Button, Empty, Panel } from '../../components/ui';
import { usePreferences } from '../../app/context';
import { date } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** UTC+7 offset in milliseconds; event dates are Vietnamese calendar days. */
const VN_OFFSET_MS = 7 * 60 * 60 * 1000;

/** One row of the merged development timeline. */
export type DevelopmentEntry =
  | { kind: 'event'; key: string; at: number; day: string | null; text: string; firstSeenAt: string; isNew: boolean }
  | { kind: 'analysis'; key: string; at: number; evaluatedAt: string; status: string; development: string | null; onStory: string | null; number: number }
  | { kind: 'status'; key: string; at: number; observedAt: string; status: string };

/**
 * Start of a Vietnamese calendar day in epoch milliseconds.
 * @param day Day as YYYY-MM-DD.
 * @returns Epoch milliseconds of 00:00 UTC+7 that day, or NaN for a malformed day.
 */
function dayStart(day: string): number {
  return Date.parse(`${day}T00:00:00Z`) - VN_OFFSET_MS;
}

/**
 * Format a YYYY-MM-DD day as dd/MM/yyyy.
 * @param day Day as YYYY-MM-DD.
 * @returns The formatted day.
 */
export function dayText(day: string): string {
  const [year, month, dayOfMonth] = day.split('-');
  return `${dayOfMonth}/${month}/${year}`;
}

/**
 * Merge a trend's story events, its analyses and its status changes into one chronological timeline (plan v0.9.1 3.18).
 *
 * An event is placed on its own day, but never before the analysis preceding the one that first recorded it: that
 * earlier analysis did not see it, so it most likely happened after. An undated event sits just before the analysis
 * that recorded it. A status change from detection appears only when no analysis was made at that time, since an
 * analysis row already shows its status.
 *
 * @param events Story events of the trend, oldest first.
 * @param analyses Analysis history of the trend, in any order.
 * @param observations Detection observations of the trend, oldest first.
 * @returns Timeline entries, oldest first.
 */
export function buildDevelopment(events: StoryEvent[], analyses: TrendAnalysisRecord[], observations: TrendObservation[] = []): DevelopmentEntry[] {
  const ordered = [...analyses].sort((a, b) => a.evaluated_at.localeCompare(b.evaluated_at));
  const latestRun = ordered.at(-1)?.run_id;
  const previousOf = new Map<string, number>();
  ordered.forEach((analysis, index) => { if (index > 0) previousOf.set(analysis.run_id, Date.parse(ordered[index - 1].evaluated_at)); });
  const entries: DevelopmentEntry[] = events.map((event, index) => {
    const seen = Date.parse(event.first_seen_at);
    const floor = (previousOf.get(event.first_seen_run_id) ?? Number.NEGATIVE_INFINITY) + 1;
    const start = event.date ? dayStart(event.date) : Number.NaN;
    const at = Number.isNaN(start) ? seen - 1 : Math.min(Math.max(start, floor), seen - 1);
    return { kind: 'event', key: `event-${index}`, at, day: event.date, text: event.text, firstSeenAt: event.first_seen_at,
      isNew: ordered.length > 1 && event.first_seen_run_id === latestRun };
  });
  ordered.forEach((analysis, index) => entries.push({ kind: 'analysis', key: `analysis-${analysis.run_id}`, at: Date.parse(analysis.evaluated_at),
    evaluatedAt: analysis.evaluated_at, status: analysis.status, development: analysis.development?.trim() || null, onStory: analysis.on_story, number: index + 1 }));
  const analyzedAt = new Set(ordered.map(analysis => Date.parse(analysis.evaluated_at)));
  observations.forEach((observation, index) => {
    const at = Date.parse(observation.at);
    if (index === 0 || observation.status === observations[index - 1].status || analyzedAt.has(at)) return;
    entries.push({ kind: 'status', key: `status-${observation.at}`, at, observedAt: observation.at, status: observation.status });
  });
  const rank = { event: 0, analysis: 1, status: 2 } as const;
  return entries.sort((a, b) => a.at - b.at || rank[a.kind] - rank[b.kind]);
}

/** Renders one timeline row: a dated event, an analysis milestone or a status change. */
function DevelopmentRow({ entry }: { entry: DevelopmentEntry }) {
  const t = useT();
  if (entry.kind === 'event') {
    return <li className="development-row event">
      <span className="development-when">{entry.day ? dayText(entry.day) : t('Undated')}</span>
      <span className="development-dot" aria-hidden="true"/>
      <div className="development-body">
        <p>{entry.text}</p>
        <small className="muted">{entry.isNew && <strong className="development-new">{t('New')} · </strong>}{t('Recorded by the analysis of {time}', { time: date(entry.firstSeenAt) })}</small>
      </div>
    </li>;
  }
  if (entry.kind === 'analysis') {
    return <li className="development-row milestone">
      <span className="development-when">{date(entry.evaluatedAt)}</span>
      <span className="development-dot milestone" aria-hidden="true"/>
      <div className="development-body development-card">
        <div className="badge-row"><Badge value={entry.status}/>{entry.onStory && <Badge value={entry.onStory}/>}<small className="muted">{t(entry.number === 1 ? 'Opening analysis' : 'Analysis {n}', { n: entry.number })}</small></div>
        {entry.development && <p className="development-headline">{entry.development}</p>}
      </div>
    </li>;
  }
  return <li className="development-row status">
    <span className="development-when">{date(entry.observedAt)}</span>
    <span className="development-dot status" aria-hidden="true"/>
    <div className="development-body badge-row"><Badge value={entry.status}/><small className="muted">{t('Status changed by detection, no new analysis')}</small></div>
  </li>;
}

/** Display order of the development timeline. */
export type DevelopmentOrder = 'newest' | 'oldest';

/**
 * Merged development timeline of a trend; a list without the panel so it can be tested on its own.
 * @param trend Trend shown; its `story_events` and observations feed the timeline.
 * @param analyses Analysis history of the trend.
 * @param order `newest` puts the latest development first (default); `oldest` reads the story from its start.
 */
export function DevelopmentList({ trend, analyses, order = 'newest' }: { trend: Pick<Trend, 'story_events' | 'observations' | 'analysis'>; analyses: TrendAnalysisRecord[]; order?: DevelopmentOrder }) {
  const t = useT();
  const events = trend.story_events ?? [];
  if (!events.length) {
    // Trends analyzed before story events existed only have the latest analysis's rewritten list.
    const legacy = trend.analysis?.key_events ?? [];
    if (!legacy.length) return <Empty title="No development yet" description="Developments appear after the trend is analyzed."/>;
    return <>
      <p className="panel-note">{t('This trend was analyzed before developments were merged; these are the key events of its latest analysis.')}</p>
      <ul className="clean-list event-list">{legacy.map(event => <li key={event}>{event}</li>)}</ul>
    </>;
  }
  const entries = buildDevelopment(events, analyses, trend.observations);
  return <ol className="development-list">
    {(order === 'newest' ? entries.reverse() : entries).map(entry => <DevelopmentRow key={entry.key} entry={entry}/>)}
  </ol>;
}

/**
 * Panel "Development": the trend's story as one timeline merged from every analysis (plan v0.9.1 3.18).
 * The analysis history is only fetched in hybrid mode; demo data shows the events without analysis milestones.
 * @param trend Trend shown.
 */
export function StoryDevelopment({ trend }: { trend: Trend }) {
  const { mode } = usePreferences(), t = useT();
  const [order, setOrder] = useState<DevelopmentOrder>('newest');
  const query = useTrendAnalyses(trend.id);
  const analyses = mode === 'hybrid' ? query.data ?? [] : [];
  const toggle = (trend.story_events?.length ?? 0) > 1
    ? <Button variant="secondary" onClick={() => setOrder(current => (current === 'newest' ? 'oldest' : 'newest'))}>
        <ArrowDownUp size={13}/>{t(order === 'newest' ? 'Newest first' : 'Oldest first')}
      </Button>
    : undefined;
  return <Panel title="Development" description="Developments merged from every analysis of this trend, repeats removed, in time order. Analyses and status changes sit where they happened." action={toggle}>
    <DevelopmentList trend={trend} analyses={analyses} order={order}/>
  </Panel>;
}
