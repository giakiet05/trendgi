import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router';
import { v7 as uuid } from 'uuid';
import { ArrowRight, Boxes, CalendarClock, Database, FileText, Pause, Play, RefreshCw, RotateCcw, Square } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { RecordRow } from '../../components/records';
import { Badge, BackLink, Button, CheckField, Empty, ErrorBox, Field, Modal, Notice, PageHeading, Pagination, Panel, QueryState, SourceBadge, Time } from '../../components/ui';
import { palette } from '../../components/charts';
import { kindIcons, stepIcons } from './icons';
import { OffsetResetPanel } from './offset-reset';
import { overrideValues, RunOverrides } from './config';
import { configApi } from '../../data/config-api';
import { pipelineApi } from '../../data/pipeline-api';
import { runLogsApi } from '../../data/run-logs-api';
import { RunLogPanel, useRunLog } from '../runs/run-log';
import { runSteps } from '../../data/demo-pipeline';
import { isActiveRun, pipelineKindNames, sourceNames, sources, type KafkaBacklog, type PipelineAction, type PipelineKind, type PipelineRun, type PipelineStep, type PipelineStepName, type Source } from '../../data/contracts';
import { date, elapsed, number, pageNumber } from '../../lib/format';
import { useFilters, useVisible } from '../../lib/hooks';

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
const POLL_MS = 2000;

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
  const { mode } = usePreferences(), filters = useFilters(), visible = useVisible(), api = pipelineApi(mode);
  const options = { 'filter[kind]': filters.params.get('kind') || undefined, 'filter[status]': filters.params.get('status') || undefined, 'page[number]': pageNumber(filters.params.get('page')), 'page[size]': 10 };
  const summary = useQuery({ queryKey: ['pipeline', mode, 'summary'], queryFn: ({ signal }) => api.summary(signal), refetchInterval: query => visible && query.state.data?.active_run ? POLL_MS : false });
  const runs = useQuery({ queryKey: ['pipeline', mode, 'runs', options], queryFn: ({ signal }) => api.runs(options, signal), refetchInterval: query => visible && query.state.data?.items.some(run => isActiveRun(run.status)) ? POLL_MS : false });
  const data = summary.data, latest = data?.documents.at(-1), active = data?.active_run;
  return <>
    <PageHeading title="Processing runs" description="Each step is one Processor job; runs can be paused between steps, cancelled or retried."
      action={<StartActions disabled={Boolean(active)}/>}/>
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
        <div className="table-wrap"><table><thead><tr><th>Run</th><th>Status</th><th>Steps</th><th>Output</th><th>Duration</th><th>Requested</th></tr></thead><tbody>
          {runs.data.items.map(run => { const steps = runSteps(run); return <RecordRow key={run.id} to={`/admin/processing/runs/${run.id}`}>
            <td><div className="run-kind"><span className="kind-icon small">{kindIcons[run.kind]}</span><div><Link className="record-title" to={`/admin/processing/runs/${run.id}`}>{runLabel(run)}</Link><small>{run.preprocessing_version ? `Preprocessing ${run.preprocessing_version}` : 'Version pending'}{typeof run.parameters?.topic_namespace === 'string' && <> · <span className="dev-tag">backtest {run.parameters.topic_namespace}</span></>}</small></div></div></td>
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
  const { id = '' } = useParams(), { mode } = usePreferences(), visible = useVisible();
  const query = useQuery({ queryKey: ['pipeline', mode, 'run', id], queryFn: ({ signal }) => pipelineApi(mode).run(id, signal), refetchInterval: q => visible && isActiveRun(q.state.data?.status) ? POLL_MS : false });
  const run = query.data;
  return <>
    <BackLink to="/admin/processing">Processing runs</BackLink>
    <PageHeading title={run ? runLabel(run) : 'Pipeline run'} description={run ? `Requested ${date(run.requested_at)}${run.preprocessing_version ? ` · preprocessing ${run.preprocessing_version}` : ''}${run.sealed?.evaluated_at ? ` · evaluated at ${date(run.sealed.evaluated_at)}` : ''}` : 'Loading run details.'} action={<Button variant="secondary" onClick={() => { void query.refetch(); }}><RefreshCw size={15}/>Refresh</Button>}/>
    <QueryState query={query}>{run && <RunView run={run}/>}</QueryState>
  </>;
}

/** Render the loaded run. */
function RunView({ run }: { run: PipelineRun }) {
  const steps = runSteps(run);
  const [selected, setSelected] = useState<PipelineStepName | null>(null);
  // Default focus: the step that is running, failed or next to run; the last step once everything completed.
  const focus = steps.find(step => step.name === (selected ?? steps.find(s => s.status !== 'COMPLETED')?.name ?? steps.at(-1)?.name));
  return <>
    <Controls run={run}/>
    {run.error && <Notice>{run.error.code}: {run.error.message}</Notice>}
    {(stepCounts(run, 'SEAL_INPUT')?.expired_records ?? 0) > 0 && <Notice>{number(stepCounts(run, 'SEAL_INPUT')!.expired_records)} events had already left Kafka retention when this run sealed its input; they were skipped and cannot be recovered.</Notice>}
    <Panel title="Steps" description={run.status === 'PAUSE_REQUESTED' ? 'Pausing: the running step finishes first, then no new step starts.' : 'Select a step to see its counters and attempts.'}>
      <div className="ci-pipeline">{run.stages.map(stage => <section key={stage.name} className={`ci-stage ${stage.steps.length ? '' : 'empty'}`} aria-label={stageNames[stage.name]}>
        <h3>{stageNames[stage.name]}</h3>
        {stage.steps.length ? <ol className="ci-steps">{stage.steps.map(step => { const last = step.attempts.at(-1); return <li key={step.name}>
          <button type="button" title={stepDescriptions[step.name]} className={`ci-step ${step.status.toLowerCase()} ${focus?.name === step.name ? 'selected' : ''}`} aria-pressed={focus?.name === step.name} onClick={() => setSelected(step.name)}>
            <span className="ci-step-title"><span className="step-icon">{stepIcons[step.name] ?? null}</span>{stepLabel(step.name)}</span>
            <Badge value={step.status === 'PENDING' ? 'NOT_STARTED' : step.status}>{step.status === 'PENDING' ? 'Pending' : undefined}</Badge>
            <small>{last ? `${last.number > 1 ? `Attempt ${last.number} · ` : ''}${elapsed(last.started_at, last.finished_at)}` : 'Not started'}</small>
          </button>
        </li>; })}</ol> : <p className="muted">Not configured on the server (PROCESSING_ENABLED is false when this run was created).</p>}
      </section>)}</div>
    </Panel>
    {focus && <StepDetail run={run} step={focus}/>}
    {focus && <StepLog run={run} step={focus}/>}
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

/** Attempts and counters of one step. */
function StepDetail({ run, step }: { run: PipelineRun; step: PipelineStep }) {
  const last = step.attempts.at(-1), counts = last?.counts ?? last?.progress;
  return <div className="two-col">
    <Panel title={`${stepLabel(step.name)} · counters`} description={last?.counts ? 'From the latest attempt.' : last?.progress ? 'Live progress of the running attempt.' : 'Counters appear when the step reports them.'}>
      {counts ? <div className="counter-grid">{Object.entries(counts).map(([key, value]) => <div key={key}><strong>{number(value)}</strong><span>{counterName(key)}</span></div>)}</div> : <Empty title="No counters yet" description="Counters appear once the step reports progress or completes."/>}
    </Panel>
    <Panel title={`${stepLabel(step.name)} · attempts`} description={run.status === 'FAILED' || run.status === 'UNKNOWN' ? 'Retry adds a new attempt to the step that did not complete.' : 'Every attempt is kept.'}>
      {step.attempts.length ? <div className="table-wrap"><table><thead><tr><th>Attempt</th><th>Status</th><th>Started</th><th>Duration</th><th>Error</th></tr></thead><tbody>
        {step.attempts.map(a => <tr key={a.job_id}><td>#{a.number}<small><code>{a.job_id.slice(-8)}</code></small></td><td><Badge value={a.status}/></td><td className="nowrap">{date(a.started_at)}</td><td>{elapsed(a.started_at, a.finished_at)}</td><td>{a.error ? <><strong>{a.error.code}</strong><small>{a.error.message}</small></> : 'None'}</td></tr>)}
      </tbody></table></div> : <Empty title="Not dispatched yet" description="The step starts after the previous step completes and the run is not paused."/>}
    </Panel>
  </div>;
}

/** Log lines of one step across its attempts, followed while the step can still write. */
function StepLog({ run, step }: { run: PipelineRun; step: PipelineStep }) {
  const { mode } = usePreferences();
  const active = isActiveRun(run.status) && (step.status === 'RUNNING' || step.status === 'CANCEL_REQUESTED');
  const log = useRunLog((after, limit, signal) => runLogsApi(mode).pipeline(run.id, { after, limit, step: step.name }, signal), active, `${mode}:${run.id}:${step.name}`);
  return <RunLogPanel title={`${stepLabel(step.name)} · log`} {...log} active={active} showScope={step.attempts.length > 1}/>;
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
  return <Panel title="Run controls">
    {status === 'PAUSED' && <Notice>Paused between steps. The sealed input is kept; resume continues with the next step.</Notice>}
    {status.endsWith('_REQUESTED') && <Notice>The request is pending. A running step finishes (or stops, for cancel) before the change takes effect.</Notice>}
    {status === 'UNKNOWN' && <Notice>The worker could not confirm the last job (for example after a restart). Retrying is safe: every step is idempotent.</Notice>}
    <div className="form-actions">
      {actions.map(action => <Button key={action} variant={action === 'pause' ? 'secondary' : 'primary'} disabled={mutation.isPending} onClick={() => mutation.mutate(action)}>{icons[action]}{actionLabels[action]}</Button>)}
      {canCancel && <Button variant="danger" disabled={mutation.isPending} onClick={() => setConfirmCancel(true)}>{icons.cancel}{actionLabels.cancel}</Button>}
    </div>
    <ErrorBox error={mutation.error}/>
    <Modal open={confirmCancel} onOpenChange={value => { if (!mutation.isPending) setConfirmCancel(value); }} title="Cancel this run?" description="The running step is stopped and no further step starts. Data already written stays consistent. A cancelled run cannot be resumed or retried.">
      <ErrorBox error={mutation.error}/>
      <div className="form-actions"><Button variant="secondary" disabled={mutation.isPending} onClick={() => setConfirmCancel(false)}>Keep running</Button><Button variant="danger" busy={mutation.isPending} onClick={() => mutation.mutate('cancel')}>Confirm cancellation</Button></div>
    </Modal>
  </Panel>;
}
