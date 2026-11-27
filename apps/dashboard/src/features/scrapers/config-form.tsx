import { useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarClock, Gauge, Hourglass, Power, RefreshCw, RotateCcw, Save, SlidersHorizontal, Timer } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { runScopeNames, type RunTargetScope, type RuntimeValues, type Schedule, type ScraperConfig, type Source } from '../../data/contracts';
import { scraperApi } from '../../data/scraper-api';
import { ApiError } from '../../data/client';
import { configFingerprint, overrideInputs } from '../../lib/scraper-config';
import { Button, CheckField, ErrorBox, Field, Notice, Panel, Time } from '../../components/ui';
import { fieldLabels, overrideFields, parseOverrides, validateSchedule } from '../../lib/validation';
import { number } from '../../lib/format';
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

/** Edit local wall-clock schedules without claiming automatic execution exists. */
export function ScheduleFields({ source, value, onChange }: { source: Source; value: Schedule; onChange: (value: Schedule) => void }) {
  return <>
    <CheckField label="Enable schedule" value={value.is_enabled} onChange={is_enabled => onChange({ ...value, is_enabled })}/>
    <div className="form-grid">
      <Field label="Timezone"><input value={value.timezone} onChange={e => onChange({ ...value, timezone: e.target.value })} required placeholder="Asia/Ho_Chi_Minh"/></Field>
      <Field label="Daily anchor time"><input type="time" value={value.anchor_time} onChange={e => onChange({ ...value, anchor_time: e.target.value })} required/></Field>
      <Field label="Interval (minutes)"><input type="number" min="1" step="1" value={value.interval_minutes} onChange={e => onChange({ ...value, interval_minutes: Number(e.target.value) })} required/></Field>
      {/* News has no keyword search, so every scope it accepts polls the same seeds; like Run now, it gets no choice. */}
      {source !== 'news' && <Field label="Collect targets">
        <select value={value.target_scope ?? 'ALL'} onChange={e => onChange({ ...value, target_scope: e.target.value as RunTargetScope })}>
          {(['ALL', 'SEEDS', 'KEYWORDS'] as const).map(scope => <option key={scope} value={scope}>{runScopeNames[scope]}</option>)}
        </select>
      </Field>}
    </div>
    {source === 'news' && <p className="body-copy">Scheduled News runs collect seed publishers and RSS feeds. Keyword collection is unavailable.</p>}
  </>;
}

/** Display a runtime value, keeping the News "0 = unlimited" sentinel explicit. */
function runtimeValue(value: number | boolean | undefined, field: string): string {
  return typeof value === 'boolean' ? (value ? 'On' : 'Off') : value === 0 && field === 'item_limit_per_feed' ? '0 (unlimited)' : number(value);
}

/** Numeric override inputs: the default is the placeholder; a saved override adds a short "Default · saved" hint. */
function OverrideFields({ fields, overrides, defaults, saved, onChange }: {
  fields: string[]; overrides: Record<string, string>; defaults?: RuntimeValues; saved: RuntimeValues | null; onChange: (values: Record<string, string>) => void;
}) {
  return <div className="form-grid">{fields.map(field => <Field key={field} label={fieldLabels[field]} hint={overrideHint(saved?.[field], defaults?.[field], value => runtimeValue(value, field))}>
    <input type="number" min={field.includes('delay') ? 0 : undefined} step={field.endsWith('_limit') || field === 'worker_count' || field === 'item_limit_per_feed' ? '1' : 'any'}
      placeholder={defaults?.[field] === undefined ? 'Unavailable' : String(defaults[field])} value={overrides[field] || ''} onChange={event => onChange({ ...overrides, [field]: event.target.value })}/>
  </Field>)}</div>;
}

