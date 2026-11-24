import { Fragment, useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import { v7 as uuid } from 'uuid';
import { ArrowRight, Boxes, CalendarClock, Check, ChevronLeft, ChevronRight, Database, FileText, House, Minus, Pause, Play, RefreshCw, RotateCcw, ScrollText, Square, X } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { RecordRow } from '../../components/records';
import { Badge, BackLink, Button, CheckField, Empty, ErrorBox, Field, Modal, Notice, PageHeading, Pagination, Panel, QueryState, SourceBadge, Time } from '../../components/ui';
import { palette } from '../../components/charts';
import { kindIcons, stepIcons } from './icons';
import { OffsetResetPanel } from './offset-reset';
import { overrideValues, RunOverrides } from './config';
import { IngestScheduleBar } from './schedule';
import { configApi } from '../../data/config-api';
import { pipelineApi } from '../../data/pipeline-api';
import { runLogsApi } from '../../data/run-logs-api';
import { LogViewer, useRunLog } from '../runs/run-log';
import { devToolsApi } from '../../data/devtools-api';
import { useDevMode } from '../../data/system-api';
import { useNow } from '../../data/live-events';
import { runSteps } from '../../data/demo-pipeline';
import { isActiveRun, pipelineKindNames, sourceNames, sources, type KafkaBacklog, type PipelineAction, type PipelineKind, type PipelineRun, type PipelineStep, type PipelineStepName, type Source, type StepStatus, type AnalyticsReset } from '../../data/contracts';
import { date, elapsed, number, pageNumber } from '../../lib/format';
import { useFilters } from '../../lib/hooks';

export const stepNames: Record<PipelineStepName, string> = { SEAL_INPUT: 'Seal input', STORE_OBSERVATIONS: 'Store observations', EXTRACT_OCR: 'Read text in images', BUILD_DOCUMENTS: 'Build documents',
  SELECT_DOCUMENTS: 'Select documents', EMBED_DOCUMENTS: 'Embed documents', FILTER_OFF_QUERY: 'Filter off-query posts', CLUSTER_DOCUMENTS: 'Cluster documents',
  MATCH_TOPICS: 'Match topics', ANALYZE_TOPICS: 'Analyze topics', EVALUATE_TRENDS: 'Evaluate trends', ANALYZE_TRENDS: 'Analyze trends', DISCOVER_TOPICS: 'Discover topics (retired)' };
const stepDescriptions: Record<PipelineStepName, string> = {
  SEAL_INPUT: 'Freeze Kafka offsets or the reprocess window, and the evaluation time T',
  STORE_OBSERVATIONS: 'Validate raw events, store observations and items',
  EXTRACT_OCR: 'OCR archived images (Modal GPU) that have no cached result; skipped while OCR is off',
  BUILD_DOCUMENTS: 'Clean and compose analysis text',
  SELECT_DOCUMENTS: 'Freeze documents of the cluster window without junk flags',
  EMBED_DOCUMENTS: 'Encode selected documents and search queries that have no vector yet',
  FILTER_OFF_QUERY: 'Drop keyword-search posts far from their query',
  CLUSTER_DOCUMENTS: 'UMAP, HDBSCAN and c-TF-IDF keywords on stored vectors',
  MATCH_TOPICS: 'Match clusters to existing topics so topic IDs stay stable',
  ANALYZE_TOPICS: 'LLM scores coherence and scope, and names and summarizes topics',
  EVALUATE_TRENDS: 'Observe topics at T, detect unusual attention and advance trend lifecycles',
  ANALYZE_TRENDS: 'LLM writes Vietnamese briefings, key events, entities, sentiment, risk and actions for open trends',
  DISCOVER_TOPICS: 'Former single topic step, split into select, filter, cluster and match',
};

/** Label of a step, falling back to its raw name for names this dashboard does not know. */
export function stepLabel(name: string): string { return (stepNames as Record<string, string>)[name] ?? name; }
const stageNames = { PREPROCESSING: 'Preprocessing', PROCESSING: 'Processing' };
const counterNames: Record<string, string> = {
  partitions: 'Partitions', records_sealed: 'Records sealed', expired_records: 'Expired before ingest', offset_resets: 'Offset resets',
  records_read: 'Records read', accepted: 'Accepted', replayed: 'Replayed (already stored)', items_written: 'Items updated', published_at_conflicts: 'Publication-time conflicts',
  items_selected: 'Items selected', documents_written: 'Documents written', empty_text: 'Empty text', short_text: 'Short text', transcript_borrowed: 'Transcript from older observation',
  images_cached: 'Images already read', images_read: 'Images read', images_with_text: 'Images with text', images_without_text: 'Images without text',
  images_failed: 'Images that failed', ocr_included: 'Documents with image text',
  documents_selected: 'Documents selected', documents_eligible: 'Documents to embed', embeddings_reused: 'Vectors reused', embeddings_created: 'Vectors created',
  queries: 'Search queries', query_embeddings_created: 'Query vectors created',
  documents_scored: 'Posts scored against their query', documents_off_query: 'Off-query posts excluded', documents_kept: 'Documents kept',
  topics_analyzed: 'Topics analyzed', topics_reused: 'Analyses reused', topics_flagged: 'Topics flagged incoherent', llm_input_tokens: 'LLM input tokens', llm_output_tokens: 'LLM output tokens',
  documents_clustered: 'Documents clustered', clusters: 'Clusters', outliers: 'Outliers', topics_created: 'New topics', topics_matched: 'Matched topics', candidate_topics: 'Candidate topics',
  topics_evaluated: 'Topics evaluated', trends_created: 'Trends created', trends_archived: 'Trends archived',
  trends_analyzed: 'Trends analyzed', trends_reused: 'Trend analyses reused',
};
/** Human label for a counter, including per-reason rejection counters. */
function counterName(key: string): string {
  if (counterNames[key]) return counterNames[key];
  for (const [prefix, label] of [['rejected_', 'Rejected'], ['documents_excluded_', 'Excluded'], ['topics_', 'Topics'], ['trends_', 'Trends']] as const) {
    if (key.startsWith(prefix)) return `${label} · ${key.slice(prefix.length).replaceAll('_', ' ').toLowerCase()}`;
  }
  return key;
}

/** What a run produced, in one short phrase for the run table. */
function runOutput(run: PipelineRun): string {
  if (run.kind === 'EVALUATE') return `T = ${date(run.sealed?.evaluated_at ?? run.evaluated_at)}`;
  const documents = stepCounts(run, 'BUILD_DOCUMENTS')?.documents_written;
  const accepted = run.kind === 'INGEST' ? stepCounts(run, 'STORE_OBSERVATIONS')?.accepted : undefined;
  const parts = [accepted != null ? `${number(accepted)} events` : null, documents != null ? `${number(documents)} documents` : null].filter(Boolean);
  return parts.length ? parts.join(' · ') : '—';
}

/** Short, stable label for a run in tables and headings. */
export function runLabel(run: Pick<PipelineRun, 'kind' | 'id'>): string { return `${pipelineKindNames[run.kind]} · ${run.id.slice(-8)}`; }

/** Counters of the latest completed attempt of a step. */
function stepCounts(run: PipelineRun, name: PipelineStepName): Record<string, number> | null {
  return runSteps(run).find(step => step.name === name)?.attempts.filter(a => a.status === 'COMPLETED').at(-1)?.counts ?? null;
}

/** Elapsed time of an attempt, or of the whole step history. */

/** Run list with start actions; runs are created and controlled through the Backend. */
export function PipelinePage() {
  const { mode } = usePreferences(), filters = useFilters(), api = pipelineApi(mode);
  const options = { 'filter[kind]': filters.params.get('kind') || undefined, 'filter[status]': filters.params.get('status') || undefined, 'page[number]': pageNumber(filters.params.get('page')), 'page[size]': 10 };
  const summary = useQuery({ queryKey: ['pipeline', mode, 'summary'], queryFn: ({ signal }) => api.summary(signal) });
  const runs = useQuery({ queryKey: ['pipeline', mode, 'runs', options], queryFn: ({ signal }) => api.runs(options, signal) });
  const dev = useDevMode();
  const resets = useQuery({ queryKey: ['pipeline', mode, 'resets'], queryFn: ({ signal }) => devToolsApi(mode).resets(signal), enabled: dev });
  const data = summary.data, latest = data?.documents.at(-1), active = data?.active_run;
  useNow(Boolean(active) || Boolean(runs.data?.items.some(run => isActiveRun(run.status))));
  return <>
    <PageHeading title="Processing runs" description="Each step is one Processor job; runs can be paused between steps, cancelled or retried."
      action={<StartActions disabled={Boolean(active)}/>}/>
    <IngestScheduleBar/>
    <QueryState query={summary}>{data && <>
      {active && <Notice>Run <Link className="text-link" to={`/admin/processing/runs/${active.id}`}>{runLabel(active)}</Link> is {active.status.toLowerCase().replaceAll('_', ' ')}. Only one pipeline runs at a time.</Notice>}
      <ol className="data-flow" aria-label="Stored data, from raw events to analysis documents">
        <li><Database size={18}/><strong>{number(data.observations)}</strong><span>raw observations</span><small>one per accepted Kafka event</small></li>
        <li aria-hidden="true" className="flow-arrow"><ArrowRight size={18}/></li>
        <li><Boxes size={18}/><strong>{number(data.items)}</strong><span>content items</span><small>unique source + external ID</small></li>
        <li aria-hidden="true" className="flow-arrow"><ArrowRight size={18}/></li>
        <li><FileText size={18}/><strong>{latest ? number(latest.documents) : '0'}</strong><span>analysis documents{latest ? ` (${latest.version})` : ''}</span><small>{latest ? `${number(latest.empty_text)} empty · ${number(latest.short_text)} short, kept and flagged` : 'no documents built yet'}</small></li>
      </ol>
      <BacklogPanel backlog={data.backlog}/>
      <OffsetResetPanel disabled={active?.kind === 'INGEST'}/>
    </>}</QueryState>
    <Panel title="Run history" action={<Link className="button secondary" to="/admin/processing/documents"><FileText size={15}/>Browse documents</Link>}>
      <div className="filters">
        <Field label="Kind"><select value={filters.params.get('kind') || ''} onChange={e => filters.set('kind', e.target.value)}><option value="">All kinds</option><option value="INGEST">Ingest</option><option value="REPROCESS">Reprocess</option><option value="EVALUATE">Evaluate</option></select></Field>
        <Field label="Status"><select value={filters.params.get('status') || ''} onChange={e => filters.set('status', e.target.value)}><option value="">All statuses</option>{['RUNNING', 'PAUSED', 'COMPLETED', 'FAILED', 'CANCELLED', 'UNKNOWN'].map(s => <option key={s} value={s}>{s}</option>)}</select></Field>
      </div>
      <QueryState query={runs}>{runs.data && (runs.data.items.length ? <>
        <div className="table-wrap"><table><thead><tr><th>Kind</th><th>Run</th><th>Status</th><th>Steps</th><th>Output</th><th>Duration</th><th>Requested</th></tr></thead><tbody>
          {withResets(runs.data.items, resets.data ?? [], runs.data.page.number === 1).map(row => { if ('reset' in row) return <tr key={`reset-${row.reset.id}`} className="reset-row">
            <td colSpan={7}><RotateCcw size={14}/>Analytics reset <Time value={row.reset.at}/> · {row.reset.include_backtests ? 'live data and every backtest series' : 'live data'} · earlier evaluations no longer bound the evaluation time</td>
          </tr>; const run = row.run; const steps = runSteps(run); return <RecordRow key={run.id} to={`/admin/processing/runs/${run.id}`}>
            <td><div className="run-kind"><span className="kind-icon small">{kindIcons[run.kind]}</span><div><strong>{pipelineKindNames[run.kind]}</strong><small>{run.trigger === 'SCHEDULED' ? 'Scheduled' : run.trigger === 'BACKTEST' ? 'Backtest' : 'Manual'}{typeof run.parameters?.topic_namespace === 'string' && <> · <span className="dev-tag">{run.parameters.topic_namespace}</span></>}{run.overrides?.length ? <> · <span className="override-tag" title={run.overrides.map(change => change.key).join(', ')}>{run.overrides.length} override{run.overrides.length > 1 ? 's' : ''}</span></> : null}</small></div></div></td>
            <td><Link className="record-title mono" to={`/admin/processing/runs/${run.id}`}>{run.id.slice(-8)}</Link><small>{run.preprocessing_version ? `Preprocessing ${run.preprocessing_version}` : 'Version pending'}</small></td>
            <td><Badge value={run.status}/></td>
            <td><StepDots steps={steps}/></td>
            <td className="muted">{runOutput(run)}</td>
            <td className="muted nowrap">{run.started_at ? elapsed(run.started_at, run.finished_at) : '—'}</td>
            <td className="muted nowrap"><Time value={run.requested_at}/></td>
          </RecordRow>; })}
        </tbody></table></div>
        <Pagination page={runs.data.page} onPage={value => filters.set('page', String(value))}/>
      </> : <Empty title="No pipeline runs" description="Start an ingest run to process new Kafka events."/>)}</QueryState>
    </Panel>
  </>;
}

/** One row of the run history: a run, or the moment analytics were reset. */
type HistoryRow = { run: PipelineRun } | { reset: AnalyticsReset };

/**
 * Place analytics resets among runs listed newest first (plan v0.6, Q2): a reset goes right above the first
 * run requested before it. Resets newer than every run appear on the first page only; resets older than
 * every run of a page are left for a later page.
 *
 * @param runs Runs of one page, newest first.
 * @param resets Resets, any order.
 * @param firstPage Whether this is the first page.
 * @returns Rows in display order.
 */
export function withResets(runs: PipelineRun[], resets: AnalyticsReset[], firstPage: boolean): HistoryRow[] {
  const pending = [...resets].sort((a, b) => b.at.localeCompare(a.at));
  const rows: HistoryRow[] = [];
  const newest = runs[0]?.requested_at;
  for (const run of runs) {
    while (pending.length && pending[0].at > run.requested_at) {
      const reset = pending.shift()!;
      if (firstPage || (newest !== undefined && reset.at <= newest)) rows.push({ reset });
    }
    rows.push({ run });
  }
  return rows;
}

/** Kafka events waiting for the next ingest run; replaces consumer-group lag, which this pipeline does not use. */
function BacklogPanel({ backlog }: { backlog: KafkaBacklog }) {
  const max = Math.max(1, ...backlog.partitions.map(p => p.pending));
  return <Panel title="Kafka backlog" description="Events waiting for the next ingest run, per source.">
    {!backlog.available ? <Notice>Backlog unavailable: the Processor worker could not read Kafka watermarks.</Notice> : <>
      {backlog.expired > 0 && <Notice>{number(backlog.expired)} events left Kafka retention before any run ingested them. They cannot be recovered; run ingest more often than the topic retention.</Notice>}
      <div className="detail-pair"><span>Pending events</span><strong>{number(backlog.pending)}</strong></div>
      {backlog.partitions.length > 0 && <ul className="backlog-bars">{backlog.partitions.map(p => { const source = sources.find(s => p.topic === `raw-${s}`); return <li key={`${p.topic}-${p.partition}`}>
        {source ? <SourceBadge source={source}/> : <code>{p.topic}</code>}
        <div className="bar-track"><span style={{ width: `${(p.pending / max) * 100}%`, background: source ? palette[source] : 'var(--primary)' }}/></div>
        <strong className="numeric">{number(p.pending)}</strong>
        {p.expired > 0 && <Badge value="FAILED">{number(p.expired)} expired</Badge>}
      </li>; })}</ul>}
      {backlog.partitions.length ? <details className="tech-details"><summary>Kafka offsets</summary><p className="muted text-sm">Kafka watermarks compared with the end offsets of the last completed ingest run; the pipeline stores offsets per run instead of using a consumer group.</p><div className="table-wrap"><table><thead><tr><th>Topic</th><th>Partition</th><th>Next offset</th><th>Latest offset</th><th>Pending</th><th>Expired</th></tr></thead><tbody>
        {backlog.partitions.map(p => <tr key={`${p.topic}-${p.partition}`}><td><code>{p.topic}</code></td><td>{p.partition}</td><td>{number(p.next)}</td><td>{number(p.high)}</td><td>{number(p.pending)}</td><td>{p.expired ? <Badge value="FAILED">{number(p.expired)}</Badge> : '0'}</td></tr>)}
      </tbody></table></div></details> : <Empty title="No raw topics found" description="Kafka reported no partitions for the raw topics."/>}
    </>}
  </Panel>;
}

/** Compact per-step status markers for tables. */
function StepDots({ steps }: { steps: PipelineStep[] }) {
  return <span className="step-dots" aria-label={steps.map(s => `${stepLabel(s.name)}: ${s.status}`).join(', ')}>{steps.map(step => <span key={step.name} className={`step-dot ${step.status.toLowerCase()}`} title={`${stepLabel(step.name)} · ${step.status}`}/>)}</span>;
}

/** Start buttons: ingest directly, reprocess through a window form. */
function StartActions({ disabled }: { disabled: boolean }) {
  const { mode } = usePreferences(), client = useQueryClient(), navigate = useNavigate();
  const [open, setOpen] = useState(false), [evaluateOpen, setEvaluateOpen] = useState(false), [at, setAt] = useState('');
  const [from, setFrom] = useState(''), [until, setUntil] = useState(''), [selected, setSelected] = useState<Source[]>([]);
  const [formError, setFormError] = useState<string | null>(null), [overrides, setOverrides] = useState<{ key: string; value: string }[]>([]);
  const config = useQuery({ queryKey: ['pipeline', mode, 'config'], queryFn: ({ signal }) => configApi(mode).get(signal), enabled: mode !== 'demo' && (open || evaluateOpen) });
  const create = useMutation({
    mutationFn: ({ kind, criteria, evaluatedAt = null, parameters }: { kind: PipelineKind; criteria: Parameters<ReturnType<typeof pipelineApi>['create']>[1]; evaluatedAt?: string | null; parameters?: Record<string, number | string> }) =>
      pipelineApi(mode).create(kind, criteria, uuid(), evaluatedAt, parameters),
    onSuccess: run => { setOpen(false); setEvaluateOpen(false); void client.invalidateQueries({ queryKey: ['pipeline', mode] }); navigate(`/admin/processing/runs/${run.id}`); },
  });
  /** Evaluate trends at a past time T (backtest); T must not be earlier than the last completed evaluation. */
  function evaluate() {
    if (!at || Date.parse(at) > Date.now()) { create.reset(); setFormError('Choose an evaluation time that is not in the future.'); return; }
    const { parameters, invalid } = overrideValues(overrides, config.data?.fields ?? []);
    if (invalid) { create.reset(); setFormError(`${invalid} must be a number.`); return; }
    setFormError(null);
    create.mutate({ kind: 'EVALUATE', criteria: null, evaluatedAt: new Date(at).toISOString(), parameters });
  }
  /** Validate the window locally before sending; the server validates again. */
  function reprocess() {
    if (!from || !until || Date.parse(from) >= Date.parse(until)) { create.reset(); setFormError('Choose a start earlier than the end.'); return; }
    const { parameters, invalid } = overrideValues(overrides, config.data?.fields ?? []);
    if (invalid) { create.reset(); setFormError(`${invalid} must be a number.`); return; }
    setFormError(null);
    create.mutate({ kind: 'REPROCESS', criteria: { sources: selected.length ? selected : null, last_seen_from: new Date(from).toISOString(), last_seen_until: new Date(until).toISOString() }, parameters });
  }
  return <div className="row-actions">
    <Button busy={create.isPending && !open} disabled={disabled || create.isPending} onClick={() => create.mutate({ kind: 'INGEST', criteria: null })}><Play size={15}/>Run ingest</Button>
    <Button variant="secondary" disabled={disabled || create.isPending} onClick={() => { setOpen(true); create.reset(); }}><RotateCcw size={15}/>Reprocess…</Button>
    <Button variant="secondary" disabled={disabled || create.isPending} onClick={() => { setEvaluateOpen(true); setFormError(null); create.reset(); }}><CalendarClock size={15}/>Evaluate at…</Button>
    {!open && !evaluateOpen && <ErrorBox error={create.error}/>}
    <Modal open={evaluateOpen} onOpenChange={value => { if (!create.isPending) setEvaluateOpen(value); }} title="Evaluate trends at a time" description="Run only the Processing stage at time T on stored documents. Times must increase from one evaluation to the next.">
      <Field label="Evaluation time T"><input type="datetime-local" value={at} onChange={e => setAt(e.target.value)}/></Field>
      <RunOverrides rows={overrides} onChange={setOverrides}/>
      {formError && <Notice>{formError}</Notice>}
      <ErrorBox error={create.error}/>
      <div className="form-actions"><Button variant="secondary" disabled={create.isPending} onClick={() => setEvaluateOpen(false)}>Close</Button><Button busy={create.isPending} onClick={evaluate}>Start evaluation</Button></div>
    </Modal>
    <Modal open={open} onOpenChange={value => { if (!create.isPending) setOpen(value); }} title="Reprocess stored items" description="Rebuild analysis documents of items last seen in this window from MongoDB. Kafka is not read.">
      <div className="form-grid">
        <Field label="Last seen from"><input type="datetime-local" value={from} onChange={e => setFrom(e.target.value)}/></Field>
        <Field label="Last seen until"><input type="datetime-local" value={until} onChange={e => setUntil(e.target.value)}/></Field>
      </div>
      <fieldset className="check-group"><legend>Sources (none selected = all)</legend>{sources.map(source => <CheckField key={source} label={sourceNames[source]} value={selected.includes(source)} onChange={value => setSelected(value ? [...selected, source] : selected.filter(s => s !== source))}/>)}</fieldset>
      <RunOverrides rows={overrides} onChange={setOverrides}/>
      {formError && <Notice>{formError}</Notice>}
      <ErrorBox error={create.error}/>
      <div className="form-actions"><Button variant="secondary" disabled={create.isPending} onClick={() => setOpen(false)}>Close</Button><Button busy={create.isPending} onClick={reprocess}>Start reprocess</Button></div>
    </Modal>
  </div>;
}

/** CI-style view of one run with controls and step details. */
export function PipelineRunPage() {
  const { id = '' } = useParams(), { mode } = usePreferences();
  const query = useQuery({ queryKey: ['pipeline', mode, 'run', id], queryFn: ({ signal }) => pipelineApi(mode).run(id, signal) });
  const run = query.data;
  return <>
    <BackLink to="/admin/processing">Processing runs</BackLink>
    <PageHeading title={run ? runLabel(run) : 'Pipeline run'} description={run ? `Requested ${date(run.requested_at)}${run.preprocessing_version ? ` · preprocessing ${run.preprocessing_version}` : ''}${run.sealed?.evaluated_at ? ` · evaluated at ${date(run.sealed.evaluated_at)}` : ''}` : 'Loading run details.'} action={<Button variant="secondary" onClick={() => { void query.refetch(); }}><RefreshCw size={15}/>Refresh</Button>}/>
    <QueryState query={query}>{run && <RunView run={run}/>}</QueryState>
  </>;
}

/** Short subtitle of a graph lane, keyed by the lane's first step. */
const laneSubtitles: Partial<Record<PipelineStepName, string>> = { SEAL_INPUT: 'Kafka → documents', SELECT_DOCUMENTS: 'Documents → clusters', MATCH_TOPICS: 'Topics & trends' };
/** Steps per graph lane: wide enough for full names, short enough to need no horizontal scroll. */
const LANE_SIZE = 4;

type StepTone = 'completed' | 'running' | 'failed' | 'cancelled' | 'pending';

/** Visual tone of a step status. */
function toneOf(status: StepStatus): StepTone {
  if (status === 'COMPLETED') return 'completed';
  if (status === 'RUNNING' || status === 'QUEUED' || status === 'CANCEL_REQUESTED') return 'running';
  if (status === 'FAILED' || status === 'UNKNOWN') return 'failed';
  if (status === 'CANCELLED') return 'cancelled';
  return 'pending';
}

/** Round status marker; the status itself is spoken by screen readers and read by tests. */
function StepStatusIcon({ status }: { status: StepStatus }) {
  const tone = toneOf(status);
  return <span className={`step-status ${tone}`}>
    {tone === 'completed' ? <Check size={11} strokeWidth={3}/> : tone === 'failed' ? <X size={11} strokeWidth={3}/> : tone === 'cancelled' ? <Minus size={11} strokeWidth={3}/> : null}
    <span className="sr-only">{statusLabel(status)}</span>
  </span>;
}

/** Human status of a step. */
function statusLabel(status: StepStatus): string {
  return ({ PENDING: 'Pending', QUEUED: 'Queued', RUNNING: 'Running', CANCEL_REQUESTED: 'Cancelling', COMPLETED: 'Completed', FAILED: 'Failed', CANCELLED: 'Cancelled', UNKNOWN: 'Unknown' } as const)[status];
}

/** Duration of the latest attempt, empty before the step starts. */
function stepDuration(step: PipelineStep): string {
  const last = step.attempts.at(-1);
  return last?.started_at ? elapsed(last.started_at, last.finished_at) : '';
}

/** Split a list into consecutive chunks. */
function chunks<T>(items: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size));
  return out;
}

