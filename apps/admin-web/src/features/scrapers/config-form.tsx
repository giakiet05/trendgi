import { useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Gauge, Hourglass, RefreshCw, RotateCcw, Save, SlidersHorizontal, Timer } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { runScopeNames, type RunTargetScope, type RuntimeValues, type Schedule, type ScheduleMode, type ScraperConfig, type Source } from '../../data/contracts';
import { scraperApi } from '../../data/scraper-api';
import { ApiError } from '../../data/client';
import { configFingerprint, overrideInputs } from '../../lib/scraper-config';
import { Button, ErrorBox, Field, Notice, Panel, Time } from '../../components/ui';
import { ScheduleCard } from '../../components/schedule-card';
import { useSummaries } from './hooks';
import { ModePicker } from './mode-picker';
import { QueueCard } from './queue-card';
import { QueueSettingsForm } from './queue-settings-form';
import { fieldLabels, overrideFields, parseOverrides, validateSchedule } from '../../lib/validation';
import { number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { CollectionOptions, overrideHint } from './collection-options';

/** Override fields grouped by what they control; anything unmatched falls into "Other". */
const fieldGroups: { title: string; icon: ReactNode; matches: (field: string) => boolean }[] = [
  { title: 'Limits', icon: <Gauge size={15}/>, matches: field => field.endsWith('_limit') || field === 'item_limit_per_feed' || field === 'worker_count' },
  { title: 'Timeouts', icon: <Timer size={15}/>, matches: field => field.includes('timeout') },
  { title: 'Pacing', icon: <Hourglass size={15}/>, matches: field => field.includes('delay') },
];

/** Split the source's override fields into the display groups, keeping their configured order. */
function groupFields(fields: string[]): { title: string; icon: ReactNode; fields: string[] }[] {
  const groups = fieldGroups.map(group => ({ title: group.title, icon: group.icon, fields: fields.filter(group.matches) }));
  const other = fields.filter(field => !fieldGroups.some(group => group.matches(field)));
  return [...groups, { title: 'Other', icon: <SlidersHorizontal size={15}/>, fields: other }].filter(group => group.fields.length);
}

/** Section heading with an icon inside a form panel. */
function SectionTitle({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return <h3 className="section-label with-icon">{icon}{children}</h3>;
}

/** Display a runtime value, keeping the News "0 = unlimited" sentinel explicit. */
function runtimeValue(value: number | boolean | undefined, field: string): string {
  return typeof value === 'boolean' ? (value ? 'On' : 'Off') : value === 0 && field === 'item_limit_per_feed' ? '0 (unlimited)' : number(value);
}

/** Numeric override inputs: the default is the placeholder; a saved override adds a short "Saved (default)" hint. */
function OverrideFields({ fields, overrides, defaults, saved, onChange }: {
  fields: string[]; overrides: Record<string, string>; defaults?: RuntimeValues; saved: RuntimeValues | null; onChange: (values: Record<string, string>) => void;
}) {
  return <div className="form-grid">{fields.map(field => <Field key={field} label={fieldLabels[field]} hint={overrideHint(saved?.[field], defaults?.[field], value => runtimeValue(value, field))}>
    <input type="number" min={field.includes('delay') || field === 'captcha_reload_rounds' ? 0 : undefined} step={field.endsWith('_limit') || field === 'worker_count' || field === 'captcha_reload_rounds' || field === 'item_limit_per_feed' ? '1' : 'any'}
      placeholder={defaults?.[field] === undefined ? 'Unavailable' : String(defaults[field])} value={overrides[field] || ''} onChange={event => onChange({ ...overrides, [field]: event.target.value })}/>
  </Field>)}</div>;
}

/** Targets a scheduled run can collect, offered to sources with keyword search. */
const scopeOptions = (['ALL', 'SEEDS', 'KEYWORDS'] as const).map(scope => ({ value: scope, label: runScopeNames[scope] }));

/**
 * Configuration tab of one scraper (plan v0.9 section 3.8): the schedule card (or the crawl queue card) with the scraper switch on top,
 * then the runtime parameters. The switches save on click and the schedule times with the card's Save, through
 * `PUT /schedule` or a config save of the stored values, so neither touches the parameter draft. The parameter
 * form saves only parameters.
 *
 * @param config The configuration as loaded.
 */
export function ConfigForm({ config }: { config: ScraperConfig }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient(), summaries = useSummaries();
  // The latest server copy; schedule and switch saves replace it.
  const [saved, setSaved] = useState(() => structuredClone(config));
  // Revision whose parameters the form's baseline holds. Own schedule saves keep the parameters, so they move it on.
  const [paramsRevision, setParamsRevision] = useState(config.revision);
  const [notice, setNotice] = useState('');
  /** Take a configuration this page saved from `previous` and refresh lists that show it. */
  function adopt(previous: ScraperConfig, next: ScraperConfig) {
    setSaved(structuredClone(next));
    setParamsRevision(revision => revision === previous.revision ? next.revision : revision);
    void client.invalidateQueries({ queryKey: ['scraper', mode] });
  }
  /** After a conflict on a switch or schedule save, show the server copy so the next click uses its revision. */
  async function reloadAfterConflict(error: unknown) {
    if (!(error instanceof ApiError) || error.code !== 'CONFIG_REVISION_CONFLICT') return;
    try { setSaved(await scraperApi(mode).config(config.source)); } catch (reloadError) { console.error('reload scraper config after conflict failed', { source: config.source, error: reloadError }); }
  }
  const schedule = useMutation({
    mutationFn: (next: Schedule) => { validateSchedule(next); return scraperApi(mode).saveSchedule(config.source, saved.revision, next); },
    onSuccess: next => { adopt(saved, next); setNotice(t('Schedule saved as revision {rev}.', { rev: next.revision })); },
    onError: error => { setNotice(''); void reloadAfterConflict(error); },
  });
  const enable = useMutation({
    mutationFn: (is_enabled: boolean) => scraperApi(mode).saveConfig({ ...saved, is_enabled }),
    onSuccess: next => { adopt(saved, next); setNotice(t(next.is_enabled ? 'Scraper enabled (revision {rev}).' : 'Scraper disabled (revision {rev}).', { rev: next.revision })); },
    onError: error => { setNotice(''); void reloadAfterConflict(error); },
  });
  const resume = useMutation({
    mutationFn: () => scraperApi(mode).resumeQueue(config.source),
    onSuccess: () => { setNotice(t('Crawling resumed. The next batch starts within a minute if targets are due.')); void client.invalidateQueries({ queryKey: ['scraper', mode] }); },
    onError: () => setNotice(''),
  });
  const summary = summaries.data?.find(item => item.source === config.source);
  // Without a stored choice the server default applies, which only the summary shows.
  const crawlMode: ScheduleMode = config.source === 'news' ? 'SCHEDULE' : saved.schedule.mode ?? (summary?.queue ? 'QUEUE' : 'SCHEDULE');
  /** Save the crawl mode with automatic crawling off; runs in progress are frozen commands and keep going. */
  const changeMode = (next: ScheduleMode) => {
    setNotice('');
    schedule.mutate({ ...saved.schedule, mode: next, is_enabled: false }, { onSuccess: () => setNotice(t(next === 'QUEUE'
      ? 'Switched to continuous crawling. Automatic crawling is off; turn it on below when you are ready.'
      : 'Switched to fixed times. Automatic crawling is off; check the times below, then turn it on. Each run crawls every active target at once.')) });
  };
  const scope = config.source === 'news' ? undefined : { label: 'Collect targets', value: saved.schedule.target_scope ?? 'ALL', options: scopeOptions };
  const busy = schedule.isPending || enable.isPending;
  /** Save the switch of the schedule, which also turns the crawl queue of the source on or off. */
  const toggle = (is_enabled: boolean) => { setNotice(''); schedule.mutate({ ...saved.schedule, is_enabled }); };
  const scraperSwitch = <>
    <div className="divider"/>
    <div className="switch-row">
      <label className="switch"><input type="checkbox" role="switch" aria-label={t('Enable scraper')} checked={saved.is_enabled} disabled={busy} onChange={event => { setNotice(''); enable.mutate(event.target.checked); }}/><span aria-hidden="true"/>{t('Enable scraper')}</label>
      <span className="muted text-sm">{t('A disabled scraper starts no run, manual or scheduled.')}</span>
    </div>
  </>;
  return <>
    {config.source !== 'news' && <ModePicker mode={crawlMode} busy={busy} onChange={changeMode}/>}
    {crawlMode === 'QUEUE' && !summary?.queue ? <Panel title="Continuous crawling"><p className="muted">{t('Loading the queue status…')}</p><ErrorBox error={summaries.error}/></Panel>
      : crawlMode === 'QUEUE' && summary?.queue
      ? <QueueCard queue={summary.queue} enabled={saved.schedule.is_enabled} busy={busy || resume.isPending} error={schedule.error ?? enable.error ?? resume.error}
        onToggle={toggle} onResume={() => { setNotice(''); resume.mutate(); }}>{scraperSwitch}</QueueCard>
      : <ScheduleCard title="Collection schedule" busy={busy} error={schedule.error ?? enable.error}
      description="Starts a run of the active targets at the first time each day, then every interval until midnight; the sequence restarts the next day."
      schedule={{ enabled: saved.schedule.is_enabled, anchor_time: saved.schedule.anchor_time, interval_minutes: saved.schedule.interval_minutes, timezone: saved.schedule.timezone, next_run_at: summary?.queue ? null : summary?.next_run_at ?? null }}
      switchLabel="Collection schedule on" offText="Off: no run starts on its own." scope={scope}
      onToggle={toggle}
      onSave={edit => { setNotice(''); return schedule.mutateAsync({ ...saved.schedule, anchor_time: edit.anchor_time, interval_minutes: edit.interval_minutes, ...(scope ? { target_scope: edit.scope as RunTargetScope } : {}) }); }}>
      {config.source === 'news' && <p className="body-copy">{t('Scheduled News runs collect seed publishers and RSS feeds. Keyword collection is unavailable.')}</p>}
      {scraperSwitch}
    </ScheduleCard>}
    {notice && <Notice success>{notice}</Notice>}
    {crawlMode === 'QUEUE' && <QueueSettingsForm source={config.source}/>}
    <ParametersForm source={config.source} saved={saved} revision={paramsRevision}
      onSaved={next => { setSaved(structuredClone(next)); setParamsRevision(next.revision); void client.invalidateQueries({ queryKey: ['scraper', mode] }); }}
      onAdoptLatest={latest => { setSaved(structuredClone(latest)); setParamsRevision(latest.revision); }}/>
  </>;
}

/**
 * Runtime parameter form; keeps local edits intact until an explicit save or conflict reconciliation.
 *
 * @param source Scraper source.
 * @param saved Latest server copy; its enabled state and schedule are sent unchanged with the parameters.
 * @param revision Revision the parameter baseline belongs to; a newer server change makes the save conflict.
 * @param onSaved Receives the saved configuration.
 * @param onAdoptLatest Receives the server configuration when the user keeps the draft over a newer revision.
 */
function ParametersForm({ source, saved, revision, onSaved, onAdoptLatest }: { source: Source; saved: ScraperConfig; revision: number; onSaved: (config: ScraperConfig) => void; onAdoptLatest: (config: ScraperConfig) => void }) {
  const t = useT(), { mode } = usePreferences();
  const [baseline, setBaseline] = useState<RuntimeValues | null>(() => saved.runtime_overrides), [overrides, setOverrides] = useState<Record<string, string>>(() => overrideInputs(saved)), [notice, setNotice] = useState('');
  const [latest, setLatest] = useState<ScraperConfig | null>(null), [reloadError, setReloadError] = useState<unknown>(null), [reloading, setReloading] = useState(false);
  const runtime = useQuery({ queryKey: ['scraper', mode, 'runtime-config', source], queryFn: ({ signal }) => scraperApi(mode).runtimeConfig(source, signal), staleTime: 0, retry: false, refetchOnWindowFocus: false });
  let dirty = true;
  try { dirty = configFingerprint({ ...saved, runtime_overrides: parseOverrides(source, overrides) }) !== configFingerprint({ ...saved, runtime_overrides: baseline }); } catch (error) { if (!(error instanceof ApiError)) throw error; dirty = true; }
  const save = useMutation({ mutationFn: () => scraperApi(mode).saveConfig({ ...saved, revision, runtime_overrides: parseOverrides(source, overrides) }),
    onSuccess: next => { setBaseline(next.runtime_overrides); setOverrides(overrideInputs(next)); setLatest(null); setNotice(t('Saved revision {rev}.', { rev: next.revision })); onSaved(next); } });
  /** Discard unsaved edits and errors without changing the saved revision or defaults. */
  function resetChanges() { setOverrides(overrideInputs({ ...saved, runtime_overrides: baseline })); setLatest(null); setReloadError(null); setNotice(''); save.reset(); }
  /** Fetch the current revision for comparison without replacing the local draft. */
  async function loadLatest() { setReloading(true); setReloadError(null); try { setLatest(await scraperApi(mode).config(source)); } catch (error) { setReloadError(error); } finally { setReloading(false); } }
  return <form onSubmit={event => { event.preventDefault(); if (!dirty || save.isPending) return; setNotice(''); save.mutate(); }}>
    <Panel title="Runtime parameters" description={t('Leave blank to use the scraper default. Applies from the next run. Revision {rev}.', { rev: revision })} action={<Button variant="secondary" busy={runtime.isFetching} onClick={() => { void runtime.refetch(); }}><RefreshCw size={14}/>{t('Refresh defaults')}</Button>}>
      {runtime.isPending && <Notice>{t('Loading scraper defaults…')}</Notice>}
      <ErrorBox error={runtime.error} message="Could not read scraper defaults. Check the scraper connection and API version, then refresh defaults."/>
      <CollectionOptions source={source} values={overrides} defaults={runtime.data?.defaults} saved={baseline} onChange={setOverrides}/>
      {groupFields(overrideFields[source]).map(group => <div key={group.title} className="field-group">
        <SectionTitle icon={group.icon}>{t(group.title)}</SectionTitle>
        <OverrideFields fields={group.fields} overrides={overrides} defaults={runtime.data?.defaults} saved={baseline} onChange={setOverrides}/>
      </div>)}
      <div className="row-actions">
        <Button variant="ghost" disabled={save.isPending || Object.keys(overrides).length === 0} onClick={() => setOverrides({})}>{t('Clear overrides')}</Button>
        {runtime.data && <span className="muted text-sm">{t(mode === 'demo' ? 'Simulated defaults' : 'Defaults read from the scraper')} (<Time value={runtime.data.observed_at}/>)</span>}
      </div>
      <p className="muted text-sm">{t('Updated')} <Time value={saved.updated_at}/></p>
    </Panel>
    <ErrorBox error={save.error}/>
    {save.error instanceof ApiError && save.error.code === 'CONFIG_REVISION_CONFLICT' && <Panel title="Compare before saving again">
      <p className="body-copy">{t('Your draft is preserved. Load the server configuration to review its current revision.')}</p>
      <Button variant="secondary" busy={reloading} onClick={() => { void loadLatest(); }}>{t('Load latest configuration')}</Button>
      <ErrorBox error={reloadError}/>
      {latest && <>
        <div className="comparison">
          <div><strong>{t('Your draft')}</strong><p>{t('Revision {rev}', { rev: revision })}</p><p>{t('{count} overrides set', { count: Object.keys(overrides).filter(key => overrides[key].trim()).length })}</p></div>
          <div><strong>{t('Server version')}</strong><p>{t('Revision {rev}', { rev: latest.revision })}, {t(latest.is_enabled ? 'Enabled' : 'Disabled')}</p><p>{t('{count} overrides saved', { count: Object.keys(latest.runtime_overrides ?? {}).length })}</p></div>
        </div>
        <Button onClick={() => { setBaseline(latest.runtime_overrides); onAdoptLatest(latest); save.reset(); setNotice(t('The latest revision has been loaded. Your form values are unchanged. Save to apply your draft.')); }}>{t('Keep draft and use latest revision')}</Button>
      </>}
    </Panel>}
    {notice && <Notice success>{notice}</Notice>}
    <div className="form-actions">
      <Button variant="secondary" disabled={(!dirty && !save.error) || save.isPending || reloading} onClick={resetChanges}><RotateCcw size={15}/>{t('Reset changes')}</Button>
      <Button type="submit" disabled={!dirty || reloading} busy={save.isPending}><Save size={15}/>{t('Save parameters')}</Button>
    </div>
  </form>;
}