/** Keep local edits intact until an explicit save or conflict reconciliation. */
export function ConfigForm({ config }: { config: ScraperConfig }) {
  const { mode } = usePreferences(), client = useQueryClient();
  const [baseline, setBaseline] = useState(() => structuredClone(config));
  const [draft, setDraft] = useState(() => structuredClone(config)), [overrides, setOverrides] = useState<Record<string, string>>(() => overrideInputs(config)), [notice, setNotice] = useState('');
  const [latest, setLatest] = useState<ScraperConfig | null>(null), [reloadError, setReloadError] = useState<unknown>(null), [reloading, setReloading] = useState(false);
  const runtime = useQuery({ queryKey: ['scraper', mode, 'runtime-config', config.source], queryFn: ({ signal }) => scraperApi(mode).runtimeConfig(config.source, signal), staleTime: 0, retry: false, refetchOnWindowFocus: false });
  let dirty = true;
  try { dirty = configFingerprint({ ...draft, runtime_overrides: parseOverrides(config.source, overrides) }) !== configFingerprint(baseline); } catch (error) { if (!(error instanceof ApiError)) throw error; dirty = true; }
  const save = useMutation({ mutationFn: () => { validateSchedule(draft.schedule); return scraperApi(mode).saveConfig({ ...draft, runtime_overrides: parseOverrides(config.source, overrides) }); }, onSuccess: saved => { setBaseline(structuredClone(saved)); setDraft(structuredClone(saved)); setOverrides(overrideInputs(saved)); setLatest(null); setNotice(`Saved revision ${saved.revision}.`); void client.invalidateQueries({ queryKey: ['scraper', mode] }); } });
  /** Discard unsaved edits and errors without changing the saved revision or defaults. */
  function resetChanges() { setDraft(structuredClone(baseline)); setOverrides(overrideInputs(baseline)); setLatest(null); setReloadError(null); setNotice(''); save.reset(); }
  /** Fetch the current revision for comparison without replacing the local draft. */
  async function loadLatest() { setReloading(true); setReloadError(null); try { setLatest(await scraperApi(mode).config(config.source)); } catch (error) { setReloadError(error); } finally { setReloading(false); } }
  return <form onSubmit={event => { event.preventDefault(); if (!dirty || save.isPending) return; setNotice(''); save.mutate(); }}>
    <div className="two-col">
      <Panel title="Scraper configuration" description={`Revision ${draft.revision}`}>
        <SectionTitle icon={<Power size={15}/>}>Status</SectionTitle>
        <CheckField label="Enable scraper" value={draft.is_enabled} onChange={is_enabled => setDraft({ ...draft, is_enabled })}/>
        <div className="divider"/>
        <SectionTitle icon={<CalendarClock size={15}/>}>Collection schedule</SectionTitle>
        <ScheduleFields source={config.source} value={draft.schedule} onChange={schedule => setDraft({ ...draft, schedule })}/>
        <Notice>When the schedule is on, the server starts a run of the active targets in the selected scope at the anchor time and then every interval within the same local day; the sequence restarts at the next day's anchor. Anchor 00:00 with 360 minutes runs at 00:00, 06:00, 12:00 and 18:00.</Notice>
        <p className="muted text-sm">Updated <Time value={baseline.updated_at}/></p>
      </Panel>
      <Panel title="Runtime overrides" description="Leave blank to use the scraper default. Applies from the next run." action={<Button variant="secondary" busy={runtime.isFetching} onClick={() => { void runtime.refetch(); }}><RefreshCw size={14}/>Refresh defaults</Button>}>
        {runtime.isPending && <Notice>Loading scraper defaults…</Notice>}
        <ErrorBox error={runtime.error} message="Could not read scraper defaults. Check the scraper connection and API version, then refresh defaults."/>
        <CollectionOptions source={config.source} values={overrides} defaults={runtime.data?.defaults} saved={baseline.runtime_overrides} onChange={setOverrides}/>
        {groupFields(overrideFields[config.source]).map(group => <div key={group.title} className="field-group">
          <SectionTitle icon={group.icon}>{group.title}</SectionTitle>
          <OverrideFields fields={group.fields} overrides={overrides} defaults={runtime.data?.defaults} saved={baseline.runtime_overrides} onChange={setOverrides}/>
        </div>)}
        <div className="row-actions">
          <Button variant="ghost" disabled={save.isPending || Object.keys(overrides).length === 0} onClick={() => setOverrides({})}>Clear overrides</Button>
          {runtime.data && <span className="muted text-sm">{mode === 'demo' ? 'Simulated defaults' : 'Defaults read from the scraper'} · <Time value={runtime.data.observed_at}/></span>}
        </div>
      </Panel>
    </div>
    <ErrorBox error={save.error}/>
    {save.error instanceof ApiError && save.error.code === 'CONFIG_REVISION_CONFLICT' && <Panel title="Compare before saving again">
      <p className="body-copy">Your draft is preserved. Load the server configuration to review its current revision.</p>
      <Button variant="secondary" busy={reloading} onClick={() => { void loadLatest(); }}>Load latest configuration</Button>
      <ErrorBox error={reloadError}/>
      {latest && <>
        <div className="comparison">
          <div><strong>Your draft</strong><p>Revision {draft.revision} · {draft.is_enabled ? 'Enabled' : 'Disabled'}</p><p>{draft.schedule.anchor_time} / {draft.schedule.interval_minutes} minutes</p></div>
          <div><strong>Server version</strong><p>Revision {latest.revision} · {latest.is_enabled ? 'Enabled' : 'Disabled'}</p><p>{latest.schedule.anchor_time} / {latest.schedule.interval_minutes} minutes</p></div>
        </div>
        <Button onClick={() => { setBaseline(structuredClone(latest)); setDraft({ ...draft, revision: latest.revision }); save.reset(); setNotice('The latest revision has been loaded. Your form values are unchanged. Save to apply your draft.'); }}>Keep draft and use latest revision</Button>
      </>}
    </Panel>}
    {notice && <Notice success>{notice}</Notice>}
    <div className="form-actions">
      <Button variant="secondary" disabled={(!dirty && !save.error) || save.isPending || reloading} onClick={resetChanges}><RotateCcw size={15}/>Reset changes</Button>
      <Button type="submit" disabled={!dirty || reloading} busy={save.isPending}><Save size={15}/>Save configuration</Button>
    </div>
  </form>;
}
