import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarClock, Pencil } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { Button, ErrorBox, Field, Modal } from '../../components/ui';
import { describeSchedule, scheduleApi, type IngestScheduleInput } from '../../data/schedule-api';
import type { IngestSchedule } from '../../data/contracts';
import { date } from '../../lib/format';

/** Intervals offered by the form; each divides a day, so slots repeat at the same times daily. */
export const INTERVAL_CHOICES = [60, 120, 180, 240, 360, 480, 720, 1440];

/**
 * Automatic INGEST schedule (plan v0.6, U6): on/off switch, the slots and the next run, editable without a restart.
 *
 * Demo mode schedules nothing, so the bar only says so.
 */
export function IngestScheduleBar() {
  const { mode } = usePreferences(), client = useQueryClient(), key = ['pipeline', mode, 'schedule'];
  const query = useQuery({ queryKey: key, queryFn: ({ signal }) => scheduleApi(mode).get(signal), enabled: mode !== 'demo' });
  const [editing, setEditing] = useState(false);
  const save = useMutation({
    mutationFn: ({ revision, next }: { revision: number; next: IngestScheduleInput }) => scheduleApi(mode).update(revision, next),
    onSuccess: saved => { client.setQueryData(key, saved); setEditing(false); },
    onError: () => { void client.invalidateQueries({ queryKey: key }); },
  });
  if (mode === 'demo') return <section className="schedule-bar" aria-label="Automatic ingest"><CalendarClock size={18}/><div className="schedule-text"><strong>Automatic ingest</strong><span>Runs on the server only; switch to live data to see the schedule.</span></div></section>;
  const schedule = query.data;
  const toggle = (enabled: boolean) => schedule && save.mutate({ revision: schedule.revision, next: { ...inputOf(schedule), enabled } });
  return <section className={`schedule-bar ${schedule?.enabled ? 'on' : ''}`} aria-label="Automatic ingest">
    <CalendarClock size={18}/>
    <div className="schedule-text">
      <strong>Automatic ingest</strong>
      <span>{!schedule ? (query.isPending ? 'Loading schedule…' : 'Schedule unavailable.')
        : schedule.enabled ? <>{describeSchedule(schedule)} ({schedule.timezone}) · next run <strong>{date(schedule.next_run_at)}</strong></>
          : <>Off: no INGEST run starts on its own. Saved slots: {describeSchedule(schedule).toLowerCase()}.</>}</span>
    </div>
    {schedule && <>
      <label className="switch">
        <input type="checkbox" role="switch" aria-label="Automatic ingest on" checked={schedule.enabled} disabled={save.isPending} onChange={event => toggle(event.target.checked)}/>
        <span aria-hidden="true"/>{schedule.enabled ? 'On' : 'Off'}
      </label>
      <Button variant="secondary" disabled={save.isPending} onClick={() => { save.reset(); setEditing(true); }}><Pencil size={14}/>Edit schedule</Button>
    </>}
    {(query.error || (!editing && save.error)) && <div className="schedule-error"><ErrorBox error={query.error ?? save.error}/></div>}
    {schedule && <Modal open={editing} onOpenChange={value => { if (!save.isPending) setEditing(value); }} title="Automatic ingest schedule" description="Runs start at the first time each day, then at every interval until midnight. Changes apply within 30 seconds; a slot already due is skipped.">
      <ScheduleForm schedule={schedule} busy={save.isPending} error={save.error} onSave={next => save.mutate({ revision: schedule.revision, next })} onClose={() => setEditing(false)}/>
    </Modal>}
  </section>;
}

/** The editable fields of a stored schedule. */
function inputOf(schedule: IngestSchedule): IngestScheduleInput {
  return { enabled: schedule.enabled, anchor_time: schedule.anchor_time, interval_minutes: schedule.interval_minutes, timezone: schedule.timezone };
}

/** First run of the day and interval; the timezone is shown but kept as stored. */
function ScheduleForm({ schedule, busy, error, onSave, onClose }: { schedule: IngestSchedule; busy: boolean; error: unknown; onSave: (next: IngestScheduleInput) => void; onClose: () => void }) {
  const [anchor, setAnchor] = useState(schedule.anchor_time), [interval, setIntervalMinutes] = useState(schedule.interval_minutes), [enabled, setEnabled] = useState(schedule.enabled);
  const choices = INTERVAL_CHOICES.includes(interval) ? INTERVAL_CHOICES : [...INTERVAL_CHOICES, interval].sort((a, b) => a - b);
  return <>
    <div className="form-grid">
      <Field label="First run each day"><input type="time" value={anchor} onChange={event => setAnchor(event.target.value)}/></Field>
      <Field label="Repeat every"><select value={interval} onChange={event => setIntervalMinutes(Number(event.target.value))}>
        {choices.map(minutes => <option key={minutes} value={minutes}>{minutes >= 1440 ? 'Once a day' : minutes % 60 === 0 ? `${minutes / 60} hours` : `${minutes} minutes`}</option>)}
      </select></Field>
    </div>
    <p className="muted text-sm">{describeSchedule({ anchor_time: anchor, interval_minutes: interval })}, timezone {schedule.timezone}.</p>
    <label className="switch"><input type="checkbox" role="switch" aria-label="Enabled" checked={enabled} onChange={event => setEnabled(event.target.checked)}/><span aria-hidden="true"/>{enabled ? 'Enabled' : 'Disabled'}</label>
    <ErrorBox error={error}/>
    <div className="form-actions"><Button variant="secondary" disabled={busy} onClick={onClose}>Close</Button>
      <Button busy={busy} disabled={!/^\d{2}:\d{2}$/.test(anchor)} onClick={() => onSave({ enabled, anchor_time: anchor, interval_minutes: interval, timezone: schedule.timezone })}>Save schedule</Button></div>
  </>;
}
