import { useEffect, useMemo, useState } from 'react';
import { useBlocker } from 'react-router';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, RotateCcw, Save } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { Button, Empty, ErrorBox, Field, Modal, Notice, PageHeading, Panel, QueryState } from '../../components/ui';
import { changedValues, configApi, selectionValue } from '../../data/config-api';
import type { ConfigField, ConfigValue, ProcessingConfig } from '../../data/contracts';
import { date } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Form groups in the order of the v0.5 plan (Q3). */
export const configGroups: { id: ConfigField['group']; title: string; description: string }[] = [
  { id: 'analysis', title: 'LLM analysis', description: 'Whether new runs analyze topics, trends, or neither.' },
  { id: 'data', title: 'Data selection', description: 'Which sources and discovery paths contribute to topics and trends.' },
  { id: 'keywords', title: 'Keyword proposals', description: 'How new keyword proposals are reviewed. Expiry and caps live in the policy on the Proposals page (ADR-0033, ADR-0034).' },
  { id: 'embedding', title: 'Embedding', description: 'Encoder profile of new runs. A different profile encodes the cluster window again, and existing topics are only continued after rekey-topics moves them to it.' },
  { id: 'clustering', title: 'Clustering', description: 'Which documents are clustered and how the chosen method groups them. The fields follow the clustering method; the other method keeps its saved values.' },
  { id: 'matching', title: 'Topic matching', description: 'How new clusters continue existing topics (ADR-0018).' },
  { id: 'detection', title: 'Trend detection', description: 'When a topic opens a trend (seasonal z-score and scope gate).' },
  { id: 'lifecycle', title: 'Trend lifecycle', description: 'How an open trend moves between states and waves (ADR-0019).' },
];

/** Collapsible sections inside a group (valley_carve parameters, plan v0.9.7 section 3.4), in display order. */
export const configSubgroups: { id: string; title: string; open: boolean }[] = [
  { id: 'valley_graph', title: 'valley_carve · Graph', open: false },
  { id: 'valley_tfidf', title: 'valley_carve · TF-IDF', open: false },
  { id: 'valley_coarse', title: 'valley_carve · Stage 1: coarse communities', open: true },
  { id: 'valley_carve', title: 'valley_carve · Stage 2: carving events', open: true },
  { id: 'valley_gates', title: 'valley_carve · Cluster gates', open: true },
  { id: 'valley_fragment', title: 'valley_carve · Same-story fragments', open: false },
];

/**
 * Tell whether the form shows a field for the values currently in the form, saved or not (ADR-0048).
 *
 * @param field Field description with its optional `visible_when` conditions.
 * @param draft Current form values as typed, keyed by field key.
 * @returns True when every condition holds or the field has none.
 */
export function fieldVisible(field: ConfigField, draft: Record<string, string>): boolean {
  return Object.entries(field.visible_when ?? {}).every(([key, value]) => draft[key] === value);
}

/** Text shown in an input for a stored value. */
function asText(value: ConfigValue | null | undefined): string { return value === null || value === undefined ? '' : Array.isArray(value) ? JSON.stringify(value) : String(value); }

/** One input bound to a field's kind and range. */
export function ConfigInput({ field, value, onChange }: { field: ConfigField; value: string; onChange: (value: string) => void }) {
  const t = useT();
  const label = field.min !== undefined ? `${field.label} (${field.min}–${field.max})` : field.label;
  if (field.kind === 'multiselect') {
    const selected = value === '' ? field.options ?? [] : selectionValue(value) ?? [];
    return <fieldset className="form-stack"><legend>{field.label}</legend><small className="muted">{field.description}</small>
      {field.options?.map(option => <label key={option}><input type="checkbox" checked={selected.includes(option)} onChange={event => onChange(JSON.stringify(event.target.checked ? [...selected, option] : selected.filter(item => item !== option)))}/>{option}</label>)}
    </fieldset>;
  }
  return <Field label={label} hint={field.description}>
    {field.kind === 'enum'
      ? <select value={value} onChange={e => onChange(e.target.value)}>
        {value === '' && <option value="" disabled>{t('Not set (worker default)')}</option>}
        {field.options?.map(option => <option key={option} value={option}>{option}</option>)}
      </select>
      : <input type="number" inputMode="decimal" value={value} min={field.min} max={field.max} step={field.kind === 'integer' ? 1 : 'any'} onChange={e => onChange(e.target.value)}/>}
  </Field>;
}

/** Processing configuration: grouped form with revision check, change note and history. */
export function ProcessingConfigPage() {
  const { mode } = usePreferences();
  const query = useQuery({ queryKey: ['pipeline', mode, 'config'], queryFn: ({ signal }) => configApi(mode).get(signal) });
  return <>
    <PageHeading title="Processing configuration" description="New runs copy these values into their parameters. Runs already created keep the values they started with."/>
    <QueryState query={query}>{query.data && <ConfigForm key={query.data.revision} config={query.data}/>}</QueryState>
  </>;
}

