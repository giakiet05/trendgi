import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import * as Tabs from '@radix-ui/react-tabs';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { HardDriveDownload, Play, RotateCcw } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { Badge, Button, CheckField, ErrorBox, Field, Modal, Notice, PageHeading, Panel, QueryState } from '../../components/ui';
import { TimelineChart } from '../../components/charts';
import { ScheduleCard } from '../../components/schedule-card';
import { backupApi, backupSteps, RESTORE_CONFIRMATION, stepNames, type StoredBackup, type BackupSettings, type BackupSettingsInput, type BackupStep, type RestoreInput, type StorageStats } from '../../data/backup-api';
import { bytes, date, elapsed, number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { useAuth } from '../../data/auth-api';
import { useFilters } from '../../lib/hooks';
import { DrivePanel, driveErrorMessages, driveQueryKey } from './backup-drive';

/** What each backup step does, shown next to its checkbox. */
const stepHints: Record<BackupStep, string> = {
  MEASURE: 'Size of every MongoDB collection, the image bucket and the backup storage.',
  BACKUP_MONGO: 'mongodump to the backup storage, checksum of the uploaded copy, old copies pruned.',
  BACKUP_MEDIA: 'Copy new images to the backup storage, then check every image is there.',
  CLEANUP_MEDIA: 'Delete local images older than the hot window that the backup storage holds. Only when enabled in the settings.',
  RESTORE_MONGO: 'Insert documents missing locally; existing documents are never overwritten.',
  RESTORE_MEDIA: 'Copy images back; existing images are left as they are.',
};

/**
 * Backup and restore (plan v0.8 section 3.14) in three tabs: Overview (Google Drive connection, schedule and
 * settings, storage over time), Runs (run now and history; each run has its own page) and Restore (backups on
 * the backup remote and a double-confirmed restore).
 *
 * ADMIN controls everything; VIEWER sees the same page read-only (plan 3.15, ADR-0030). The server enforces
 * the same split: GET routes need a viewer, every change needs an admin.
 */
export function BackupPage() {
  const t = useT(), { mode } = usePreferences(), { isAdmin } = useAuth(), filters = useFilters(), navigate = useNavigate();
  const section = sections.includes(filters.params.get('section') as Section) ? filters.params.get('section') as Section : 'overview';
  const openRun = (id: string) => { void navigate(`/admin/system/backup/runs/${encodeURIComponent(id)}`); };
  if (mode === 'demo') return <><PageHeading title="Backup and restore" description="Backups of MongoDB and images to Google Drive."/><Notice>{t('Backup and restore run on the server only; switch to live data in System → Settings.')}</Notice></>;
  return <>
    <PageHeading title="Backup and restore" description="Daily backups of MongoDB and images to Google Drive, restore and optional local image cleanup. Kafka is not backed up: every event is already stored in MongoDB."/>
    {!isAdmin && <Notice>{t('Read-only: only an ADMIN can run, cancel, pause, change settings, connect Drive or restore.')}</Notice>}
    <DriveOutcome/>
    <Tabs.Root value={section} onValueChange={value => filters.set('section', value === 'overview' ? '' : value)}>
      <Tabs.List className="resource-tabs" aria-label={t('Backup sections')}>
        <Tabs.Trigger value="overview">{t('Overview')}</Tabs.Trigger><Tabs.Trigger value="runs">{t('Runs')}</Tabs.Trigger><Tabs.Trigger value="restore">{t('Restore')}</Tabs.Trigger>
      </Tabs.List>
      <Tabs.Content value="overview"><DrivePanel admin={isAdmin}/><SchedulePanel admin={isAdmin}/><StoragePanel/></Tabs.Content>
      <Tabs.Content value="runs">{isAdmin && <RunNowPanel onStarted={openRun}/>}<RunsPanel/></Tabs.Content>
      <Tabs.Content value="restore"><BackupsPanel onStarted={openRun} admin={isAdmin}/><RestoreGuide/></Tabs.Content>
    </Tabs.Root>
  </>;
}

/** Tabs of the backup page, kept in `?section=` so links can open one. */
const sections = ['overview', 'runs', 'restore'] as const;
type Section = typeof sections[number];

/** Result of the Google Drive OAuth callback, read from `?drive=` / `?drive_error=` and dismissible. */
function DriveOutcome() {
  const t = useT(), filters = useFilters(), { mode } = usePreferences(), client = useQueryClient();
  const connected = filters.params.get('drive') === 'connected', failure = filters.params.get('drive_error');
  useEffect(() => { if (connected) void client.invalidateQueries({ queryKey: driveQueryKey(mode) }); }, [connected, client, mode]);
  if (!connected && !failure) return null;
  const dismiss = () => { filters.set(connected ? 'drive' : 'drive_error', ''); };
  return <Notice>{connected ? t('Google Drive is connected. The next backup goes to this account.') : driveErrorMessages[failure ?? ''] ? t(driveErrorMessages[failure ?? '']) : t('Google Drive could not be connected ({error}).', { error: failure ?? '' })}
    {' '}<button className="text-link" onClick={dismiss}>{t('Dismiss')}</button></Notice>;
}

/** Shared query of the stored settings. */
function useSettings() {
  const { mode } = usePreferences();
  return useQuery({ queryKey: ['backup', mode, 'settings'], queryFn: ({ signal }) => backupApi(mode).settings(signal) });
}

/** The stored settings as the input of a settings update. */
function settingsInput(settings: BackupSettings): BackupSettingsInput {
  return { daily_time: settings.daily_time, timezone: settings.timezone, retention_daily: settings.retention_daily,
    retention_weekly: settings.retention_weekly, media_hot_days: settings.media_hot_days, cleanup_enabled: settings.cleanup_enabled };
}

/**
 * The daily schedule on the shared schedule card (plan v0.9 section 3.8), then retention and image cleanup
 * with their own settings form. The switch pauses or resumes at once; the run time saves with the card's Save.
 * Controls only for admins.
 */
function SchedulePanel({ admin }: { admin: boolean }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient(), settings = useSettings(), [editing, setEditing] = useState(false);
  const key = ['backup', mode, 'settings'];
  const pause = useMutation({ mutationFn: (paused: boolean) => backupApi(mode).setPaused(paused), onSuccess: saved => client.setQueryData(key, saved) });
  const save = useMutation({
    mutationFn: ({ revision, input }: { revision: number; input: BackupSettingsInput }) => backupApi(mode).updateSettings(revision, input),
    onSuccess: saved => { client.setQueryData(key, saved); setEditing(false); },
    onError: () => { void client.invalidateQueries({ queryKey: key }); },
  });
  const data = settings.data;
  return <>
    <ScheduleCard title="Backup schedule" schedule={data && { enabled: !data.paused, anchor_time: data.daily_time, interval_minutes: 1440, timezone: data.timezone, next_run_at: data.next_run_at }}
      description="Scheduled runs measure storage, back up MongoDB and images, then clean up local images when cleanup is on. Resuming never runs a slot that passed while paused."
      switchLabel="Backup schedule on" offText="None while paused." fixedInterval readOnly={!admin} busy={pause.isPending || (save.isPending && !editing)}
      error={settings.error ?? pause.error ?? (editing ? null : save.error)} onToggle={enabled => pause.mutate(!enabled)}
      onSave={edit => data ? save.mutateAsync({ revision: data.revision, input: { ...settingsInput(data), daily_time: edit.anchor_time } }) : Promise.resolve()}/>
    <Panel title="Retention and cleanup" action={data && admin && <Button variant="secondary" onClick={() => { save.reset(); setEditing(true); }}>{t('Edit settings')}</Button>}>
      <QueryState query={settings}>{data && <>
        <div className="detail-pair"><span>{t('MongoDB backups kept')}</span><span>{t('{daily} daily + {weekly} weekly', { daily: data.retention_daily, weekly: data.retention_weekly })}</span></div>
        <div className="detail-pair"><span>{t('Local image cleanup')}</span><span>{data.cleanup_enabled ? t('On: images older than {days} days', { days: data.media_hot_days }) : t('Off (hot window {days} days)', { days: data.media_hot_days })}</span></div>
        <Modal open={editing} onOpenChange={value => { if (!save.isPending) setEditing(value); }} title="Backup settings" description="Applies to runs created after saving.">
          <SettingsForm settings={data} busy={save.isPending} error={save.error} onSave={input => save.mutate({ revision: data.revision, input })} onClose={() => setEditing(false)}/>
        </Modal>
      </>}</QueryState>
    </Panel>
  </>;
}

/** Edit retention, the hot window and the cleanup switch; the daily time is edited on the schedule card and kept as stored. */
export function SettingsForm({ settings, busy, error, onSave, onClose }: { settings: BackupSettings; busy: boolean; error: unknown; onSave: (input: BackupSettingsInput) => void; onClose: () => void }) {
  const t = useT();
  const [input, setInput] = useState<BackupSettingsInput>(() => settingsInput(settings));
  const set = <K extends keyof BackupSettingsInput>(field: K, value: BackupSettingsInput[K]) => setInput(current => ({ ...current, [field]: value }));
  const valid = /^\d{2}:\d{2}$/.test(input.daily_time) && input.retention_daily >= 1 && input.retention_daily <= 60 && input.retention_weekly >= 0
    && input.retention_weekly <= 52 && input.media_hot_days >= 7 && input.media_hot_days <= 3650;
  return <>
    <div className="form-grid">
      <Field label="Daily backups kept" hint="1 to 60"><input type="number" min={1} max={60} value={input.retention_daily} onChange={event => set('retention_daily', Number(event.target.value))}/></Field>
      <Field label="Weekly backups kept" hint="0 to 52"><input type="number" min={0} max={52} value={input.retention_weekly} onChange={event => set('retention_weekly', Number(event.target.value))}/></Field>
      <Field label="Images stay local for (days)" hint="7 to 3650"><input type="number" min={7} max={3650} value={input.media_hot_days} onChange={event => set('media_hot_days', Number(event.target.value))}/></Field>
    </div>
    <CheckField label="Delete local images older than the hot window once the backup storage holds them" value={input.cleanup_enabled} onChange={value => set('cleanup_enabled', value)}/>
    {input.cleanup_enabled && <Notice>{t('Afterwards the backup storage holds the only copy of those images. Images of posts that are evidence of open trends always stay local. Run the restore drill before turning this on.')}</Notice>}
    <p className="muted text-sm">{t('Timezone {tz}. A day and a week for retention follow this timezone.', { tz: input.timezone })}</p>
    <ErrorBox error={error}/>
    <div className="form-actions"><Button variant="secondary" disabled={busy} onClick={onClose}>{t('Close')}</Button><Button busy={busy} disabled={!valid} onClick={() => onSave(input)}>{t('Save settings')}</Button></div>
  </>;
}

/** Choose backup steps and start a run. */
function RunNowPanel({ onStarted }: { onStarted: (id: string) => void }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient(), settings = useSettings();
  const [steps, setSteps] = useState<BackupStep[]>(['MEASURE', 'BACKUP_MONGO', 'BACKUP_MEDIA']);
  const start = useMutation({
    mutationFn: () => backupApi(mode).start(backupSteps.filter(step => steps.includes(step))),
    onSuccess: run => { void client.invalidateQueries({ queryKey: ['backup'] }); onStarted(run.id); },
  });
  const toggle = (step: BackupStep, on: boolean) => setSteps(current => on ? [...current, step] : current.filter(value => value !== step));
  return <Panel title="Run now" description="Starts at once unless another backup or restore run is active.">
    {backupSteps.map(step => <div key={step}>
      <CheckField label={stepNames[step]} value={steps.includes(step)} onChange={on => toggle(step, on)}/>
      <p className="muted text-xs step-hint">{t(stepHints[step])}{step === 'CLEANUP_MEDIA' && settings.data && !settings.data.cleanup_enabled ? ` ${t('Cleanup is off, so this step will be skipped.')}` : ''}</p>
    </div>)}
    <ErrorBox error={start.error}/>
    <div className="form-actions"><Button busy={start.isPending} disabled={!steps.length} onClick={() => start.mutate()}><Play size={15}/>{t('Run now')}</Button></div>
  </Panel>;
}

/** Storage over the last 30 days and the largest collections of the newest measurement. */
function StoragePanel() {
  const t = useT(), { mode } = usePreferences();
  const storage = useQuery({ queryKey: ['backup', mode, 'storage'], queryFn: ({ signal }) => backupApi(mode).storage(30, signal) });
  const items = storage.data ?? [];
  const latest = items.at(-1);
  return <Panel title="Storage" description="One point per MEASURE step, in MiB. Scheduled runs measure once a day.">
    <QueryState query={storage}>{items.length ? <>
      <TimelineChart data={storageSeries(items)} series={[{ key: 'mongo', label: t('MongoDB on disk (MiB)'), color: '#6366f1' }, { key: 'media', label: t('Local images (MiB)'), color: '#0891b2' }, { key: 'remote', label: t('Backup storage (MiB)'), color: '#d97706' }]}/>
      {latest && <div className="table-wrap"><table><thead><tr><th>{t('Largest collections')} ({date(latest.at)})</th><th className="numeric">{t('Documents')}</th><th className="numeric">{t('On disk')}</th><th className="numeric">{t('Indexes')}</th></tr></thead>
        <tbody>{latest.mongo.collections.slice(0, 8).map(collection => <tr key={collection.name}><td><code>{collection.name}</code></td><td className="numeric">{number(collection.documents)}</td><td className="numeric">{bytes(collection.storage_bytes)}</td><td className="numeric">{bytes(collection.index_bytes)}</td></tr>)}</tbody></table></div>}
    </> : <p className="muted">{t('No measurement yet. Run the MEASURE step.')}</p>}</QueryState>
  </Panel>;
}

/** Chart rows in MiB. */
export function storageSeries(items: StorageStats[]): { at: string; mongo: number; media: number; remote: number }[] {
  const mib = (value: number) => Math.round(value / 1048576);
  return items.map(item => ({ at: item.at, mongo: mib(item.mongo.storage_bytes + item.mongo.index_bytes), media: mib(item.media.bytes), remote: mib(item.remote.bytes) }));
}

/** Run history; each run opens its own page with steps, progress and log. */
function RunsPanel() {
  const t = useT(), { mode } = usePreferences(), navigate = useNavigate();
  const runs = useQuery({ queryKey: ['backup', mode, 'runs'], queryFn: ({ signal }) => backupApi(mode).runs(signal) });
  const path = (id: string) => `/admin/system/backup/runs/${encodeURIComponent(id)}`;
  return <Panel title="Runs" description="Newest first, stored in MongoDB (backup_runs). Click a run to see its steps, progress and log.">
    <QueryState query={runs}>{runs.data?.length ? <div className="table-wrap"><table className="clickable-rows"><thead><tr><th>{t('Run')}</th><th>{t('Created')}</th><th>{t('Trigger')}</th><th>{t('Steps')}</th><th>{t('Status')}</th><th>{t('Duration')}</th></tr></thead>
      <tbody>{runs.data.map(run => <tr key={run.id} onClick={() => { void navigate(path(run.id)); }}>
        <td><Link className="record-title mono" to={path(run.id)} title={run.id} onClick={event => event.stopPropagation()}>{run.id.slice(-8)}</Link></td>
        <td className="nowrap">{date(run.created_at)}</td>
        <td>{t(run.trigger === 'SCHEDULE' ? 'Schedule' : run.trigger === 'RESTORE' ? 'Restore' : 'Manual')}</td>
        <td>{run.steps.map(step => t(stepNames[step])).join(', ')}</td>
        <td><Badge value={run.status}/></td>
        <td>{run.started_at ? elapsed(run.started_at, run.finished_at) : '—'}</td>
      </tr>)}</tbody></table></div> : <p className="muted">{t('No backup run yet.')}</p>}</QueryState>
  </Panel>;
}

/** Short summary of a step result. */
export function resultText(result: Record<string, unknown> | undefined): string {
  if (!result) return '';
  return Object.entries(result).map(([key, value]) => `${key.replace(/_/g, ' ')}: ${key.endsWith('bytes') && typeof value === 'number' ? bytes(value) : String(value)}`).join(' · ');
}

/** MongoDB backups on the remote, each restorable by admins; images restore without a backup. */
function BackupsPanel({ onStarted, admin }: { onStarted: (id: string) => void; admin: boolean }) {
  const t = useT(), { mode } = usePreferences();
  const backups = useQuery({ queryKey: ['backup', mode, 'backups'], queryFn: ({ signal }) => backupApi(mode).backups(signal), retry: false });
  const [target, setTarget] = useState<{ backup?: StoredBackup; media: boolean } | null>(null);
  return <Panel title="Stored backups" description="MongoDB backups, newest first. Listing reads Google Drive and can take a few seconds."
    action={admin && <Button variant="secondary" onClick={() => setTarget({ media: true })}><HardDriveDownload size={15}/>{t('Restore images…')}</Button>}>
    <QueryState query={backups}>{backups.data?.length ? <div className="table-wrap"><table><thead><tr><th>{t('Backup')}</th><th>{t('Taken')}</th><th className="numeric">{t('Size')}</th><th><span className="sr-only">{t('Actions')}</span></th></tr></thead>
      <tbody>{backups.data.map(backup => <tr key={backup.name}><td><code>{backup.name}</code></td><td>{date(backup.taken_at)}</td><td className="numeric">{bytes(backup.size_bytes)}</td>
        <td>{admin && <Button variant="secondary" onClick={() => setTarget({ backup, media: false })}><RotateCcw size={14}/>{t('Restore…')}</Button>}</td></tr>)}</tbody></table></div>
      : <p className="muted">{t('No MongoDB backup stored yet.')}</p>}</QueryState>
    {target && <RestoreDialog backup={target.backup} mediaOnly={!target.backup} onClose={() => setTarget(null)} onStarted={id => { setTarget(null); onStarted(id); }}/>}
  </Panel>;
}

/**
 * Restore with two confirmations: first review what will happen, then type RESTORE.
 *
 * @param backup MongoDB backup to restore; omitted for an images-only restore.
 * @param mediaOnly Whether the dialog restores images only.
 */
export function RestoreDialog({ backup, mediaOnly, onClose, onStarted }: { backup?: StoredBackup; mediaOnly: boolean; onClose: () => void; onStarted: (id: string) => void }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient();
  const [stage, setStage] = useState<'review' | 'confirm'>('review');
  const [media, setMedia] = useState(mediaOnly), [from, setFrom] = useState(''), [to, setTo] = useState(''), [typed, setTyped] = useState('');
  const restore = useMutation({
    mutationFn: (input: RestoreInput) => backupApi(mode).restore(input),
    onSuccess: run => { void client.invalidateQueries({ queryKey: ['backup'] }); onStarted(run.id); },
  });
  const input: RestoreInput = { backup: backup?.name, media, from: media && from ? new Date(`${from}T00:00:00`).toISOString() : undefined,
    to: media && to ? new Date(`${to}T00:00:00`).toISOString() : undefined, confirm: typed };
  const rangeValid = !from || !to || from < to;
  return <Modal open onOpenChange={value => { if (!value && !restore.isPending) onClose(); }} title={backup ? 'Restore MongoDB backup' : 'Restore images'}
    description={stage === 'review' ? 'Step 1 of 2: review what the restore does.' : 'Step 2 of 2: confirm the restore.'}>
    {stage === 'review' ? <>
      {backup && <p className="body-copy">{t('Inserts every document of')} <code>{backup.name}</code> ({bytes(backup.size_bytes)}, {t('taken')} {date(backup.taken_at)}) {t('that is missing locally. Documents that exist are kept as they are; nothing is overwritten or deleted.')}</p>}
      {!mediaOnly && <CheckField label="Also restore images" value={media} onChange={setMedia}/>}
      {media && <>
        <p className="body-copy">{t('Copies images from the backup storage back to local storage; images already present are skipped. Limit by the date each image was stored:')}</p>
        <div className="form-grid">
          <Field label="Stored from (optional)"><input type="date" value={from} onChange={event => setFrom(event.target.value)}/></Field>
          <Field label="Stored before (optional)"><input type="date" value={to} onChange={event => setTo(event.target.value)}/></Field>
        </div>
        {!rangeValid && <Notice>{t('The start date must be before the end date.')}</Notice>}
        <Notice>{t('With local cleanup on, restored images older than the hot window are deleted again by the next cleanup. Turn cleanup off first if they must stay local.')}</Notice>
      </>}
      <p className="muted text-sm">{t('The restore runs like a backup run: no other backup or restore run can start until it finishes.')}</p>
      <div className="form-actions"><Button variant="secondary" onClick={onClose}>{t('Cancel')}</Button><Button disabled={!rangeValid || (!backup && !media)} onClick={() => setStage('confirm')}>{t('Continue')}</Button></div>
    </> : <>
      <Notice>{backup ? `${t('Restore')} ${backup.name}` : t('Restore images')}{backup && media ? ` ${t('and images')}` : ''}{media && (from || to) ? ` ${t('stored')} ${from ? `${t('from')} ${from}` : ''}${to ? ` ${t('before')} ${to}` : ''}` : ''}.</Notice>
      <Field label={t('Type {word} to confirm', { word: RESTORE_CONFIRMATION })}><input value={typed} onChange={event => setTyped(event.target.value)} autoComplete="off" placeholder={RESTORE_CONFIRMATION}/></Field>
      <ErrorBox error={restore.error}/>
      <div className="form-actions"><Button variant="secondary" disabled={restore.isPending} onClick={() => setStage('review')}>{t('Back')}</Button>
        <Button variant="danger" busy={restore.isPending} disabled={typed !== RESTORE_CONFIRMATION} onClick={() => restore.mutate(input)}><RotateCcw size={15}/>{t('Restore now')}</Button></div>
    </>}
  </Modal>;
}

/** Short operator guide; the full runbook is docs/backup-runbook.md. */
function RestoreGuide() {
  const t = useT();
  return <Panel title="How to restore" description="Full runbook: docs/backup-runbook.md.">
    <ol className="dev-list">
      <li>{t('Lost or damaged documents: pick the newest backup from before the problem and choose Restore…. Missing documents come back; existing ones stay untouched, so restoring twice is safe.')}</li>
      <li>{t('Missing images: choose Restore images…, optionally limited to the dates the images were stored. Image keys are unchanged, so posts show them again at once.')}</li>
      <li>{t("A whole new server: deploy the stack, copy the backup worker's rclone configuration (or run rclone config again), then restore the newest backup and the images.")}</li>
      <li>{t('To roll a collection back to an older state, empty that collection first (the restore never overwrites); ask before doing this on the homeserver.')}</li>
    </ol>
  </Panel>;
}
