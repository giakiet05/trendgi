import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router';
import { Pause, Play, Plus, RotateCcw, Square } from 'lucide-react';
import { configApi } from '../../data/config-api';
import { opsApi } from '../../data/ops-api';
import { useBacktestEnabled } from '../../data/system-api';
import { sourceNames, sources, type BacktestSeries, type Source } from '../../data/contracts';
import { Badge, Button, CheckField, Empty, ErrorBox, Facts, Field, Modal, Notice, PageHeading, Panel, QueryState } from '../../components/ui';
import { useNow } from '../../data/live-events';
import { date, workedTime } from '../../lib/format';
import { useVisible } from '../../lib/hooks';
import { usePreferences } from '../../app/context';
import { useT } from '../../lib/i18n';
import { overrideValues, RunOverrides, type OverrideRow } from './config';

const POLL_MS = 3000;
const STEPS = [1, 2, 3, 4, 6, 8, 12, 24];
const DEDICATED_PARAMETERS = ['analysis_mode', 'data_sources', 'discovery_scope'];
const ANALYSIS_MODES = [
  { value: 'none', label: 'No LLM', description: 'Code rules decide which clusters continue a topic. Topics keep the title of their most central post, without summary, sentiment or risk.' },
  { value: 'full', label: 'With LLM', description: 'The LLM judges every cluster and writes confirmed topics. Cached answers are reused; new ones cost tokens.' },
];

/** Models a series was created with, as one short text; empty when its LLM is off or it predates the record. */
export function modelsText(models: BacktestSeries['models']): string {
  if (!models) return '';
  return [...new Set([models.decision_model, models.response_model].filter(Boolean))].join(' + ');
}

/** Number of evaluation times of a series form, or 0 when the window is invalid. */
function runCount(from: string, to: string, step: number): number {
  const span = Date.parse(to) - Date.parse(from);
  return Number.isFinite(span) && span > 0 ? Math.floor(span / (step * 3_600_000)) + 1 : 0;
}

/**
 * Backtest series (dev mode, ADR-0020): EVALUATE runs at past times, one after another, in the series' own
 * topic namespace so the results never mix with live topics and trends. Results open on the user pages.
 */
export function BacktestsPage() {
  const t = useT(), enabled = useBacktestEnabled(), visible = useVisible(), client = useQueryClient();
  const [open, setOpen] = useState(false);
  const series = useQuery({ queryKey: ['pipeline', 'backtests'], queryFn: ({ signal }) => opsApi.backtests(signal), enabled,
    refetchInterval: query => visible && query.state.data?.some(item => item.status === 'RUNNING') ? POLL_MS : false });
  const control = useMutation({ mutationFn: ({ id, action }: { id: string; action: 'pause' | 'resume' | 'cancel' | 'retry' }) => opsApi.controlBacktest(id, action),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['pipeline'] }); } });
  useNow(Boolean(series.data?.some(item => item.working_since)));
  if (!enabled) return <><PageHeading title="Backtests" description="Backtests are currently disabled on this deployment."/><Notice>{t('Backtests require BACKTEST_ENABLED=true or APP_MODE=dev on the backend.')}</Notice></>;
  return <>
    <PageHeading title="Backtests" description="Evaluate past times one run after another. Each series keeps its own topics and trends, apart from live data."
      action={<Button onClick={() => setOpen(true)}><Plus size={15}/>{t('New series')}</Button>}/>
    <ErrorBox error={control.error}/>
    <Panel>
      <QueryState query={series}>{series.data && (series.data.length ? <div className="table-wrap"><table><thead><tr><th>{t('Series')}</th><th>{t('Status')}</th><th>{t('Progress')}</th><th>{t('Duration')}</th><th>{t('Window')}</th><th>{t('Created')}</th><th><span className="sr-only">{t('Actions')}</span></th></tr></thead><tbody>
        {series.data.map(item => <SeriesRow key={item.id} series={item} busy={control.isPending} onControl={action => control.mutate({ id: item.id, action })}/>)}
      </tbody></table></div> : <Empty title="No backtest series" description="Create a series to evaluate a past window with the current processing settings."/>)}</QueryState>
    </Panel>
    <Modal open={open} onOpenChange={setOpen} title="New backtest series" description="Evaluate stored documents at every step. Processing settings and your overrides are fixed when the series is created.">
      <CreateSeriesForm done={() => setOpen(false)}/>
    </Modal>
  </>;
}