/**
 * The editable form of one configuration revision, then the history, then a save bar stuck to the bottom of the
 * window while anything changed (plan v0.9 section 3.8): what changed, an optional note kept with the revision,
 * Discard and Save. Leaving the page with unsaved changes asks first.
 */
function ConfigForm({ config }: { config: ProcessingConfig }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient();
  const initial = useMemo(() => Object.fromEntries(config.fields.map(f => [f.key, asText(config.values[f.key])])), [config]);
  const [draft, setDraft] = useState(initial), [note, setNote] = useState(''), [noteOpen, setNoteOpen] = useState(false), [error, setError] = useState<string | null>(null);
  const kinds = Object.fromEntries(config.fields.map(f => [f.key, f.kind]));
  const { changes, invalid } = changedValues(config.values, draft, kinds);
  const changed = Object.keys(changes);
  // A field holding a non-number is an unsaved change too, so the bar stays and Save reports it.
  const edited = config.fields.filter(f => changed.includes(f.key) || f.key === invalid).map(f => f.label);
  const dirty = edited.length > 0;
  const save = useMutation({
    mutationFn: () => configApi(mode).update(config.revision, changes, note.trim()),
    onSuccess: saved => { client.setQueryData(['pipeline', mode, 'config'], saved); void client.invalidateQueries({ queryKey: ['pipeline', mode, 'config-history'] }); },
  });
  const blocker = useUnsavedChanges(dirty && !save.isSuccess);
  /** Save the changed values, or name the first field that is not a number. */
  function submit() {
    if (invalid) { const field = config.fields.find(f => f.key === invalid); setError(`${field?.label ?? invalid} ${t(field?.kind === 'multiselect' ? 'must include at least one option' : 'must be a number')}.`); return; }
    setError(null);
    save.mutate();
  }
  /** Drop every unsaved edit and the note. */
  function discard() { setDraft(initial); setNote(''); setNoteOpen(false); setError(null); save.reset(); }
  return <>
    <Panel title={t('Revision {rev}', { rev: config.revision })} description={`${t('Last changed {time}', { time: date(config.updated_at) })}${config.note ? ` · “${config.note}”` : ''}. ${t('The server checks the revision, so a change made elsewhere meanwhile is not overwritten.')}`}>
      <p className="muted">{t('LLM settings stay in the Processor environment. Embedding profiles are listed in trend_contracts/embedding_profiles.json; vectors of every profile stay cached, so switching back costs nothing.')}</p>
    </Panel>
    {configGroups.map(group => {
      // Hidden fields stay in the draft, so switching the method back shows (and saves) the values unchanged.
      const shown = config.fields.filter(f => f.group === group.id && fieldVisible(f, draft));
      const input = (f: ConfigField) => <ConfigInput key={f.key} field={f} value={draft[f.key] ?? ''} onChange={value => setDraft({ ...draft, [f.key]: value })}/>;
      return <Panel key={group.id} title={group.title} description={group.description}>
        <div className="form-grid">{shown.filter(f => !f.subgroup).map(input)}</div>
        {configSubgroups.filter(sub => shown.some(f => f.subgroup === sub.id)).map(sub => <details key={sub.id} className="config-subgroup" open={sub.open}>
          <summary>{t(sub.title)}</summary>
          <div className="form-grid">{shown.filter(f => f.subgroup === sub.id).map(input)}</div>
        </details>)}
      </Panel>;
    })}
    <ConfigHistory/>
    {dirty && <div className="save-bar" role="region" aria-label={t('Unsaved changes')}>
      <div className="save-bar-main">
        <span className="save-bar-summary"><strong>{t(edited.length === 1 ? '{count} change:' : '{count} changes:', { count: edited.length })}</strong> {edited.join(' · ')}</span>
        <div className="save-bar-actions">
          {!noteOpen && <Button variant="ghost" onClick={() => setNoteOpen(true)}><Plus size={15}/>{t('Add note')}</Button>}
          <Button variant="secondary" disabled={save.isPending} onClick={discard}><RotateCcw size={15}/>{t('Discard')}</Button>
          <Button busy={save.isPending} onClick={submit}><Save size={15}/>{t('Save as revision {rev}', { rev: config.revision + 1 })}</Button>
        </div>
      </div>
      {noteOpen && <Field label="Why (kept in the history)"><input autoFocus value={note} maxLength={500} onChange={e => setNote(e.target.value)} placeholder={t('Optional. For example: fewer tiny topics after the 66k backtest')}/></Field>}
      {error && <Notice>{error}</Notice>}
      <ErrorBox error={save.error}/>
    </div>}
    <Modal open={blocker.state === 'blocked'} onOpenChange={open => { if (!open) blocker.reset?.(); }} title="Leave without saving?" description={t(edited.length === 1 ? '{count} unsaved change will be lost.' : '{count} unsaved changes will be lost.', { count: edited.length })}>
      <div className="form-actions">
        <Button variant="secondary" onClick={() => blocker.reset?.()}>{t('Stay on this page')}</Button>
        <Button variant="danger" onClick={() => blocker.proceed?.()}>{t('Leave and discard')}</Button>
      </div>
    </Modal>
  </>;
}

