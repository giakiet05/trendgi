import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router';
import { Pause, Play, Plus, RotateCcw, Square } from 'lucide-react';
import { configApi } from '../../data/config-api';
import { opsApi } from '../../data/ops-api';
import { useDevMode } from '../../data/system-api';
import type { BacktestSeries } from '../../data/contracts';
import { Badge, Button, Empty, ErrorBox, Field, Modal, Notice, PageHeading, Panel, QueryState, Time } from '../../components/ui';
import { useVisible } from '../../lib/hooks';
import { usePreferences } from '../../app/context';

const POLL_MS = 3000;
const STEPS = [1, 2, 3, 4, 6, 8, 12, 24];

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
  const dev = useDevMode(), visible = useVisible(), client = useQueryClient();
  const [open, setOpen] = useState(false);
  const series = useQuery({ queryKey: ['pipeline', 'backtests'], queryFn: ({ signal }) => opsApi.backtests(signal), enabled: dev,
    refetchInterval: query => visible && query.state.data?.some(item => item.status === 'RUNNING') ? POLL_MS : false });
  const control = useMutation({ mutationFn: ({ id, action }: { id: string; action: 'pause' | 'resume' | 'cancel' | 'retry' }) => opsApi.controlBacktest(id, action),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['pipeline'] }); } });
  if (!dev) return <><PageHeading title="Backtests" description="Development-only feature."/><Notice>Backtests are available only when the backend runs in dev mode (APP_MODE=dev).</Notice></>;
  return <>
    <PageHeading title="Backtests" description="Evaluate past times one run after another. Each series keeps its own topics and trends, apart from live data."
      action={<Button onClick={() => setOpen(true)}><Plus size={15}/>New series</Button>}/>
    <ErrorBox error={control.error}/>
    <Panel>
      <QueryState query={series}>{series.data && (series.data.length ? <div className="table-wrap"><table><thead><tr><th>Series</th><th>Status</th><th>Progress</th><th>Window</th><th>Created</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody>
        {series.data.map(item => <SeriesRow key={item.id} series={item} busy={control.isPending} onControl={action => control.mutate({ id: item.id, action })}/>)}
      </tbody></table></div> : <Empty title="No backtest series" description="Create a series to evaluate a past window with the current processing settings."/>)}</QueryState>
    </Panel>
    <Modal open={open} onOpenChange={setOpen} title="New backtest series" description="Runs EVALUATE at every step from the start to the end, using the current processing settings and the documents already stored.">
      <CreateSeriesForm done={() => setOpen(false)}/>
    </Modal>
  </>;
}

/** One series with its progress, controls and a link to its results on the user pages. */
function SeriesRow({ series, busy, onControl }: { series: BacktestSeries; busy: boolean; onControl: (action: 'pause' | 'resume' | 'cancel' | 'retry') => void }) {
  const open = series.status === 'RUNNING' || series.status === 'PAUSED';
  return <tr>
    <td><strong>{series.name}</strong><small className="block muted">every {series.step_hours}h{series.parameter_overrides?.embedding_profile ? ` · ${series.parameter_overrides.embedding_profile}` : ''}{series.error ? ` · ${series.error}` : ''}</small></td>
    <td><Badge value={series.status}/></td>
    <td><div className="progress-track" aria-label={`${series.completed} of ${series.total} runs`}><span style={{ width: `${(series.completed / Math.max(1, series.total)) * 100}%` }}/></div><small className="muted">{series.completed}/{series.total} runs{series.active_run_id && <> · <Link className="text-link" to={`/admin/processing/runs/${series.active_run_id}`}>current run</Link></>}</small></td>
    <td className="muted nowrap"><Time value={series.from}/> → <Time value={series.to}/></td>
    <td className="muted nowrap"><Time value={series.created_at}/></td>
    <td><div className="row-actions">
      <Link className="button secondary" to={`/admin/trends?namespace=${encodeURIComponent(series.name)}`}>View results</Link>
      {series.status === 'RUNNING' && <Button variant="secondary" disabled={busy} onClick={() => onControl('pause')}><Pause size={15}/>Pause</Button>}
      {series.status === 'PAUSED' && <Button variant="secondary" disabled={busy} onClick={() => onControl('resume')}><Play size={15}/>Resume</Button>}
      {series.status === 'FAILED' && <Button variant="secondary" disabled={busy} onClick={() => onControl('retry')} title="Retry the run the series stopped at, then continue the series"><RotateCcw size={15}/>Retry</Button>}
      {open && <Button variant="secondary" disabled={busy} onClick={() => onControl('cancel')}><Square size={15}/>Cancel</Button>}
    </div></td>
  </tr>;
}