/** One series with its progress, controls and a link to its results on the user pages. */
function SeriesRow({ series, busy, onControl }: { series: BacktestSeries; busy: boolean; onControl: (action: 'pause' | 'resume' | 'cancel' | 'retry') => void }) {
  const t = useT(), open = series.status === 'RUNNING' || series.status === 'PAUSED';
  const parameters = series.parameters ?? series.parameter_overrides ?? {};
  const analysis = ANALYSIS_MODES.find(mode => mode.value === parameters.analysis_mode)?.label ?? 'With LLM';
  const selected = Array.isArray(parameters.data_sources) ? parameters.data_sources.filter((source): source is Source => sources.includes(source as Source)) : sources;
  return <tr>
    <td><strong>{series.name}</strong><small className="block muted"><Facts items={[t('every {hours}h', { hours: series.step_hours }), t(analysis), modelsText(series.models) && <code>{modelsText(series.models)}</code>, typeof parameters.embedding_profile === 'string' && parameters.embedding_profile]}/></small>
      <small className="block muted"><Facts items={[selected.length === sources.length ? t('All sources') : selected.map(source => sourceNames[source]).join(', '), t(parameters.discovery_scope === 'seed_only' ? 'Seed only' : 'All discovery paths')]}/></small>
      <small className="block muted">{series.parameters ? `${series.config_revision ? t('Config revision {rev}', { rev: series.config_revision }) : t('Startup configuration')} ${t('fixed for this series')}` : t('Settings will be fixed before the next run')}</small>
      {series.error && <small className="block muted">{series.error}</small>}</td>
    <td><Badge value={series.status}/></td>
    <td><div className="progress-track" aria-label={`${series.completed} of ${series.total} runs`}><span style={{ width: `${(series.completed / Math.max(1, series.total)) * 100}%` }}/></div><small className="muted"><Facts items={[t('{done}/{total} runs', { done: series.completed, total: series.total }), series.active_run_id && <Link className="text-link" to={`/admin/processing/runs/${series.active_run_id}`}>{t('current run')}</Link>]}/></small></td>
    <td className="nowrap">{workedTime(series)}</td>
    <td className="muted nowrap">{date(series.from)} → {date(series.to)}</td>
    <td className="muted nowrap">{date(series.created_at)}</td>
    <td><div className="row-actions">
      <Link className="button secondary" to={`/admin/trends?namespace=${encodeURIComponent(series.name)}`}>{t('View results')}</Link>
      {series.status === 'RUNNING' && <Button variant="secondary" disabled={busy} onClick={() => onControl('pause')}><Pause size={15}/>{t('Pause')}</Button>}
      {series.status === 'PAUSED' && <Button variant="secondary" disabled={busy} onClick={() => onControl('resume')}><Play size={15}/>{t('Resume')}</Button>}
      {series.status === 'FAILED' && <Button variant="secondary" disabled={busy} onClick={() => onControl('retry')} title={t('Retry the run the series stopped at, then continue the series')}><RotateCcw size={15}/>{t('Retry')}</Button>}
      {open && <Button variant="secondary" disabled={busy} onClick={() => onControl('cancel')}><Square size={15}/>{t('Cancel')}</Button>}
    </div></td>
  </tr>;
}

