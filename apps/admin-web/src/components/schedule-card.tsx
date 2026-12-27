import { useState, type ReactNode } from 'react';
import { CalendarClock, RotateCcw, Save } from 'lucide-react';
import { Button, ErrorBox, Field } from './ui';
import { date } from '../lib/format';
import { useT } from '../lib/i18n';

/** Intervals offered by the form; each divides a day, so slots repeat at the same times daily. */
export const INTERVAL_CHOICES = [60, 120, 180, 240, 360, 480, 720, 1440];

/** How many run times the card lists before summarizing the rest. */
const SHOWN_SLOTS = 12;

/** A stored schedule as the card shows it: first run of the day, interval, timezone and the next due run. */
export interface ScheduleView { enabled: boolean; anchor_time: string; interval_minutes: number; timezone: string; next_run_at: string | null }

/** The values the card edits in place; `scope` is only used when the card has a scope select. */
export interface ScheduleEdit { anchor_time: string; interval_minutes: number; scope?: string }

/** An optional select edited and saved together with the times, e.g. the target scope of a scraper. */
export interface ScheduleScope { label: string; value: string; options: { value: string; label: string }[] }

/**
 * Run times of one day: the anchor, then every interval until midnight (the rule of `internal/schedule`).
 *
 * @param anchor First run of the day as HH:mm.
 * @param intervalMinutes Minutes between runs; 1440 or more means once a day.
 * @returns HH:mm times in order, or an empty list for an invalid anchor or interval.
 */
export function daySlots(anchor: string, intervalMinutes: number): string[] {
  const match = /^(\d{2}):(\d{2})$/.exec(anchor);
  if (!match || !Number.isFinite(intervalMinutes) || intervalMinutes < 1) return [];
  const slots: string[] = [];
  for (let minute = Number(match[1]) * 60 + Number(match[2]); minute < 1440; minute += intervalMinutes) {
    slots.push(`${String(Math.floor(minute / 60)).padStart(2, '0')}:${String(minute % 60).padStart(2, '0')}`);
  }
  return slots;
}

/**
 * Readable interval, e.g. "6 hours", "90 minutes" or "Once a day".
 *
 * @param minutes Interval in minutes.
 * @returns Label used in the select and the summary.
 */
export function intervalLabel(minutes: number): string {
  if (minutes >= 1440) return 'Once a day';
  if (minutes % 60 === 0) return minutes === 60 ? '1 hour' : `${minutes / 60} hours`;
  return `${minutes} minutes`;
}

/**
 * Shared schedule card of Processing, Scrapers and Backup (plan v0.9 section 3.8): the first run, interval,
 * run times of the day and next run are visible at once and edited in place. The on/off switch saves on
 * click; times are saved only with the card's Save, which appears with Cancel once something changed, so a
 * half-typed time never becomes a stored revision that the scheduler acts on.
 *
 * @param title Card heading.
 * @param description Optional line under the heading.
 * @param schedule Stored schedule, or undefined while loading.
 * @param switchLabel Accessible name of the on/off switch.
 * @param offText What "off" means for this schedule.
 * @param fixedInterval When true the schedule runs once a day and the interval is not editable (Backup).
 * @param scope Optional select saved with the times.
 * @param readOnly Hide every control (viewer role).
 * @param busy A save or toggle is in flight; controls are disabled.
 * @param error Error of the last save or toggle.
 * @param onToggle Saves the switch immediately.
 * @param onSave Saves the edited times; resolve to close the edit, reject to keep it.
 * @param children Extra content under the schedule, e.g. a related switch.
 */