/** Which part of a run is open: the summary, the whole log, or one step. */
type RunSelection = { view: 'summary' } | { view: 'log' } | { view: 'step'; step: PipelineStep };

/** Render the loaded run: a step sidebar beside the summary, the full log or one step (GitHub Actions layout). */
function RunView({ run }: { run: PipelineRun }) {
  // Re-render every second while the run is active so running durations count up without a request.
  useNow(isActiveRun(run.status));
  const steps = runSteps(run);
  const [params, setParams] = useSearchParams();
  const wanted = params.get('step');
  const current = steps.find(step => step.name === wanted);
  const selection: RunSelection = wanted === 'log' ? { view: 'log' } : current ? { view: 'step', step: current } : { view: 'summary' };
  /** Open a step, the full log (`log`) or the summary (null); kept in the URL so it survives reloads and can be shared. */
  const open = (value: string | null) => setParams(current => { const next = new URLSearchParams(current); if (value) next.set('step', value); else next.delete('step'); return next; });
  const index = selection.view === 'step' ? steps.indexOf(selection.step) : -1;
  useEffect(() => {
    if (index < 0) return;
    /** Arrow keys move between steps unless the reader is typing. */
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (event.altKey || event.ctrlKey || event.metaKey || target?.closest('input, select, textarea, [contenteditable=true]')) return;
      const next = event.key === 'ArrowRight' ? steps[index + 1] : event.key === 'ArrowLeft' ? steps[index - 1] : undefined;
      if (next) { event.preventDefault(); open(next.name); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });
  return <>
    <Controls run={run}/>
    {(stepCounts(run, 'SEAL_INPUT')?.expired_records ?? 0) > 0 && <Notice>{number(stepCounts(run, 'SEAL_INPUT')!.expired_records)} events had already left Kafka retention when this run sealed its input; they were skipped and cannot be recovered.</Notice>}
    <div className="run-layout">
      <nav className="run-nav" aria-label="Run steps">
        <button type="button" className={`run-nav-item ${selection.view === 'summary' ? 'selected' : ''}`} aria-current={selection.view === 'summary' ? 'page' : undefined} onClick={() => open(null)}><House size={15}/>Summary</button>
        {run.stages.map(stage => <div key={stage.name} className="run-nav-group">
          <h3>{stageNames[stage.name]}</h3>
          {stage.steps.length ? stage.steps.map(step => <button key={step.name} type="button" title={stepDescriptions[step.name]}
            className={`run-nav-item run-nav-step ${toneOf(step.status)} ${selection.view === 'step' && selection.step.name === step.name ? 'selected' : ''}`}
            aria-current={selection.view === 'step' && selection.step.name === step.name ? 'page' : undefined} onClick={() => open(step.name)}>
            <StepStatusIcon status={step.status}/><span className="run-nav-name">{stepLabel(step.name)}</span><span className="run-nav-time">{stepDuration(step)}</span>
          </button>) : <p className="run-nav-note">Not configured</p>}
        </div>)}
        <button type="button" className={`run-nav-item run-nav-log ${selection.view === 'log' ? 'selected' : ''}`} aria-current={selection.view === 'log' ? 'page' : undefined} onClick={() => open('log')}><ScrollText size={15}/>Full run log</button>
      </nav>
      <div className="run-main">
        {selection.view === 'summary' && <RunSummary run={run} onOpen={open}/>}
        {selection.view === 'log' && <FullRunLog run={run}/>}
        {selection.view === 'step' && <StepView key={selection.step.name} run={run} step={selection.step} index={index} total={steps.length}
          onMove={offset => { const next = steps[index + offset]; if (next) open(next.name); }}/>}
      </div>
    </div>
  </>;
}

/** The run at a glance: the step graph, headline counters, why it stopped and its input. */
function RunSummary({ run, onOpen }: { run: PipelineRun; onOpen: (step: string | null) => void }) {
  const steps = runSteps(run);
  const stopped = steps.find(step => ['FAILED', 'UNKNOWN', 'CANCELLED', 'RUNNING', 'QUEUED', 'CANCEL_REQUESTED'].includes(step.status));
  const highlights = ([['SEAL_INPUT', 'records_sealed', 'Kafka records sealed'], ['STORE_OBSERVATIONS', 'accepted', 'Events accepted'], ['BUILD_DOCUMENTS', 'documents_written', 'Documents built'],
    ['CLUSTER_DOCUMENTS', 'documents_clustered', 'Documents clustered'], ['CLUSTER_DOCUMENTS', 'clusters', 'Clusters'], ['EVALUATE_TRENDS', 'trends_created', 'Trends created']] as const)
    .map(([step, key, label]) => ({ label, value: stepCounts(run, step)?.[key] })).filter(item => item.value != null);
  // Cards of zeros say nothing a reader needs; the counters stay on each step.
  const showHighlights = highlights.some(item => item.value! > 0);
  return <>
    <Panel title="Pipeline" description="Each box is one Processor job. Select a step to open its log."
      action={stopped && <Button variant="secondary" onClick={() => onOpen(stopped.name)}><ScrollText size={15}/>{statusLabel(stopped.status)} at {stepLabel(stopped.name)}</Button>}>
      <RunGraph run={run} onOpen={onOpen}/>
    </Panel>
    {run.error && <Notice>{run.error.code}: {run.error.message}</Notice>}
    {showHighlights && <div className="run-highlights">{highlights.map(item => <div key={item.label}><strong>{number(item.value!)}</strong><span>{item.label}</span></div>)}</div>}
    {run.parameters && <RunParameters run={run}/>}
    <Panel title={({ INGEST: 'Sealed Kafka input', REPROCESS: 'Reprocess window', EVALUATE: 'Evaluation time' } as const)[run.kind]} description={run.sealed ? 'Frozen by SEAL_INPUT; retries reuse exactly this input.' : 'Not sealed yet.'}>
      {run.kind === 'EVALUATE' ? <dl className="definition-list"><dt>Evaluated at (T)</dt><dd>{date(run.sealed?.evaluated_at ?? run.evaluated_at)}</dd></dl> : run.kind === 'INGEST' ? (run.sealed?.offsets.length ? <div className="table-wrap"><table><thead><tr><th>Source</th><th>Partition</th><th>Start</th><th>End (exclusive)</th><th className="numeric">Records</th></tr></thead><tbody>
        {run.sealed.offsets.map(o => { const source = sources.find(s => o.topic === `raw-${s}`); return <tr key={`${o.topic}-${o.partition}`}><td>{source ? <SourceBadge source={source}/> : <code>{o.topic}</code>}</td><td>{o.partition}</td><td>{number(o.start_offset)}</td><td>{number(o.end_offset)}</td><td className="numeric strong">{number(o.end_offset - o.start_offset)}</td></tr>; })}
      </tbody></table></div> : <Empty title="No offsets sealed yet" description="SEAL_INPUT freezes the Kafka ranges before ingesting."/>) : run.criteria && <dl className="definition-list">
        <dt>Last seen from</dt><dd>{date(run.criteria.last_seen_from)}</dd>
        <dt>Last seen until</dt><dd>{date(run.criteria.last_seen_until)} (exclusive)</dd>
        <dt>Sources</dt><dd>{run.criteria.sources?.length ? run.criteria.sources.map(s => sourceNames[s] ?? s).join(', ') : 'All sources'}</dd>
      </dl>}
      {stepCounts(run, 'BUILD_DOCUMENTS') && <Link className="button secondary" to={`/admin/processing/documents?run_id=${run.id}`}><FileText size={15}/>Documents built by this run</Link>}
    </Panel>
  </>;
}

/** Read a dotted key (`detection.z_threshold`) from the nested parameter snapshot. */
export function parameterValue(parameters: Record<string, unknown>, key: string): unknown {
  return key.split('.').reduce<unknown>((value, part) => (value && typeof value === 'object' ? (value as Record<string, unknown>)[part] : undefined), parameters);
}

/** Display a parameter value; a missing value is the code default. */
function showValue(value: unknown): string {
  if (value === null || value === undefined) return 'default';
  return typeof value === 'number' ? number(value) : String(value);
}

/**
 * The processing parameters this run snapshotted, grouped like the Configuration page; values overridden for
 * this run only are highlighted with the configuration value they replaced.
 */
export function RunParameters({ run }: { run: PipelineRun }) {
  const { mode } = usePreferences();
  const config = useQuery({ queryKey: ['pipeline', mode, 'config'], queryFn: ({ signal }) => configApi(mode).get(signal), enabled: mode !== 'demo' });
  const parameters = run.parameters ?? {}, overrides = new Map((run.overrides ?? []).map(change => [change.key, change]));
  const fields = config.data?.fields ?? [];
  const groups = [...new Set(fields.map(field => field.group))];
  const source = run.config_revision ? `Snapshot of configuration revision ${run.config_revision}` : 'Snapshot of the environment values (no stored revision)';
  return <Panel title="Parameters" description={`${source}${overrides.size ? ` · ${overrides.size} overridden for this run` : ''}. Retries reuse exactly these values.`}>
    {fields.length ? <div className="parameter-groups">{groups.map(group => <section key={group}>
      <h3>{group}</h3>
      <dl>{fields.filter(field => field.group === group).map(field => { const change = overrides.get(field.key); return <div key={field.key} className={change ? 'overridden' : ''}>
        <dt title={field.description}>{field.label}</dt>
        <dd>{showValue(parameterValue(parameters, field.key))}{change && <small>override · config {showValue(change.before)}</small>}</dd>
      </div>; })}</dl>
    </section>)}</div> : <pre className="parameter-json">{JSON.stringify(parameters, null, 2)}</pre>}
  </Panel>;
}

/** Steps as lanes of arrows, top to bottom; an elbow leads from the end of a lane to the start of the next. */
function RunGraph({ run, onOpen }: { run: PipelineRun; onOpen: (step: string) => void }) {
  const lanes = run.stages.flatMap(stage => stage.steps.length
    ? chunks(stage.steps, LANE_SIZE).map((steps, part) => ({ stage: stage.name, part, steps }))
    : [{ stage: stage.name, part: 0, steps: [] as PipelineStep[] }]);
  return <div className="run-graph">{run.stages.map(stage => <section key={stage.name} aria-label={stageNames[stage.name]}>
    {lanes.filter(lane => lane.stage === stage.name).map(lane => { const position = lanes.indexOf(lane), before = lanes[position - 1]?.steps.at(-1);
      return <div key={`${lane.stage}-${lane.part}`}>
        {position > 0 && <div className="graph-turn" aria-hidden="true"><span className={before?.status === 'COMPLETED' ? 'done' : ''}><i/></span></div>}
        <div className="graph-lane">
          <div className="graph-lane-label">{stageNames[lane.stage]}{lane.steps[0] && laneSubtitles[lane.steps[0].name] && <span>{laneSubtitles[lane.steps[0].name]}</span>}
            {lane.steps.length > 0 && <span>{lane.steps.filter(s => s.status === 'COMPLETED').length}/{lane.steps.length} done</span>}</div>
          {lane.steps.length ? <div className="graph-row">{lane.steps.map((step, i) => <Fragment key={step.name}>
            {i > 0 && <GraphArrow done={lane.steps[i - 1].status === 'COMPLETED'}/>}
            <button type="button" title={stepDescriptions[step.name]} className={`ci-step ${toneOf(step.status)}`} onClick={() => onOpen(step.name)}>
              <StepStatusIcon status={step.status}/><span className="ci-step-title">{stepLabel(step.name)}</span>
              <small>{step.attempts.length > 1 ? `Attempt ${step.attempts.length} · ` : ''}{stepDuration(step) || statusLabel(step.status)}</small>
            </button>
          </Fragment>)}</div> : <p className="muted">Not configured on the server (PROCESSING_ENABLED is false when this run was created).</p>}
        </div>
      </div>; })}
  </section>)}</div>;
}

/** Arrow between two steps; green once the step before it completed. */
function GraphArrow({ done }: { done: boolean }) {
  return <svg className={`graph-arrow ${done ? 'done' : ''}`} viewBox="0 0 38 18" aria-hidden="true"><path d="M2 9H28" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"/><path d="M25 3.5L35 9L25 14.5Z" fill="currentColor"/></svg>;
}

/** One step in a fixed frame: header, counters, then the log or the attempts. */
function StepView({ run, step, index, total, onMove }: { run: PipelineRun; step: PipelineStep; index: number; total: number; onMove: (offset: number) => void }) {
  const [tab, setTab] = useState<'log' | 'attempts'>('log');
  const last = step.attempts.at(-1), counts = last?.counts ?? last?.progress;
  const stage = run.stages.find(s => s.steps.some(candidate => candidate.name === step.name))?.name;
  return <section className="step-view" aria-label={stepLabel(step.name)}>
    <header className="step-view-head">
      <span className="step-view-icon">{stepIcons[step.name] ?? null}</span>
      <div className="step-view-title">
        <h2>{stepLabel(step.name)} <Badge value={step.status === 'PENDING' ? 'NOT_STARTED' : step.status}>{step.status === 'PENDING' ? 'Pending' : undefined}</Badge></h2>
        <p>{stepDescriptions[step.name]}</p>
        <dl className="step-facts">
          {stage && <div><dt>Stage</dt><dd>{stageNames[stage]}</dd></div>}
          <div><dt>Step</dt><dd>{index + 1} / {total}</dd></div>
          <div><dt>Duration</dt><dd>{stepDuration(step) || '—'}</dd></div>
          <div><dt>Attempts</dt><dd>{step.attempts.length}</dd></div>
        </dl>
      </div>
      <div className="step-view-move">
        <Button variant="secondary" disabled={index === 0} onClick={() => onMove(-1)} title="Previous step (←)"><ChevronLeft size={15}/>Previous</Button>
        <Button variant="secondary" disabled={index === total - 1} onClick={() => onMove(1)} title="Next step (→)">Next<ChevronRight size={15}/></Button>
      </div>
    </header>
    <div className="step-counters" aria-label="Counters">
      {counts ? Object.entries(counts).map(([key, value]) => <span key={key} className="step-counter"><strong>{number(value)}</strong>{counterName(key)}</span>)
        : <span className="muted">{last ? 'Counters appear when the step reports progress.' : 'Not started: the step runs after the previous step completes and the run is not paused.'}</span>}
      {last?.progress && !last.counts && <span className="muted">Live progress</span>}
    </div>
    <div className="step-tabs" role="tablist">
      <button type="button" role="tab" aria-selected={tab === 'log'} className={tab === 'log' ? 'selected' : ''} onClick={() => setTab('log')}>Log</button>
      <button type="button" role="tab" aria-selected={tab === 'attempts'} className={tab === 'attempts' ? 'selected' : ''} onClick={() => setTab('attempts')}>Attempts<span className="step-tab-count">{step.attempts.length}</span></button>
    </div>
    {tab === 'log' ? <StepLog run={run} step={step}/> : <div className="step-attempts">
      {step.attempts.length ? <div className="table-wrap"><table><thead><tr><th>Attempt</th><th>Status</th><th>Started</th><th>Duration</th><th>Error</th></tr></thead><tbody>
        {step.attempts.map(a => <tr key={a.job_id}><td>#{a.number}<small><code>{a.job_id.slice(-8)}</code></small></td><td><Badge value={a.status}/></td><td className="nowrap">{date(a.started_at)}</td><td>{elapsed(a.started_at, a.finished_at)}</td><td>{a.error ? <><strong>{a.error.code}</strong><small>{a.error.message}</small></> : 'None'}</td></tr>)}
      </tbody></table></div> : <Empty title="Not dispatched yet" description="The step starts after the previous step completes and the run is not paused."/>}
      {(run.status === 'FAILED' || run.status === 'UNKNOWN') && <p className="muted text-sm">Retry adds a new attempt to the step that did not complete.</p>}
    </div>}
  </section>;
}

/** Log lines of one step across its attempts, followed while the step can still write. */
function StepLog({ run, step }: { run: PipelineRun; step: PipelineStep }) {
  const { mode } = usePreferences();
  const active = isActiveRun(run.status) && (step.status === 'RUNNING' || step.status === 'CANCEL_REQUESTED');
  const log = useRunLog((after, limit, signal) => runLogsApi(mode).pipeline(run.id, { after, limit, step: step.name }, signal), active, `${mode}:${run.id}:${step.name}`, run.id);
  return <LogViewer {...log} active={active} fileName={`${run.id}-${step.name.toLowerCase()}`}
    groupOf={step.attempts.length > 1 ? line => ({ key: String(line.attempt ?? 1), title: `Attempt ${line.attempt ?? 1}` }) : undefined}
    emptyText={step.status === 'PENDING' ? 'Not started yet.' : undefined}/>;
}

/** Every line of the run, one collapsible group per step and attempt. */
function FullRunLog({ run }: { run: PipelineRun }) {
  const { mode } = usePreferences();
  const active = isActiveRun(run.status);
  const log = useRunLog((after, limit, signal) => runLogsApi(mode).pipeline(run.id, { after, limit }, signal), active, `${mode}:${run.id}:all`, run.id);
  return <section className="step-view" aria-label="Full run log">
    <header className="step-view-head"><span className="step-view-icon"><ScrollText size={16}/></span>
      <div className="step-view-title"><h2>Full run log</h2><p>Every step in order; select a step header to collapse it.</p></div></header>
    <LogViewer {...log} active={active} fileName={run.id}
      groupOf={line => line.step ? { key: `${line.step}#${line.attempt ?? 1}`, title: `${stepLabel(line.step)}${line.attempt && line.attempt > 1 ? ` · attempt ${line.attempt}` : ''}` } : null}/>
  </section>;
}

const actionLabels: Record<PipelineAction, string> = { pause: 'Pause after this step', resume: 'Resume', cancel: 'Cancel run', retry: 'Retry failed step' };

/** Pause, resume, cancel and retry with the run's control revision (compare-and-set). */
function Controls({ run }: { run: PipelineRun }) {
  const { mode } = usePreferences(), client = useQueryClient(), [confirmCancel, setConfirmCancel] = useState(false);
  const mutation = useMutation({
    mutationFn: (action: PipelineAction) => pipelineApi(mode).control(run.id, action, run.control_revision),
    onSuccess: saved => { client.setQueryData(['pipeline', mode, 'run', run.id], saved); setConfirmCancel(false); },
    onSettled: () => { void client.invalidateQueries({ queryKey: ['pipeline', mode] }); },
  });
  const status = run.status;
  const actions: PipelineAction[] = [];
  if (status === 'RUNNING' || status === 'QUEUED') actions.push('pause');
  if (status === 'PAUSED') actions.push('resume');
  if (status === 'FAILED' || status === 'UNKNOWN') actions.push('retry');
  const canCancel = isActiveRun(status) && status !== 'CANCEL_REQUESTED';
  if (!actions.length && !canCancel && !status.endsWith('_REQUESTED')) return null;
  const icons = { pause: <Pause size={15}/>, resume: <Play size={15}/>, retry: <RotateCcw size={15}/>, cancel: <Square size={15}/> };
  const hint = status === 'PAUSED' ? 'Paused between steps. The sealed input is kept; resume continues with the next step.'
    : status.endsWith('_REQUESTED') ? 'The request is pending. A running step finishes (or stops, for cancel) before the change takes effect.'
      : status === 'UNKNOWN' ? 'The worker could not confirm the last job (for example after a restart). Retrying is safe: every step is idempotent.'
        : status === 'FAILED' ? 'Retry adds a new attempt to the step that did not complete; finished steps are kept.'
          : 'Pause stops between steps; cancel stops the running step.';
  return <section className="run-controls" aria-label="Run controls">
    <p>{hint}</p>
    <div className="run-controls-actions">
      {actions.map(action => <Button key={action} variant={action === 'pause' ? 'secondary' : 'primary'} disabled={mutation.isPending} onClick={() => mutation.mutate(action)}>{icons[action]}{actionLabels[action]}</Button>)}
      {canCancel && <Button variant="danger" disabled={mutation.isPending} onClick={() => setConfirmCancel(true)}>{icons.cancel}{actionLabels.cancel}</Button>}
    </div>
    {mutation.error ? <div className="run-controls-error"><ErrorBox error={mutation.error}/></div> : null}
    <Modal open={confirmCancel} onOpenChange={value => { if (!mutation.isPending) setConfirmCancel(value); }} title="Cancel this run?" description="The running step is stopped and no further step starts. Data already written stays consistent. A cancelled run cannot be resumed or retried.">
      <ErrorBox error={mutation.error}/>
      <div className="form-actions"><Button variant="secondary" disabled={mutation.isPending} onClick={() => setConfirmCancel(false)}>Keep running</Button><Button variant="danger" busy={mutation.isPending} onClick={() => mutation.mutate('cancel')}>Confirm cancellation</Button></div>
    </Modal>
  </section>;
}