/** Form for a new series; the server validates again. */
function CreateSeriesForm({ done }: { done: () => void }) {
  const t = useT(), client = useQueryClient();
  const { mode } = usePreferences();
  const [name, setName] = useState(''), [from, setFrom] = useState(''), [to, setTo] = useState(''), [step, setStep] = useState(6), [formError, setFormError] = useState<string | null>(null);
  const [analysisMode, setAnalysisMode] = useState('none'), [selectedSources, setSelectedSources] = useState<Source[]>([...sources]), [discoveryScope, setDiscoveryScope] = useState('all');
  const [rows, setRows] = useState<OverrideRow[]>([]);
  const config = useQuery({ queryKey: ['pipeline', mode, 'config'], queryFn: ({ signal }) => configApi(mode).get(signal) });
  const overrides = overrideValues(rows, config.data?.fields ?? []);
  const create = useMutation({ mutationFn: () => opsApi.createBacktest({ name, from: new Date(from).toISOString(), to: new Date(to).toISOString(), step_hours: step,
    parameters: { ...overrides.parameters, analysis_mode: analysisMode, data_sources: selectedSources, discovery_scope: discoveryScope } }),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['pipeline', 'backtests'] }); done(); } });
  const count = runCount(from, to, step);
  /** Validate locally before sending. */
  function submit() {
    if (!/^[a-z0-9][a-z0-9-]{2,39}$/.test(name)) { setFormError(t('Name: 3-40 lowercase letters, digits or dashes.')); return; }
    if (!from || !to || Date.parse(from) >= Date.parse(to)) { setFormError(t('Choose a start earlier than the end.')); return; }
    if (Date.parse(to) > Date.now()) { setFormError(t('The end must not be in the future.')); return; }
    if (count > 200) { setFormError(t('A series can have at most 200 runs; shorten the window or use a longer step.')); return; }
    if (selectedSources.length === 0) { setFormError(t('Select at least one data source.')); return; }
    if (overrides.invalid) { setFormError(t('Check the override for {field}.', { field: overrides.invalid })); return; }
    setFormError(null);
    create.mutate();
  }
  return <div className="form-stack">
    <Field label="Name" hint="Also the namespace of the series' topics and trends."><input id="backtest-name" value={name} onChange={e => setName(e.target.value.toLowerCase())} placeholder="nov-week-2"/></Field>
    <div className="form-grid">
      <Field label="From"><input id="backtest-from" type="datetime-local" value={from} onChange={e => setFrom(e.target.value)}/></Field>
      <Field label="To"><input id="backtest-to" type="datetime-local" value={to} onChange={e => setTo(e.target.value)}/></Field>
    </div>
    <Field label="Step"><select id="backtest-step" value={step} onChange={e => setStep(Number(e.target.value))}>{STEPS.map(value => <option key={value} value={value}>{t('every {hours} h', { hours: value })}</option>)}</select></Field>
    <Field label="LLM analysis" hint={ANALYSIS_MODES.find(option => option.value === analysisMode)?.description}>
      <select id="backtest-analysis" value={analysisMode} onChange={e => setAnalysisMode(e.target.value)}>
        {ANALYSIS_MODES.map(option => <option key={option.value} value={option.value}>{t(option.label)}</option>)}
      </select>
    </Field>
    <fieldset className="form-stack"><legend>{t('Data sources')}</legend><div className="form-grid">
      {sources.map(source => <CheckField key={source} label={sourceNames[source]} value={selectedSources.includes(source)} onChange={checked => setSelectedSources(checked ? sources.filter(item => item === source || selectedSources.includes(item)) : selectedSources.filter(item => item !== source))}/>)}
    </div></fieldset>
    <Field label="Discovery paths" hint="Seed only includes items observed from a configured seed, including items also found through keyword searches.">
      <select id="backtest-discovery" value={discoveryScope} onChange={e => setDiscoveryScope(e.target.value)}>
        <option value="all">{t('All discovery paths')}</option><option value="seed_only">{t('Seed only')}</option>
      </select>
    </Field>
    <RunOverrides rows={rows} onChange={setRows} exclude={DEDICATED_PARAMETERS} scope="series"/>
    {count > 0 && <Notice>{t('{count} runs. Settings are fixed for the whole series. Embeddings may still be computed when stored vectors are missing.', { count })}</Notice>}
    {formError && <Notice>{formError}</Notice>}
    <ErrorBox error={config.error}/>
    <ErrorBox error={create.error}/>
    <div className="form-actions"><Button variant="secondary" disabled={create.isPending} onClick={done}>{t('Close')}</Button><Button busy={create.isPending} disabled={!config.data} onClick={submit}>{t('Start series')}</Button></div>
  </div>;
}
