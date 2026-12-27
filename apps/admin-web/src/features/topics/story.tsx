import { useState } from 'react';
import { ArrowDownUp } from 'lucide-react';
import type { StoryEvent, Topic, Trend } from '../../data/contracts';
import { Badge, Button, Empty, Facts, Panel, statusNames, toneOf } from '../../components/ui';
import { TrendStatusBadge } from '../analytics/list';
import { date } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** UTC+7 offset in milliseconds; event dates are Vietnamese calendar days. */
const VN_OFFSET_MS = 7 * 60 * 60 * 1000;

/** One row of the story: something that happened, or a trend of the topic opening or ending. */
export type StoryEntry =
  | { kind: 'event'; key: string; at: number; event: StoryEvent; isNew: boolean }
  | { kind: 'opened' | 'ended'; key: string; at: number; time: string; trend: Pick<Trend, 'id' | 'status' | 'ended_at'> };

/** Format a YYYY-MM-DD day as dd/MM/yyyy. */
export function dayText(day: string): string { return day.split('-').reverse().join('/'); }

/**
 * Put a topic's developments and the start and end of its trends in one time order. A development sits on its own day,
 * or when it was first recorded if the posts gave no day.
 * @param events Developments of the topic.
 * @param trends Trends of the topic.
 * @returns Entries, oldest first.
 */
export function buildStory(events: StoryEvent[], trends: Pick<Trend, 'id' | 'status' | 'started_at' | 'ended_at'>[]): StoryEntry[] {
  const latest = events.reduce((max, event) => event.first_seen_at > max ? event.first_seen_at : max, '');
  const several = new Set(events.map(event => event.first_seen_run_id)).size > 1;
  const entries: StoryEntry[] = events.map((event, index) => {
    const start = event.date ? Date.parse(`${event.date}T00:00:00Z`) - VN_OFFSET_MS : Number.NaN;
    return { kind: 'event', key: `event-${index}`, at: Number.isNaN(start) ? Date.parse(event.first_seen_at) : start, event, isNew: several && event.first_seen_at === latest };
  });
  for (const trend of trends) {
    entries.push({ kind: 'opened', key: `opened-${trend.id}`, at: Date.parse(trend.started_at), time: trend.started_at, trend });
    if (trend.ended_at) entries.push({ kind: 'ended', key: `ended-${trend.id}`, at: Date.parse(trend.ended_at), time: trend.ended_at, trend });
  }
  return entries.sort((a, b) => a.at - b.at);
}

/** One row of the story timeline. */
function StoryRow({ entry }: { entry: StoryEntry }) {
  const t = useT();
  if (entry.kind === 'event') return <li className="development-row event">
    <span className="development-when">{entry.event.date ? dayText(entry.event.date) : t('Undated')}</span>
    <span className={`development-dot ${entry.event.major ? 'milestone' : ''}`} aria-hidden="true"/>
    <div className="development-body">
      <p>{entry.event.major ? <strong>{entry.event.text}</strong> : entry.event.text}</p>
      <small className="muted"><Facts items={[entry.isNew && <strong className="development-new">{t('New')}</strong>, t('Recorded {time}', { time: date(entry.event.first_seen_at) })]}/></small>
    </div>
  </li>;
  return <li className="development-row status">
    <span className="development-when">{date(entry.time)}</span>
    <span className="development-dot status" aria-hidden="true"/>
    <div className="development-body badge-row">{entry.kind === 'opened' ? <Badge value="EMERGING">{t('Trend opened')}</Badge> : <TrendStatusBadge trend={entry.trend}/>}</div>
  </li>;
}

/** Panel with the topic's story: what happened and when it was trending, newest first by default. */
export function StoryPanel({ topic, trends }: { topic: Pick<Topic, 'events'>; trends: Trend[] }) {
  const t = useT(), [newest, setNewest] = useState(true), story = buildStory(topic.events, trends);
  const entries = newest ? [...story].reverse() : story;
  return <Panel title="Development" description="What happened in this story, each development once, with the times its trends opened and ended. Bold: major developments."
    action={entries.length > 1 ? <Button variant="secondary" onClick={() => setNewest(!newest)}><ArrowDownUp size={13}/>{t(newest ? 'Newest first' : 'Oldest first')}</Button> : undefined}>
    {topic.events.length || entries.length ? <ol className="development-list">{entries.map(entry => <StoryRow key={entry.key} entry={entry}/>)}</ol>
      : <Empty title="No development yet" description="Developments appear after the LLM analyzes this topic."/>}
  </Panel>;
}

const stanceHeadings: Record<string, string> = {
  RIDE: 'Recommended to ride this trend', CAUTIOUS: 'Proceed with caution', AVOID: 'Avoid for brand safety',
  MONITOR: 'Routine monitoring', WATCH: 'Watch closely', INTERVENE: 'Early warning / intervention needed',
};

/** Suggested actions for the two audiences: stance, reason and concrete steps. @param analysis Analysis holding both guidances. */
export function SuggestedActions({ analysis }: { analysis: Pick<NonNullable<Topic['analysis']>, 'marketing' | 'social_management'> }) {
  const [tab, setTab] = useState<'marketing' | 'social_management'>('marketing'), t = useT();
  if (!analysis.marketing && !analysis.social_management) return null;
  const active = analysis[tab], stance = active?.stance ?? null;
  return <div className="guidance-section">
    <h3 className="section-label">{t('Suggested actions')}</h3>
    <div className="step-tabs sub-tabs" role="tablist" aria-label={t('Suggested action audiences')}>
      <button type="button" role="tab" aria-selected={tab === 'marketing'} className={tab === 'marketing' ? 'selected' : ''} onClick={() => setTab('marketing')}>{t('Marketing')}</button>
      <button type="button" role="tab" aria-selected={tab === 'social_management'} className={tab === 'social_management' ? 'selected' : ''} onClick={() => setTab('social_management')}>{t('Social management')}</button>
    </div>
    {active ? <div className="guidance-box" role="tabpanel">
      {(stance || active.rationale) && <div className={`guidance-callout tone-${toneOf(stance)}`}>
        {stance && <div className="guidance-callout-head"><strong>{t(stanceHeadings[stance] ?? statusNames[stance] ?? stance)}</strong></div>}
        {active.rationale && <p className="body-copy guidance-rationale">{active.rationale}</p>}
      </div>}
      {active.actions.length > 0 && <ul className="clean-list action-list">{active.actions.map(text => <li key={text}>{text}</li>)}</ul>}
    </div> : <p className="muted">{t('No guidance available for this audience.')}</p>}
  </div>;
}