export function ScheduleCard({ title, description, schedule, switchLabel, offText, fixedInterval = false, scope, readOnly = false, busy, error, onToggle, onSave, children }: {
  title: string; description?: string; schedule: ScheduleView | undefined; switchLabel: string; offText: string; fixedInterval?: boolean;
  scope?: ScheduleScope; readOnly?: boolean; busy: boolean; error: unknown; onToggle: (enabled: boolean) => void; onSave: (edit: ScheduleEdit) => Promise<unknown>; children?: ReactNode;
}) {
  // Edits stay null until the user changes something, so a schedule changed elsewhere is shown as stored.
  const t = useT();
  const [edits, setEdits] = useState<ScheduleEdit | null>(null);
  const stored: ScheduleEdit | null = schedule ? { anchor_time: schedule.anchor_time, interval_minutes: schedule.interval_minutes, scope: scope?.value } : null;
  const draft = edits ?? stored;
  const dirty = Boolean(edits && stored && (edits.anchor_time !== stored.anchor_time || edits.interval_minutes !== stored.interval_minutes || edits.scope !== stored.scope));
  const valid = Boolean(draft && /^\d{2}:\d{2}$/.test(draft.anchor_time));
  const change = (patch: Partial<ScheduleEdit>) => { if (draft) setEdits({ ...draft, ...patch }); };
  /** Save the draft; the edit closes only when the save succeeds. */
  async function save() {
    if (!draft || !valid) return;
    try { await onSave(draft); setEdits(null); } catch { /* The parent shows the error through `error`; keep the draft to retry. */ }
  }
  const slots = draft ? daySlots(draft.anchor_time, draft.interval_minutes) : [];
  const choices = draft && !INTERVAL_CHOICES.includes(draft.interval_minutes) ? [...INTERVAL_CHOICES, draft.interval_minutes].sort((a, b) => a - b) : INTERVAL_CHOICES;
  return <section className={`panel schedule-card ${schedule?.enabled ? 'on' : ''}`} aria-label={t(title)}>
    <div className="panel-heading">
      <div><h2 className="with-icon"><CalendarClock size={16}/>{t(title)}</h2>{description && <p>{t(description)}</p>}</div>
      {schedule && (readOnly
        ? <span className="muted">{t(schedule.enabled ? 'On' : 'Off')}</span>
        : <label className="switch"><input type="checkbox" role="switch" aria-label={t(switchLabel)} checked={schedule.enabled} disabled={busy} onChange={event => onToggle(event.target.checked)}/><span aria-hidden="true"/>{t(schedule.enabled ? 'On' : 'Off')}</label>)}
    </div>
    {!schedule || !draft ? <p className="muted">{t('Loading schedule…')}</p> : <>
      <div className="schedule-fields">
        <Field label={fixedInterval ? 'Daily run time' : 'First run each day'}>
          <input type="time" value={draft.anchor_time} disabled={readOnly || busy} onChange={event => change({ anchor_time: event.target.value })}/>
        </Field>
        <Field label="Repeat every">{fixedInterval
          ? <input value={t('Once a day')} disabled readOnly/>
          : <select value={draft.interval_minutes} disabled={readOnly || busy} onChange={event => change({ interval_minutes: Number(event.target.value) })}>
            {choices.map(minutes => <option key={minutes} value={minutes}>{t(intervalLabel(minutes))}</option>)}
          </select>}
        </Field>
        {scope && <Field label={scope.label}><select value={draft.scope ?? scope.value} disabled={readOnly || busy} onChange={event => change({ scope: event.target.value })}>
          {scope.options.map(option => <option key={option.value} value={option.value}>{t(option.label)}</option>)}
        </select></Field>}
      </div>
      <div className="schedule-summary">
        <div><span className="muted">{t('Runs at')}</span> <strong>{slots.length ? slots.slice(0, SHOWN_SLOTS).join(', ') : '—'}</strong>
          {slots.length > SHOWN_SLOTS && <span className="muted"> {t('and {count} more', { count: slots.length - SHOWN_SLOTS })}</span>} <span className="muted">({schedule.timezone})</span></div>
        <div><span className="muted">{t('Next run')}</span> {schedule.enabled
          ? <strong>{schedule.next_run_at ? date(schedule.next_run_at) : '—'}</strong>
          : <span>{t(offText)}</span>}{dirty && <small className="muted block">{t('from the saved times until you save')}</small>}</div>
      </div>
      {dirty && !readOnly && <div className="form-actions">
        <Button variant="secondary" disabled={busy} onClick={() => setEdits(null)}><RotateCcw size={15}/>{t('Cancel')}</Button>
        <Button busy={busy} disabled={!valid} onClick={() => { void save(); }}><Save size={15}/>{t('Save schedule')}</Button>
      </div>}
      <ErrorBox error={error}/>
      {children}
    </>}
  </section>;
}
