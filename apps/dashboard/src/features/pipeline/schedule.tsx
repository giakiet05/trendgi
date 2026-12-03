import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarClock } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { ScheduleCard } from '../../components/schedule-card';
import { scheduleApi, type IngestScheduleInput } from '../../data/schedule-api';
import type { IngestSchedule } from '../../data/contracts';
import { useT } from '../../lib/i18n';

/**
 * Automatic INGEST schedule (plan v0.6, U6; v0.9 section 3.8): on/off switch, the run times of the day and the
 * next run, edited in place with the shared schedule card and applied without a restart.
 *
 * Demo mode schedules nothing, so the card only says so.
 */
export function IngestScheduleCard() {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient(), key = ['pipeline', mode, 'schedule'];
  const query = useQuery({ queryKey: key, queryFn: ({ signal }) => scheduleApi(mode).get(signal), enabled: mode !== 'demo' });
  const save = useMutation({
    mutationFn: ({ revision, next }: { revision: number; next: IngestScheduleInput }) => scheduleApi(mode).update(revision, next),
    onSuccess: saved => { client.setQueryData(key, saved); },
    onError: () => { void client.invalidateQueries({ queryKey: key }); },
  });
  if (mode === 'demo') return <section className="schedule-bar" aria-label={t('Automatic ingest')}><CalendarClock size={18}/><div className="schedule-text"><strong>{t('Automatic ingest')}</strong><span>{t('Runs on the server only; switch to live data to see the schedule.')}</span></div></section>;
  const schedule = query.data;
  return <ScheduleCard title="Automatic ingest" schedule={schedule} switchLabel="Automatic ingest on" offText="Off: no INGEST run starts on its own."
    description="Changes apply within 30 seconds; a slot already due is skipped." busy={save.isPending} error={query.error ?? save.error}
    onToggle={enabled => { if (schedule) save.mutate({ revision: schedule.revision, next: { ...inputOf(schedule), enabled } }); }}
    onSave={edit => schedule ? save.mutateAsync({ revision: schedule.revision, next: { ...inputOf(schedule), anchor_time: edit.anchor_time, interval_minutes: edit.interval_minutes } }) : Promise.resolve()}/>;
}

/** The editable fields of a stored schedule. */
function inputOf(schedule: IngestSchedule): IngestScheduleInput {
  return { enabled: schedule.enabled, anchor_time: schedule.anchor_time, interval_minutes: schedule.interval_minutes, timezone: schedule.timezone };
}
