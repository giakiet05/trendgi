import { useState } from 'react';
import { ArrowDownUp, Pencil, RotateCcw, Trash2 } from 'lucide-react';
import { deleteEventAction, editEventAction, restoreEventAction, useAnalyticsAction } from '../../data/analytics-api';
import type { StoryEvent, StoryEventValue, Topic, Trend } from '../../data/contracts';
import { Badge, Button, CheckField, Empty, ErrorBox, Facts, Field, Modal, Notice, Panel, statusNames, toneOf } from '../../components/ui';
import { TrendStatusBadge } from '../analytics/list';
import { ReanalyzeTopic } from '../analytics/manual-actions';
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
  const entries: StoryEntry[] = events.map(event => {
    const start = event.date ? Date.parse(`${event.date}T00:00:00Z`) - VN_OFFSET_MS : Number.NaN;
    return { kind: 'event', key: `event-${event.id}`, at: Number.isNaN(start) ? Date.parse(event.first_seen_at) : start, event, isNew: several && event.first_seen_at === latest };
  });
  for (const trend of trends) {
    entries.push({ kind: 'opened', key: `opened-${trend.id}`, at: Date.parse(trend.started_at), time: trend.started_at, trend });
    if (trend.ended_at) entries.push({ kind: 'ended', key: `ended-${trend.id}`, at: Date.parse(trend.ended_at), time: trend.ended_at, trend });
  }
  return entries.sort((a, b) => a.at - b.at);
}

/** What the buttons of a development do; without them the timeline is read-only. */
type EventActions = { busy: boolean; onEdit: (event: StoryEvent) => void; onDelete: (event: StoryEvent) => void; onRestore: (event: StoryEvent) => void };

/** What happened on one Vietnamese calendar day. */
export type StoryDay = { day: string; entries: StoryEntry[] };

/**
 * Gather the story by Vietnamese calendar day, as readers see it on the public site. Within a day the major developments
 * come first, then the others, then the trend changes.
 * @param entries Entries, oldest first.
 * @returns Days, oldest first.
 */
export function groupByDay(entries: StoryEntry[]): StoryDay[] {
  const days = new Map<string, StoryEntry[]>(), rank = (entry: StoryEntry) => entry.kind !== 'event' ? 2 : entry.event.major ? 0 : 1;
  for (const entry of entries) {
    const day = new Date(entry.at + VN_OFFSET_MS).toISOString().slice(0, 10);
    days.set(day, [...days.get(day) ?? [], entry]);
  }
  return [...days].map(([day, held]) => ({ day, entries: held.sort((a, b) => rank(a) - rank(b)) }));
}

/** One development or trend change inside its day. @param entry Development or trend change. @param actions Buttons shown on a development. */
function StoryItem({ entry, actions }: { entry: StoryEntry; actions: EventActions }) {
  const t = useT();
  if (entry.kind !== 'event') return <li className="development-item status">
    <span className="badge-row">{entry.kind === 'opened' ? <Badge value="EMERGING">{t('Trend opened')}</Badge> : <TrendStatusBadge trend={entry.trend}/>}<small className="muted">{date(entry.time)}</small></span>
  </li>;
  const { event } = entry, marks = [entry.isNew && <strong className="development-new">{t('New')}</strong>, event.original && <strong>{t('Edited')}</strong>, !event.date && t('Undated')];
  return <li className="development-item">
    <div className="development-body">
      <p title={t('Recorded {time}', { time: date(event.first_seen_at) })}>{event.major ? <strong>{event.text}</strong> : event.text}</p>
      {marks.some(Boolean) && <small className="muted"><Facts items={marks}/></small>}
    </div>
    <div className="development-actions">
      {event.original && <Button variant="ghost" className="icon-button" title={t('Use the recorded version')} aria-label={t('Use the recorded version')} disabled={actions.busy} onClick={() => actions.onRestore(event)}><RotateCcw size={14}/></Button>}
      <Button variant="ghost" className="icon-button" title={t('Edit')} aria-label={t('Edit development')} disabled={actions.busy} onClick={() => actions.onEdit(event)}><Pencil size={14}/></Button>
      <Button variant="ghost" className="icon-button danger-icon" title={t('Delete')} aria-label={t('Delete development')} disabled={actions.busy} onClick={() => actions.onDelete(event)}><Trash2 size={14}/></Button>
    </div>
  </li>;
}

/**
 * Dialog changing the text, day and weight of one development.
 * @param event Development as shown now.
 * @param busy Whether the change is being sent.
 * @param error Error of the last attempt.
 * @param onSave Called with the new values.
 * @param onClose Called when the dialog is dismissed.
 */