/**
 * Ask before leaving with unsaved changes: the browser's own prompt on reload or tab close, and a blocker for
 * in-app navigation to another page (query-string changes on the same page are not blocked).
 *
 * @param active Whether there are unsaved changes.
 * @returns The router blocker; show a confirmation while its state is "blocked".
 */
function useUnsavedChanges(active: boolean) {
  useEffect(() => {
    if (!active) return;
    /** Trigger the browser's leave-page prompt. */
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [active]);
  return useBlocker(({ currentLocation, nextLocation }) => active && currentLocation.pathname !== nextLocation.pathname);
}

/** Configuration history, newest first. */
function ConfigHistory() {
  const t = useT(), { mode } = usePreferences();
  const query = useQuery({ queryKey: ['pipeline', mode, 'config-history'], queryFn: ({ signal }) => configApi(mode).history(signal) });
  return <Panel title="History" description="Every saved change with its values before and after.">
    <QueryState query={query}>{query.data && (query.data.length ? <div className="table-wrap"><table><thead><tr><th>{t('Revision')}</th><th>{t('When')}</th><th>{t('Changes')}</th><th>{t('Why')}</th></tr></thead><tbody>
      {query.data.map(entry => <tr key={entry.id}><td>{entry.revision}</td><td className="nowrap">{date(entry.at)}</td>
        <td><ul className="plain-list">{entry.changes.map(change => <li key={change.key}><code>{change.key}</code> {String(change.before ?? '—')} → <strong>{String(change.after)}</strong></li>)}</ul></td>
        <td>{entry.note || '—'}</td></tr>)}
    </tbody></table></div> : <Empty title="No changes yet" description="Revision 1 holds the values the server started with."/>)}</QueryState>
  </Panel>;
}

/** One override row as typed. */
export interface OverrideRow { key: string; value: string }

/**
 * Optional per-run parameter overrides for manual runs; the stored configuration is not changed.
 *
 * @param rows Current rows.
 * @param onChange Receives the new rows.
 * @param exclude Keys edited by dedicated controls instead of the advanced override list.
 * @param scope The lifetime the overrides apply to, displayed in the editor summary.
 */
export function RunOverrides({ rows, onChange, exclude = [], scope = 'run' }: { rows: OverrideRow[]; onChange: (rows: OverrideRow[]) => void; exclude?: string[]; scope?: 'run' | 'series' }) {
  const t = useT(), { mode } = usePreferences();
  const query = useQuery({ queryKey: ['pipeline', mode, 'config'], queryFn: ({ signal }) => configApi(mode).get(signal), enabled: mode !== 'demo' });
  if (mode === 'demo' || !query.data) return null;
  const config = query.data, used = new Set(rows.map(row => row.key));
  const free = config.fields.filter(f => !used.has(f.key) && !exclude.includes(f.key));
  return <details className="run-overrides" open={rows.length > 0}>
    <summary>{t(scope === 'run' ? 'Override parameters for this run only ({count})' : 'Override parameters for this series only ({count})', { count: rows.length })}</summary>
    {rows.map((row, index) => { const f = config.fields.find(item => item.key === row.key)!; return <div key={row.key} className="override-row">
      <ConfigInput field={f} value={row.value} onChange={value => onChange(rows.map((r, i) => i === index ? { ...r, value } : r))}/>
      <Button variant="ghost" onClick={() => onChange(rows.filter((_, i) => i !== index))}>{t('Remove')}</Button>
    </div>; })}
    {free.length > 0 && <Field label="Add a parameter"><select value="" onChange={e => { const f = config.fields.find(item => item.key === e.target.value); if (f) onChange([...rows, { key: f.key, value: asText(config.values[f.key]) }]); }}>
      <option value="">{t('Choose…')}</option>{configGroups.map(group => <optgroup key={group.id} label={t(group.title)}>{free.filter(f => f.group === group.id).map(f => <option key={f.key} value={f.key}>{f.label}</option>)}</optgroup>)}
    </select></Field>}
  </details>;
}

/**
 * Turn override rows into the request map, or name the first row whose number is invalid.
 *
 * @param rows Override rows.
 * @param fields Field descriptions from the configuration.
 * @returns Typed overrides or the label of an invalid row.
 */
export function overrideValues(rows: OverrideRow[], fields: ConfigField[]): { parameters: Record<string, ConfigValue>; invalid: string | null } {
  const parameters: Record<string, ConfigValue> = {};
  for (const row of rows) {
    const f = fields.find(item => item.key === row.key);
    if (!f) continue;
    if (f.kind === 'multiselect') {
      const value = row.value === '' ? f.options ?? [] : selectionValue(row.value);
      if (!value?.length || value.some(item => !f.options?.includes(item))) return { parameters: {}, invalid: f.label };
      parameters[row.key] = value;
      continue;
    }
    if (f.kind === 'enum') { parameters[row.key] = row.value; continue; }
    const value = Number(row.value);
    if (row.value.trim() === '' || !Number.isFinite(value)) return { parameters: {}, invalid: f.label };
    parameters[row.key] = value;
  }
  return { parameters, invalid: null };
}