/** Form for a new series; the server validates again. */
function CreateSeriesForm({ done }: { done: () => void }) {
  const client = useQueryClient();
  const { mode } = usePreferences();
  const [name, setName] = useState(''), [from, setFrom] = useState(''), [to, setTo] = useState(''), [step, setStep] = useState(6), [formError, setFormError] = useState<string | null>(null);
  const [profile, setProfile] = useState('');
  const config = useQuery({ queryKey: ['pipeline', mode, 'config'], queryFn: ({ signal }) => configApi(mode).get(signal) });
  const profiles = config.data?.fields?.find(field => field.key === 'embedding_profile')?.options ?? [];
  const current = config.data?.values?.embedding_profile;
  const create = useMutation({ mutationFn: () => opsApi.createBacktest({ name, from: new Date(from).toISOString(), to: new Date(to).toISOString(), step_hours: step,
    ...(profile ? { parameters: { embedding_profile: profile } } : {}) }),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['pipeline', 'backtests'] }); done(); } });
  const count = runCount(from, to, step);
  /** Validate locally before sending. */
  function submit() {
    if (!/^[a-z0-9][a-z0-9-]{2,39}$/.test(name)) { setFormError('Name: 3-40 lowercase letters, digits or dashes.'); return; }
    if (!from || !to || Date.parse(from) >= Date.parse(to)) { setFormError('Choose a start earlier than the end.'); return; }
    if (Date.parse(to) > Date.now()) { setFormError('The end must not be in the future.'); return; }
    if (count > 200) { setFormError('A series can have at most 200 runs; shorten the window or use a longer step.'); return; }
    setFormError(null);
    create.mutate();
  }
  return <div className="form-stack">
    <Field label="Name" hint="Also the namespace of the series' topics and trends."><input id="backtest-name" value={name} onChange={e => setName(e.target.value.toLowerCase())} placeholder="nov-week-2"/></Field>
    <div className="form-grid">
      <Field label="From"><input id="backtest-from" type="datetime-local" value={from} onChange={e => setFrom(e.target.value)}/></Field>
      <Field label="To"><input id="backtest-to" type="datetime-local" value={to} onChange={e => setTo(e.target.value)}/></Field>
    </div>
    <Field label="Step"><select id="backtest-step" value={step} onChange={e => setStep(Number(e.target.value))}>{STEPS.map(value => <option key={value} value={value}>every {value} h</option>)}</select></Field>
    {profiles.length > 0 && <Field label="Embedding profile" hint="Fixed for every run of the series. Encode the window first with embed-corpus so runs do not call the encoder.">
      <select id="backtest-profile" value={profile} onChange={e => setProfile(e.target.value)}>
        <option value="">Live configuration ({typeof current === 'string' && current ? current : 'worker default'})</option>
        {profiles.map(option => <option key={option} value={option}>{option}</option>)}
      </select>
    </Field>}
    {count > 0 && <Notice>{count} runs. Each run also analyzes topics and trends with the LLM (about 6k tokens per run on the thesis dataset).</Notice>}
    {formError && <Notice>{formError}</Notice>}
    <ErrorBox error={create.error}/>
    <div className="form-actions"><Button variant="secondary" disabled={create.isPending} onClick={done}>Close</Button><Button busy={create.isPending} onClick={submit}>Start series</Button></div>
  </div>;
}