function EventDialog({ event, busy, error, onSave, onClose }: { event: StoryEvent; busy: boolean; error: unknown; onSave: (value: StoryEventValue) => void; onClose: () => void }) {
  const t = useT(), [text, setText] = useState(event.text), [day, setDay] = useState(event.date ?? ''), [major, setMajor] = useState(event.major);
  return <Modal open onOpenChange={open => { if (!open) onClose(); }} title="Edit this development" description="Your version replaces the recorded one everywhere, also on the public site. Runs cannot change it back.">
    <Field label="What happened"><textarea rows={4} maxLength={300} value={text} onChange={change => setText(change.target.value)}/></Field>
    <div className="form-grid">
      <Field label="Day" hint="Leave empty when the day is unknown."><input type="date" value={day} onChange={change => setDay(change.target.value)}/></Field>
      <CheckField label="Major development" value={major} onChange={setMajor}/>
    </div>
    {event.original && <div className="field"><small>{t('Recorded version')}</small><p className="body-copy">{event.original.text}</p></div>}
    <ErrorBox error={error}/>
    <div className="form-actions">
      <Button variant="secondary" disabled={busy} onClick={onClose}>{t('Cancel')}</Button>
      <Button busy={busy} disabled={!text.trim() || (text.trim() === event.text && (day || null) === event.date && major === event.major)} onClick={() => onSave({ date: day || null, text, major })}>{t('Save')}</Button>
    </div>
  </Modal>;
}

/**
 * Panel with the topic's story: what happened and when it was trending, newest first by default. A user can correct,
 * delete and bring back single developments.
 * @param topic Topic with its developments.
 * @param trends Trends of the topic.
 */
export function StoryPanel({ topic, trends }: { topic: Pick<Topic, 'id' | 'events' | 'deleted_events' | 'archived' | 'removed' | 'reanalyze_requested_at'>; trends: Trend[] }) {
  const t = useT(), [newest, setNewest] = useState(true), story = groupByDay(buildStory(topic.events, trends));
  const change = useAnalyticsAction(), [editing, setEditing] = useState<StoryEvent | null>(null), [changed, setChanged] = useState(false);
  const done = { onSuccess: () => { setChanged(true); setEditing(null); } };
  const actions: EventActions = { busy: change.isPending, onEdit: event => { change.reset(); setEditing(event); },
    onDelete: event => change.mutate(deleteEventAction(topic.id, event), done), onRestore: event => change.mutate(restoreEventAction(topic.id, event), done) };
  const days = newest ? [...story].reverse() : story;
  return <Panel title="Development" description="What happened in this story, each development once, with the times its trends opened and ended. Bold: major developments."
    action={days.length > 1 ? <Button variant="secondary" onClick={() => setNewest(!newest)}><ArrowDownUp size={13}/>{t(newest ? 'Newest first' : 'Oldest first')}</Button> : undefined}>
    {changed && !topic.archived && !topic.removed && <Notice><p>{t('The summary was written before this change and may still tell the old version.')}</p><ReanalyzeTopic topic={topic}/></Notice>}
    {!editing && <ErrorBox error={change.error}/>}
    {days.length ? <ol className="development-list">{days.map(({ day, entries }) => <li key={day} className="development-row">
      <span className="development-when">{dayText(day)}</span>
      <span className={`development-dot ${entries.some(entry => entry.kind === 'event' && entry.event.major) ? 'milestone' : ''}`} aria-hidden="true"/>
      <ul className="development-day">{entries.map(entry => <StoryItem key={entry.key} entry={entry} actions={actions}/>)}</ul>
    </li>)}</ol>
      : <Empty title="No development yet" description="Developments appear after the LLM analyzes this topic."/>}
    {topic.deleted_events.length > 0 && <details className="tech-details"><summary>{t('Deleted developments ({count})', { count: topic.deleted_events.length })}</summary>
      <ul className="clean-list deleted-developments">{topic.deleted_events.map(event => <li key={event.id}>
        <span className="development-when">{event.date ? dayText(event.date) : t('Undated')}</span><span>{event.text}</span>
        <Button variant="secondary" disabled={change.isPending} onClick={() => actions.onRestore(event)}><RotateCcw size={13}/>{t('Restore')}</Button>
      </li>)}</ul></details>}
    {editing && <EventDialog key={editing.id} event={editing} busy={change.isPending} error={change.error} onClose={() => setEditing(null)}
      onSave={value => change.mutate(editEventAction(topic.id, editing, value), done)}/>}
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
