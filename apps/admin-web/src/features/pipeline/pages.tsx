import { matchingParts } from './matching-parts';
import { Fragment, useEffect, useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import { v7 as uuid } from 'uuid';
import { ArrowRight, CalendarClock, Check, ChevronLeft, ChevronRight, Database, FileText, House, Minus, Pause, Pin, PinOff, Play, RefreshCw, RotateCcw, ScrollText, Square, X } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { RecordRow } from '../../components/records';
import { Badge, BackLink, Button, CheckField, Empty, ErrorBox, Facts, Field, Modal, Notice, PageHeading, Pagination, Panel, QueryState, SourceBadge, Time } from '../../components/ui';
import { kindIcons, stepIcons } from './icons';
import { backlogSummary } from './kafka';
import { configGroups, overrideValues, RunOverrides } from './config';
import { IngestScheduleCard } from './schedule';
import { configApi } from '../../data/config-api';
import { pipelineApi } from '../../data/pipeline-api';
import { runLogsApi } from '../../data/run-logs-api';
import { LogViewer, useRunLog } from '../runs/run-log';
import { devToolsApi } from '../../data/devtools-api';
import { useDevMode } from '../../data/system-api';
import { fallbackPollInterval, useLiveState, useNow } from '../../data/live-events';
import { runSteps } from '../../data/demo-pipeline';
import { isActiveRun, pipelineKindNames, sourceNames, sources, type ConfigValue, type PipelineAction, type PipelineKind, type PipelineRun, type PipelineStep, type PipelineStepName, type Source, type StepStatus, type AnalyticsReset } from '../../data/contracts';
import { date, elapsed, number, pageNumber, workedTime } from '../../lib/format';
import { ClusterMapPanel } from './ClusterMapPanel';
import { RunReportPanel } from './report';
import { useT } from '../../lib/i18n';
import { useFilters } from '../../lib/hooks';

export const stepNames: Record<PipelineStepName, string> = { SEAL_INPUT: 'Seal input', STORE_OBSERVATIONS: 'Store observations', EXTRACT_OCR: 'Read text in images', BUILD_DOCUMENTS: 'Build documents',
  SELECT_DOCUMENTS: 'Select documents', EMBED_DOCUMENTS: 'Embed documents', FILTER_OFF_QUERY: 'Filter off-query posts', CLUSTER_DOCUMENTS: 'Cluster documents',
  MATCH_TOPICS: 'Match topics', REVIEW_TOPICS: 'Review topics', ANALYZE_TOPICS: 'Analyze topics', DETECT_TRENDS: 'Detect trends', UPDATE_TRENDS: 'Update trends', EVALUATE_TRENDS: 'Evaluate trends (retired)', ANALYZE_TRENDS: 'Analyze trends (retired)', DISCOVER_TOPICS: 'Discover topics (retired)' };
const stepDescriptions: Record<PipelineStepName, string> = {
  SEAL_INPUT: 'Freeze Kafka offsets or the reprocess window, the evaluation time T and when each source was last crawled',
  STORE_OBSERVATIONS: 'Validate raw events, store observations and items',
  EXTRACT_OCR: 'OCR archived images (Modal GPU) that have no cached result; skipped while OCR is off',
  BUILD_DOCUMENTS: 'Clean and compose analysis text; empty, very short and bot posts are left out',
  SELECT_DOCUMENTS: 'Freeze the documents of the analysis window',
  EMBED_DOCUMENTS: 'Encode selected documents and search queries that have no vector yet',
  FILTER_OFF_QUERY: 'Drop keyword-search posts far from their query',
  CLUSTER_DOCUMENTS: 'Subtract the mean vector, reduce with UMAP and group with HDBSCAN',
  MATCH_TOPICS: 'Drop foreign, advertising and mixed clusters; join the others to a known topic or start a new one',
  REVIEW_TOPICS: 'Take down topics whose posts are no longer about their story and merge topics that tell the same story',
  ANALYZE_TOPICS: 'LLM names a confirmed topic once, then keeps its summary, developments, sentiment and risk up to date',
  DETECT_TRENDS: 'Count the last 24 hours of every topic and open a trend where it is hot enough',
  UPDATE_TRENDS: 'Move open trends up or down and end those that cooled down',
  EVALUATE_TRENDS: 'Former trend step, split into detect and update',
  ANALYZE_TRENDS: 'Former trend analysis; the topic now holds all text',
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
  documents_unchanged: 'Documents unchanged', documents_skipped: 'Junk posts left out', documents_deleted: 'Documents removed', bot_author: 'Bot authors', hashtags_removed: 'Hashtags removed', ocr_lines_removed: 'Image text lines removed',
  documents_selected: 'Documents selected', documents_missing_parts: 'Documents without parts (need a reprocess)', composed_texts_written: 'Composed texts stored',
  gate_checked_transcript: 'Transcripts checked by the gate', gate_dropped_transcript: 'Transcripts left out by the gate', gate_checked_ocr: 'Image texts checked by the gate', gate_dropped_ocr: 'Image texts left out by the gate',
  documents_eligible: 'Documents to embed', embeddings_reused: 'Vectors reused', embeddings_created: 'Vectors created', queries: 'Search queries', query_embeddings_created: 'Query vectors created',
  documents_scored: 'Posts scored against their query', documents_off_query: 'Off-query posts excluded', documents_kept: 'Documents kept',
  documents_clustered: 'Documents clustered', clusters: 'Clusters', outliers: 'Outliers', validity_points: 'Points scored for validity', silhouette_milli: 'Silhouette (cosine, embeddings)', silhouette_reduced_milli: 'Silhouette (reduced space)', dbcv_milli: 'DBCV (reduced space)',
  candidate_topics: 'Known topics compared', clusters_joined: 'Clusters joined to a topic', clusters_dropped: 'Clusters dropped', clusters_skipped: 'Clusters skipped (LLM failed)', clusters_not_vietnamese: 'Dropped: not Vietnamese',
  clusters_advertising: 'Dropped: advertising', clusters_not_one_story: 'Dropped: not one story', clusters_two_stories: 'Clusters holding two known topics', clusters_judge_failed: 'Clusters the LLM could not judge', clusters_sticky: 'Clusters kept with the topic of their posts',
  topics_created: 'New topics', topics_matched: 'Matched topics', topics_returned: 'Topics restored', regroup_documents: 'Leftover posts clustered again', regroup_joined: 'Leftover clusters joined to a topic', regroup_created: 'New topics from leftovers', regroup_dropped: 'Leftover clusters dropped', regroup_skipped: 'Leftover clusters skipped', regroup_clusters: 'Leftover clusters found', regroup_asked: 'Leftover clusters judged', loose_posts: 'Loose posts', loose_posts_assigned: 'Loose posts placed in a topic',
  topics_checked: 'Topics checked', topics_kept: 'Topics kept', topics_removed: 'Topics taken down', topics_watch: 'Topics to check again next run', topics_check_failed: 'Topic checks the LLM failed on',
  pairs_compared: 'Topic pairs compared', pairs_merged: 'Topics merged', pairs_different: 'Pairs that are different stories', pairs_unsure: 'Pairs left undecided', pairs_failed: 'Pairs the LLM failed on',
  topics_analyzed: 'Topics analyzed', topics_reused: 'Analyses reused', topics_reviewed: 'Topics graded', topics_created_identity: 'Topics named', topics_unconfirmed: 'New topics not written yet', topics_failed: 'Topics the LLM failed on',
  topics_refused: 'Topics the LLM refused', topics_incomplete: 'Incomplete LLM answers', topics_skipped_manual: 'Hidden topics skipped', reviews_failed: 'Grades that failed', events_dropped: 'Developments dropped: repeated or only opinion', event_checks_failed: 'Development checks that failed', post_picks_failed: 'Picks of representative posts that failed', topics_rewritten: 'Topics written again: incomplete', topics_still_flawed: 'Topics still incomplete after rewriting',
  names_searched: 'Topic names compared', name_searches_failed: 'Name searches that failed', name_pairs_compared: 'Pairs with one name checked', name_pairs_merged: 'Topics merged by name', name_pairs_held: 'Same name, edited by an admin', name_pairs_failed: 'Name pairs the LLM failed on',
  matters_widened: 'Descriptions widened to fit the name', matters_still_narrow: 'Descriptions still narrower than the name', matter_fits_failed: 'Description checks that failed',
  facet_topics: 'Topics large enough to divide', facet_topics_divided: 'Topics with parts', facets_created: 'New parts', facet_posts_sorted: 'Posts sorted into parts', facet_summaries_written: 'Part summaries written', facet_calls_failed: 'LLM calls about parts that failed', facets_failed: 'Parts not updated: error',
  keyword_proposals_created: 'Keyword proposals created', keyword_proposals_reviewed: 'Keyword proposals scored by the LLM', llm_input_tokens: 'LLM input tokens', llm_output_tokens: 'LLM output tokens', llm_cache_hits: 'LLM answers from cache',
  topics_observed: 'Topics counted', topics_with_open_trend: 'Topics already trending', topics_few_posts: 'Not opened: too few posts', topics_few_channels: 'Not opened: too few channels', topics_few_sources: 'Not opened: too few sources',
  topics_not_growing: 'Not opened: not growing', topics_not_passed: 'Not opened: did not pass its check', topics_not_compared: 'Not opened: waiting to be compared', topics_blocked: 'Not opened: dismissed by a user', sources_down: 'Sources down', trends_opened: 'Trends opened',
  trends_updated: 'Trends updated', trends_emerging: 'Trends emerging', trends_rising: 'Trends rising', trends_falling: 'Trends falling', trends_ended: 'Trends ended', trends_ended_cooled_down: 'Ended: cooled down', trends_ended_topic_hidden: 'Ended: topic hidden', trends_ended_topic_removed: 'Ended: topic taken down',
};
/** Display a counter; `*_milli` counters are scores sent as integers times 1000. */
function counterValue(key: string, value: number): string {
  return key.endsWith('_milli') ? (value / 1000).toFixed(3) : number(value);
}

/** Human label for a counter, including per-reason rejection counters. */
function counterName(key: string): string {
  if (counterNames[key]) return counterNames[key];
  for (const [prefix, label] of [['rejected_', 'Rejected'], ['documents_excluded_', 'Excluded'], ['topics_', 'Topics'], ['trends_', 'Trends']] as const) {
    if (key.startsWith(prefix)) return `${label}: ${key.slice(prefix.length).replaceAll('_', ' ').toLowerCase()}`;
  }
  return key;
}

/** What a run produced, as short facts for the run table. */
function runOutput(run: PipelineRun): ReactNode {
  if (run.kind === 'EVALUATE') return `T = ${date(run.sealed?.evaluated_at ?? run.evaluated_at)}`;
  const documents = stepCounts(run, 'BUILD_DOCUMENTS')?.documents_written;
  const accepted = run.kind === 'INGEST' ? stepCounts(run, 'STORE_OBSERVATIONS')?.accepted : undefined;
  const parts = [accepted != null ? `${number(accepted)} events` : null, documents != null ? `${number(documents)} documents` : null].filter(Boolean);
  return parts.length ? <Facts items={parts}/> : '—';
}

/** Short, stable label for a run in tables and headings. */
export function runLabel(run: Pick<PipelineRun, 'kind' | 'id'>): string { return `${pipelineKindNames[run.kind]} #${run.id.slice(-8)}`; }

/** Counters of the latest completed attempt of a step. */
function stepCounts(run: PipelineRun, name: PipelineStepName): Record<string, number> | null {
  return runSteps(run).find(step => step.name === name)?.attempts.filter(a => a.status === 'COMPLETED').at(-1)?.counts ?? null;
}

/** Run list with start actions; runs are created and controlled through the Backend. */
export function PipelinePage() {
  const t = useT(), { mode } = usePreferences(), filters = useFilters(), api = pipelineApi(mode);
  const options = { 'filter[kind]': filters.params.get('kind') || undefined, 'filter[status]': filters.params.get('status') || undefined, 'page[number]': pageNumber(filters.params.get('page')), 'page[size]': 10 };
  const summary = useQuery({ queryKey: ['pipeline', mode, 'summary'], queryFn: ({ signal }) => api.summary(signal) });
  const runs = useQuery({ queryKey: ['pipeline', mode, 'runs', options], queryFn: ({ signal }) => api.runs(options, signal) });
  const dev = useDevMode();
  const resets = useQuery({ queryKey: ['pipeline', mode, 'resets'], queryFn: ({ signal }) => devToolsApi(mode).resets(signal), enabled: dev });
  const data = summary.data, active = data?.active_run;
  useNow(Boolean(active) || Boolean(runs.data?.items.some(run => isActiveRun(run.status))));
  return <>
    <PageHeading title="Processing runs" description="Each step is one Processor job; runs can be paused between steps, cancelled or retried."
      action={<StartActions disabled={Boolean(active)}/>}/>
    <IngestScheduleCard/>
    <QueryState query={summary}>{data && <>
      {active && <Notice>{t('Run')} <Link className="text-link" to={`/admin/processing/runs/${active.id}`}>{runLabel(active)}</Link> {t('is')} {t(active.status.toLowerCase().replaceAll('_', ' '))}. {t('Only one pipeline runs at a time.')}</Notice>}
      <p className="backlog-line muted"><Database size={15}/><Facts items={[backlogSummary(data.backlog), <Link className="text-link" to="/admin/processing/kafka">{t('Kafka input')} <ArrowRight size={13}/></Link>]}/></p>
    </>}</QueryState>
    <Panel title="Run history" action={<Link className="button secondary" to="/admin/processing/documents"><FileText size={15}/>{t('Browse documents')}</Link>}>
      <div className="filters">
        <Field label="Kind"><select value={filters.params.get('kind') || ''} onChange={e => filters.set('kind', e.target.value)}><option value="">{t('All kinds')}</option><option value="INGEST">{t('Ingest')}</option><option value="REPROCESS">{t('Reprocess')}</option><option value="EVALUATE">{t('Evaluate')}</option></select></Field>
        <Field label="Status"><select value={filters.params.get('status') || ''} onChange={e => filters.set('status', e.target.value)}><option value="">{t('All statuses')}</option>{['RUNNING', 'PAUSED', 'COMPLETED', 'FAILED', 'CANCELLED', 'UNKNOWN'].map(s => <option key={s} value={s}>{t(s)}</option>)}</select></Field>
      </div>
      <QueryState query={runs}>{runs.data && (runs.data.items.length ? <>
        <div className="table-wrap"><table><thead><tr><th>{t('Kind')}</th><th>{t('Run')}</th><th>{t('Status')}</th><th>{t('Steps')}</th><th>{t('Output')}</th><th>{t('Duration')}</th><th>{t('Requested')}</th></tr></thead><tbody>
          {withResets(runs.data.items, resets.data ?? [], runs.data.page.number === 1).map(row => { if ('reset' in row) return <tr key={`reset-${row.reset.id}`} className="reset-row">
            <td colSpan={7}><RotateCcw size={14}/><Facts items={[<><strong>{t('Analytics reset')}</strong> <Time value={row.reset.at}/></>, t(row.reset.include_backtests ? 'live data and every backtest series' : 'live data'), t('earlier evaluations no longer bound the evaluation time')]}/></td>
          </tr>; const run = row.run; const steps = runSteps(run); return <RecordRow key={run.id} to={`/admin/processing/runs/${run.id}`}>
            <td><div className="run-kind"><span className="kind-icon small">{kindIcons[run.kind]}</span><div><strong>{t(pipelineKindNames[run.kind])}</strong><small><Facts items={[t(run.trigger === 'SCHEDULED' ? 'Scheduled' : run.trigger === 'BACKTEST' ? 'Backtest' : 'Manual'), typeof run.parameters?.topic_namespace === 'string' && <span className="dev-tag">{run.parameters.topic_namespace}</span>, run.overrides?.length && <span className="override-tag" title={run.overrides.map(change => change.key).join(', ')}>{t(run.overrides.length > 1 ? '{count} overrides' : '{count} override', { count: run.overrides.length })}</span>]}/></small></div></div></td>
            <td><Link className="record-title mono" to={`/admin/processing/runs/${run.id}`}>{run.id.slice(-8)}</Link>{run.pinned && <Pin size={12} aria-label={t('Pinned')}/>}<small>{run.preprocessing_version ? `${t('Preprocessing')} ${run.preprocessing_version}` : t('Version pending')}</small></td>
            <td><Badge value={run.status}/></td>
            <td><StepDots steps={steps}/></td>
            <td className="muted">{runOutput(run)}</td>
            <td className="muted nowrap">{workedTime(run)}</td>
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

/** Compact per-step status markers for tables. */
function StepDots({ steps }: { steps: PipelineStep[] }) {
  return <span className="step-dots" aria-label={steps.map(s => `${stepLabel(s.name)}: ${s.status}`).join(', ')}>{steps.map(step => <span key={step.name} className={`step-dot ${step.status.toLowerCase()}`} title={`${stepLabel(step.name)}: ${step.status}`}/>)}</span>;
}

/** Start buttons: ingest directly, reprocess through a window form. */
function StartActions({ disabled }: { disabled: boolean }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient(), navigate = useNavigate();
  const [open, setOpen] = useState(false), [evaluateOpen, setEvaluateOpen] = useState(false), [at, setAt] = useState('');
  const [from, setFrom] = useState(''), [until, setUntil] = useState(''), [selected, setSelected] = useState<Source[]>([]);
  const [formError, setFormError] = useState<string | null>(null), [overrides, setOverrides] = useState<{ key: string; value: string }[]>([]);
  const config = useQuery({ queryKey: ['pipeline', mode, 'config'], queryFn: ({ signal }) => configApi(mode).get(signal), enabled: mode !== 'demo' && (open || evaluateOpen) });
  const create = useMutation({
    mutationFn: ({ kind, criteria, evaluatedAt = null, parameters }: { kind: PipelineKind; criteria: Parameters<ReturnType<typeof pipelineApi>['create']>[1]; evaluatedAt?: string | null; parameters?: Record<string, ConfigValue> }) =>
      pipelineApi(mode).create(kind, criteria, uuid(), evaluatedAt, parameters),
    onSuccess: run => { setOpen(false); setEvaluateOpen(false); void client.invalidateQueries({ queryKey: ['pipeline', mode] }); navigate(`/admin/processing/runs/${run.id}`); },
  });
  /** Evaluate stored documents at a past time T; T must not be earlier than the last completed evaluation. */
  function evaluate() {
    if (!at || Date.parse(at) > Date.now()) { create.reset(); setFormError(t('Choose an evaluation time that is not in the future.')); return; }
    const { parameters, invalid } = overrideValues(overrides, config.data?.fields ?? []);
    if (invalid) { create.reset(); setFormError(t('{field} must be a number.', { field: invalid })); return; }
    setFormError(null);
    create.mutate({ kind: 'EVALUATE', criteria: null, evaluatedAt: new Date(at).toISOString(), parameters });
  }
  /** Validate the window locally before sending; the server validates again. */
  function reprocess() {
    if (!from || !until || Date.parse(from) >= Date.parse(until)) { create.reset(); setFormError(t('Choose a start earlier than the end.')); return; }
    const { parameters, invalid } = overrideValues(overrides, config.data?.fields ?? []);
    if (invalid) { create.reset(); setFormError(t('{field} must be a number.', { field: invalid })); return; }
    setFormError(null);
    create.mutate({ kind: 'REPROCESS', criteria: { sources: selected.length ? selected : null, last_seen_from: new Date(from).toISOString(), last_seen_until: new Date(until).toISOString() }, parameters });
  }
  return <div className="row-actions">
    <Button busy={create.isPending && !open} disabled={disabled || create.isPending} onClick={() => create.mutate({ kind: 'INGEST', criteria: null })}><Play size={15}/>{t('Run ingest')}</Button>
    <Button variant="secondary" disabled={disabled || create.isPending} onClick={() => { setOpen(true); create.reset(); }}><RotateCcw size={15}/>{t('Reprocess…')}</Button>
    <Button variant="secondary" disabled={disabled || create.isPending} onClick={() => { setEvaluateOpen(true); setFormError(null); create.reset(); }}><CalendarClock size={15}/>{t('Evaluate at…')}</Button>
    {!open && !evaluateOpen && <ErrorBox error={create.error}/>}
    <Modal open={evaluateOpen} onOpenChange={value => { if (!create.isPending) setEvaluateOpen(value); }} title="Evaluate trends at a time" description="Run only the Processing stage at time T on stored documents. Times must increase from one evaluation to the next.">
      <Field label="Evaluation time T"><input type="datetime-local" value={at} onChange={e => setAt(e.target.value)}/></Field>
      <RunOverrides rows={overrides} onChange={setOverrides}/>
      {formError && <Notice>{formError}</Notice>}
      <ErrorBox error={create.error}/>
      <div className="form-actions"><Button variant="secondary" disabled={create.isPending} onClick={() => setEvaluateOpen(false)}>{t('Close')}</Button><Button busy={create.isPending} onClick={evaluate}>{t('Start evaluation')}</Button></div>
    </Modal>
    <Modal open={open} onOpenChange={value => { if (!create.isPending) setOpen(value); }} title="Reprocess stored items" description="Rebuild analysis documents of items last seen in this window from MongoDB. Kafka is not read.">
      <div className="form-grid">
        <Field label="Last seen from"><input type="datetime-local" value={from} onChange={e => setFrom(e.target.value)}/></Field>
        <Field label="Last seen until"><input type="datetime-local" value={until} onChange={e => setUntil(e.target.value)}/></Field>
      </div>
      <fieldset className="check-group"><legend>{t('Sources (none selected = all)')}</legend>{sources.map(source => <CheckField key={source} label={sourceNames[source]} value={selected.includes(source)} onChange={value => setSelected(value ? [...selected, source] : selected.filter(s => s !== source))}/>)}</fieldset>
      <RunOverrides rows={overrides} onChange={setOverrides}/>
      {formError && <Notice>{formError}</Notice>}
      <ErrorBox error={create.error}/>
      <div className="form-actions"><Button variant="secondary" disabled={create.isPending} onClick={() => setOpen(false)}>{t('Close')}</Button><Button busy={create.isPending} onClick={reprocess}>{t('Start reprocess')}</Button></div>
    </Modal>
  </div>;
}

/** CI-style view of one run with controls and step details. */
export function PipelineRunPage() {
  const t = useT(), { id = '' } = useParams(), { mode } = usePreferences();
  const live = useLiveState();
  const query = useQuery({ queryKey: ['pipeline', mode, 'run', id], queryFn: ({ signal }) => pipelineApi(mode).run(id, signal),
    refetchInterval: current => fallbackPollInterval(isActiveRun(current.state.data?.status), live) });
  const run = query.data;
  return <>
    <BackLink to="/admin/processing">Processing runs</BackLink>
    <PageHeading title={run ? runLabel(run) : 'Pipeline run'} description={run ? <Facts items={[<>{t('Requested')} <strong>{date(run.requested_at)}</strong></>, run.sealed?.evaluated_at && <>{t('Evaluated at')} <strong>{date(run.sealed.evaluated_at)}</strong></>, run.preprocessing_version && <>{t('Preprocessing')} <strong>{run.preprocessing_version}</strong></>]}/> : 'Loading run details.'} action={<div className="row-actions">{run && <PinButton run={run}/>}<Button variant="secondary" onClick={() => { void query.refetch(); }}><RefreshCw size={15}/>{t('Refresh')}</Button></div>}/>
    {run?.details_expired_at && <Notice>{t('The documents, clusters and map of this run were removed on {time}: details are kept for seven days unless the run is pinned. Its counters, topics and trends stay.', { time: date(run.details_expired_at) })}</Notice>}
    {(run?.auto_retries ?? 0) > 0 && <Notice>{t('Automatically retried {count} time(s) after processor restart at step {step}.', { count: run?.auto_retries ?? 0, step: run?.auto_retried_step ?? '' })}</Notice>}
    <QueryState query={query}>{run && <RunView run={run}/>}</QueryState>
  </>;
}

/** Pin a run to keep its documents, clusters and map past seven days; backtest runs always keep them. */
function PinButton({ run }: { run: PipelineRun }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient();
  const pin = useMutation({ mutationFn: () => pipelineApi(mode).pin(run.id, !run.pinned),
    onSuccess: saved => { client.setQueryData(['pipeline', mode, 'run', run.id], saved); void client.invalidateQueries({ queryKey: ['pipeline', mode, 'runs'] }); } });
  if (run.trigger === 'BACKTEST' || run.details_expired_at) return null;
  return <>
    <Button variant="secondary" busy={pin.isPending} aria-pressed={Boolean(run.pinned)} title={t('Details of a run are removed after seven days unless it is pinned.')} onClick={() => pin.mutate()}>{run.pinned ? <PinOff size={15}/> : <Pin size={15}/>}{t(run.pinned ? 'Unpin run' : 'Pin run')}</Button>
    <ErrorBox error={pin.error}/>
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
export function RunView({ run }: { run: PipelineRun }) {
  const t = useT();
  // Re-render every second while the run is active so running durations count up without a request.
  useNow(isActiveRun(run.status));
  const steps = runSteps(run);
  const [params, setParams] = useSearchParams();
  const wanted = params.get('step');
  const rawView = params.get('view');
  const activeView: 'pipeline' | 'visualization' | 'report' =
    rawView === 'visualization' || wanted === 'visualization'
      ? 'visualization'
      : rawView === 'report'
        ? 'report'
        : 'pipeline';
  const current = steps.find(step => step.name === wanted);
  const selection: RunSelection = wanted === 'log' ? { view: 'log' } : current ? { view: 'step', step: current } : { view: 'summary' };
  /** Open a step, the full log (`log`) or the summary (null); kept in the URL so it survives reloads and can be shared. */
  const open = (value: string | null) => setParams(current => { const next = new URLSearchParams(current); next.delete('view'); if (value) next.set('step', value); else next.delete('step'); return next; });
  const index = selection.view === 'step' ? steps.indexOf(selection.step) : -1;
  useEffect(() => {
    if (activeView !== 'pipeline' || index < 0) return;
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
  /** Switch the outer view without discarding the selected pipeline step. */
  function openView(target: 'pipeline' | 'visualization' | 'report') {
    setParams(current => {
      const next = new URLSearchParams(current);
      if (target === 'pipeline') next.delete('view'); else next.set('view', target);
      if (next.get('step') === 'visualization') next.delete('step');
      return next;
    });
  }
  return <>
    <div className="step-tabs run-tabs" role="tablist" aria-label={t('Run views')}>
      <button type="button" role="tab" aria-selected={activeView === 'pipeline'} onClick={() => openView('pipeline')}>{t('Pipeline run')}</button>
      <button type="button" role="tab" aria-selected={activeView === 'visualization'} onClick={() => openView('visualization')}>{t('Visualization')}</button>
      <button type="button" role="tab" aria-selected={activeView === 'report'} onClick={() => openView('report')}>{t('Report')}</button>
    </div>
    <section role="tabpanel" aria-label={t('Pipeline run')} hidden={activeView !== 'pipeline'}>
    <Controls run={run}/>
    {(stepCounts(run, 'SEAL_INPUT')?.expired_records ?? 0) > 0 && <Notice>{t('{count} events had already left Kafka retention when this run sealed its input; they were skipped and cannot be recovered.', { count: number(stepCounts(run, 'SEAL_INPUT')!.expired_records) })}</Notice>}
    <div className="run-layout">
      <nav className="run-nav" aria-label={t('Run steps')}>
        <button type="button" className={`run-nav-item ${selection.view === 'summary' ? 'selected' : ''}`} aria-current={selection.view === 'summary' ? 'page' : undefined} onClick={() => open(null)}><House size={15}/>{t('Summary')}</button>
        {run.stages.map(stage => <div key={stage.name} className="run-nav-group">
          <h3>{t(stageNames[stage.name])}</h3>
          {stage.steps.length ? stage.steps.map(step => <button key={step.name} type="button" title={t(stepDescriptions[step.name])}
            className={`run-nav-item run-nav-step ${toneOf(step.status)} ${selection.view === 'step' && selection.step.name === step.name ? 'selected' : ''}`}
            aria-current={selection.view === 'step' && selection.step.name === step.name ? 'page' : undefined} onClick={() => open(step.name)}>
            <StepStatusIcon status={step.status}/><span className="run-nav-name">{t(stepLabel(step.name))}</span><span className="run-nav-time">{stepDuration(step)}</span>
          </button>) : <p className="run-nav-note">{t('Not configured')}</p>}
        </div>)}
        <button type="button" className={`run-nav-item run-nav-log ${selection.view === 'log' ? 'selected' : ''}`} aria-current={selection.view === 'log' ? 'page' : undefined} onClick={() => open('log')}><ScrollText size={15}/>{t('Full run log')}</button>
      </nav>
      <div className="run-main">
        {selection.view === 'summary' && <RunSummary run={run} onOpen={open}/>}
        {selection.view === 'log' && <FullRunLog run={run}/>}
        {selection.view === 'step' && <StepView key={selection.step.name} run={run} step={selection.step} index={index} total={steps.length}
          onMove={offset => { const next = steps[index + offset]; if (next) open(next.name); }}/>}
      </div>
    </div>
    </section>
    <section role="tabpanel" aria-label={t('Visualization')} hidden={activeView !== 'visualization'}>
      {activeView === 'visualization' && (run.details_expired_at ? <Panel title="Visualization"><p>{t('The map was removed with the run details after seven days.')}</p></Panel> : steps.some(step => step.name === 'CLUSTER_DOCUMENTS' && step.status === 'COMPLETED') ? <ClusterMapPanel key={run.id} runId={run.id} run={run}/> : <Panel title="Visualization"><p>{t('The map becomes available after clustering completes.')}</p></Panel>)}
    </section>
    <section role="tabpanel" aria-label={t('Report')} hidden={activeView !== 'report'}>
      {activeView === 'report' && <RunReportPanel run={run} stepLabel={stepLabel}/>}
    </section>
  </>;
}

/** The run at a glance: the step graph, headline counters, why it stopped and its input. */
function RunSummary({ run, onOpen }: { run: PipelineRun; onOpen: (step: string | null) => void }) {
  const t = useT(), steps = runSteps(run);
  const stopped = steps.find(step => ['FAILED', 'UNKNOWN', 'CANCELLED', 'RUNNING', 'QUEUED', 'CANCEL_REQUESTED'].includes(step.status));
  const highlights = ([['SEAL_INPUT', 'records_sealed', 'Kafka records sealed'], ['STORE_OBSERVATIONS', 'accepted', 'Events accepted'], ['BUILD_DOCUMENTS', 'documents_written', 'Documents built'],
    ['CLUSTER_DOCUMENTS', 'documents_clustered', 'Documents clustered'], ['CLUSTER_DOCUMENTS', 'clusters', 'Clusters'], ['MATCH_TOPICS', 'topics_created', 'New topics'], ['REVIEW_TOPICS', 'topics_removed', 'Topics taken down'], ['REVIEW_TOPICS', 'pairs_merged', 'Topics merged'], ['DETECT_TRENDS', 'trends_opened', 'Trends opened']] as const)
    .map(([step, key, label]) => ({ label, value: stepCounts(run, step)?.[key] })).filter(item => item.value != null);
  // Cards of zeros say nothing a reader needs; the counters stay on each step.
  const showHighlights = highlights.some(item => item.value! > 0);
  return <>
    <Panel title="Pipeline" description="Each box is one Processor job. Select a step to open its log."
      action={stopped && <Button variant="secondary" onClick={() => onOpen(stopped.name)}><ScrollText size={15}/>{t(statusLabel(stopped.status))} {t('at')} {t(stepLabel(stopped.name))}</Button>}>
      <RunGraph run={run} onOpen={onOpen}/>
    </Panel>
    {run.error && <Notice>{run.error.code}: {run.error.message}</Notice>}
    {run.report && run.report.verdict === 'WARNING' && (
      <Notice>{t('Completed with warnings ({codes}). Open the Report tab for details.', { codes: run.report.warnings.join(', ') })}</Notice>
    )}
    {showHighlights && <div className="run-highlights">{highlights.map(item => <div key={item.label}><strong>{number(item.value!)}</strong><span>{t(item.label)}</span></div>)}</div>}
    {run.parameters && <RunParameters run={run}/>}
    <Panel title={({ INGEST: 'Sealed Kafka input', REPROCESS: 'Reprocess window', EVALUATE: 'Evaluation time' } as const)[run.kind]} description={run.sealed ? 'Frozen by SEAL_INPUT; retries reuse exactly this input.' : 'Not sealed yet.'}>
      {run.kind === 'EVALUATE' ? <dl className="definition-list"><dt>{t('Evaluated at (T)')}</dt><dd>{date(run.sealed?.evaluated_at ?? run.evaluated_at)}</dd></dl> : run.kind === 'INGEST' ? (run.sealed?.offsets.length ? <div className="table-wrap"><table><thead><tr><th>{t('Source')}</th><th>{t('Partition')}</th><th>{t('Start')}</th><th>{t('End (exclusive)')}</th><th className="numeric">{t('Records')}</th></tr></thead><tbody>
        {run.sealed.offsets.map(o => { const source = sources.find(s => o.topic === `raw-${s}`); return <tr key={`${o.topic}-${o.partition}`}><td>{source ? <SourceBadge source={source}/> : <code>{o.topic}</code>}</td><td>{o.partition}</td><td>{number(o.start_offset)}</td><td>{number(o.end_offset)}</td><td className="numeric strong">{number(o.end_offset - o.start_offset)}</td></tr>; })}
      </tbody></table></div> : <Empty title="No offsets sealed yet" description="SEAL_INPUT freezes the Kafka ranges before ingesting."/>) : run.criteria && <dl className="definition-list">
        <dt>{t('Last seen from')}</dt><dd>{date(run.criteria.last_seen_from)}</dd>
        <dt>{t('Last seen until')}</dt><dd>{date(run.criteria.last_seen_until)} ({t('exclusive')})</dd>
        <dt>{t('Sources')}</dt><dd>{run.criteria.sources?.length ? run.criteria.sources.map(s => sourceNames[s] ?? s).join(', ') : t('All sources')}</dd>
      </dl>}
      {stepCounts(run, 'BUILD_DOCUMENTS') && <Link className="button secondary" to={`/admin/processing/documents?run_id=${run.id}`}><FileText size={15}/>{t('Documents built by this run')}</Link>}
    </Panel>
  </>;
}

/** Read a dotted key (`trend.open_min_posts`) from the nested parameter snapshot. */
export function parameterValue(parameters: Record<string, unknown>, key: string): unknown {
  return key.split('.').reduce<unknown>((value, part) => (value && typeof value === 'object' ? (value as Record<string, unknown>)[part] : undefined), parameters);
}

/** Display a parameter value exactly (0.21 must not read 0.2); a missing value is the code default. */
function showValue(value: unknown): string {
  if (value === null || value === undefined) return 'default';
  return String(value);
}

/**
 * The processing parameters this run snapshotted, grouped like the Configuration page; values overridden for
 * this run only are highlighted with the configuration value they replaced.
 */
export function RunParameters({ run }: { run: PipelineRun }) {
  const t = useT(), { mode } = usePreferences();
  const config = useQuery({ queryKey: ['pipeline', mode, 'config'], queryFn: ({ signal }) => configApi(mode).get(signal), enabled: mode !== 'demo' });
  const parameters = run.parameters ?? {}, overrides = new Map((run.overrides ?? []).map(change => [change.key, change]));
  const fields = config.data?.fields ?? [];
  const groups = [...new Set(fields.map(field => field.group))];
  const source = run.config_revision ? `Snapshot of configuration revision ${run.config_revision}` : 'Snapshot of the environment values (no stored revision)';
  return <Panel title="Parameters" description={`${source}${overrides.size ? ` (${overrides.size} overridden for this run)` : ''}. Retries reuse exactly these values.`}>
    {fields.length ? <div className="parameter-groups">{groups.map(group => <section key={group}>
      <h3>{t(configGroups.find(entry => entry.id === group)?.title ?? group)}</h3>
      <dl>{fields.filter(field => field.group === group).map(field => { const change = overrides.get(field.key); return <div key={field.key} className={change ? 'overridden' : ''}>
        <dt title={t(field.description)}>{t(field.label)}</dt>
        <dd>{showValue(parameterValue(parameters, field.key))}{change && <small>{t('config: {value}', { value: showValue(change.before) })}</small>}</dd>
      </div>; })}</dl>
    </section>)}</div> : <pre className="parameter-json">{JSON.stringify(parameters, null, 2)}</pre>}
  </Panel>;
}

/** Steps as lanes of arrows, one stage after another top to bottom; long stages wrap onto further lanes. */
function RunGraph({ run, onOpen }: { run: PipelineRun; onOpen: (step: string) => void }) {
  const t = useT();
  return <div className="run-graph">{run.stages.map(stage => <section key={stage.name} aria-label={t(stageNames[stage.name])}>
    {(stage.steps.length ? chunks(stage.steps, LANE_SIZE) : [[] as PipelineStep[]]).map((steps, part) => <div key={part} className="graph-lane">
      <div className="graph-lane-label">{t(stageNames[stage.name])}{steps[0] && laneSubtitles[steps[0].name] && <span>{t(laneSubtitles[steps[0].name]!)}</span>}
        {steps.length > 0 && <span>{t('{done}/{total} done', { done: steps.filter(s => s.status === 'COMPLETED').length, total: steps.length })}</span>}</div>
      {steps.length ? <div className="graph-row">{steps.map((step, i) => <Fragment key={step.name}>
        {i > 0 && <GraphArrow done={steps[i - 1].status === 'COMPLETED'}/>}
        <button type="button" title={t(stepDescriptions[step.name])} className={`ci-step ${toneOf(step.status)}`} onClick={() => onOpen(step.name)}>
          <StepStatusIcon status={step.status}/><span className="ci-step-title">{t(stepLabel(step.name))}</span>
          <small><Facts items={[step.attempts.length > 1 && `${t('Attempt')} ${step.attempts.length}`, stepDuration(step) || t(statusLabel(step.status))]}/></small>
        </button>
      </Fragment>)}</div> : <p className="muted">{t('Not configured on the server (PROCESSING_ENABLED is false when this run was created).')}</p>}
    </div>)}
  </section>)}</div>;
}

/** Arrow between two steps; green once the step before it completed. */
function GraphArrow({ done }: { done: boolean }) {
  return <svg className={`graph-arrow ${done ? 'done' : ''}`} viewBox="0 0 38 18" aria-hidden="true"><path d="M2 9H28" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"/><path d="M25 3.5L35 9L25 14.5Z" fill="currentColor"/></svg>;
}

/** One step in a fixed frame: header, counters, then the log or the attempts. */
function StepView({ run, step, index, total, onMove }: { run: PipelineRun; step: PipelineStep; index: number; total: number; onMove: (offset: number) => void }) {
  const t = useT(), [tab, setTab] = useState<'log' | 'attempts'>('log');
  const last = step.attempts.at(-1), counts = last?.counts ?? last?.progress;
  const stage = run.stages.find(s => s.steps.some(candidate => candidate.name === step.name))?.name;
  const split = step.name === 'MATCH_TOPICS' && counts ? matchingParts(counts) : null;
  return <section className="step-view" aria-label={t(stepLabel(step.name))}>
    <header className="step-view-head">
      <span className="step-view-icon">{stepIcons[step.name] ?? null}</span>
      <div className="step-view-title">
        <h2>{t(stepLabel(step.name))} <Badge value={step.status === 'PENDING' ? 'NOT_STARTED' : step.status}>{step.status === 'PENDING' ? t('Pending') : undefined}</Badge></h2>
        <p>{t(stepDescriptions[step.name])}</p>
        <dl className="step-facts">
          {stage && <div><dt>{t('Stage')}</dt><dd>{t(stageNames[stage])}</dd></div>}
          <div><dt>{t('Step')}</dt><dd>{index + 1} / {total}</dd></div>
          <div><dt>{t('Duration')}</dt><dd>{stepDuration(step) || '—'}</dd></div>
          <div><dt>{t('Attempts')}</dt><dd>{step.attempts.length}</dd></div>
        </dl>
      </div>
      <div className="step-view-actions">
        <div className="step-view-move">
          <Button variant="secondary" disabled={index === 0} onClick={() => onMove(-1)} title={t('Previous step (←)')}><ChevronLeft size={15}/>{t('Previous')}</Button>
          <Button variant="secondary" disabled={index === total - 1} onClick={() => onMove(1)} title={t('Next step (→)')}>{t('Next')}<ChevronRight size={15}/></Button>
        </div>
        {step.name === 'CLUSTER_DOCUMENTS' && step.status === 'COMPLETED' && <Link className="button secondary step-visualization-link" to={`?step=${step.name}&view=visualization`}>{t('Open visualization')}</Link>}
      </div>
    </header>
    {split?.parts.map(part => <div key={part.title} className="step-counters" role="group" aria-label={t(part.title)}>
      <strong className="step-part-title">{t(part.title)}</strong>
      {part.counters.map(([label, value]) => <span key={label} className="step-counter"><strong>{number(value)}</strong>{t(label)}</span>)}
    </div>)}
    <div className="step-counters" aria-label={t('Counters')}>
      {split && <strong className="step-part-title">{t('Whole step')}</strong>}
      {counts ? Object.entries(split?.rest ?? counts).map(([key, value]) => <span key={key} className="step-counter"><strong>{counterValue(key, value)}</strong>{t(counterName(key))}</span>)
        : <span className="muted">{t(last ? 'Counters appear when the step reports progress.' : 'Not started: the step runs after the previous step completes and the run is not paused.')}</span>}
      {last?.progress && !last.counts && <span className="muted">{t('Live progress')}</span>}
    </div>
    <div className="step-tabs" role="tablist">
      <button type="button" role="tab" aria-selected={tab === 'log'} className={tab === 'log' ? 'selected' : ''} onClick={() => setTab('log')}>{t('Log')}</button>
      <button type="button" role="tab" aria-selected={tab === 'attempts'} className={tab === 'attempts' ? 'selected' : ''} onClick={() => setTab('attempts')}>{t('Attempts')}<span className="step-tab-count">{step.attempts.length}</span></button>
    </div>
    {tab === 'log' ? <StepLog run={run} step={step}/> : <div className="step-attempts">
      {step.attempts.length ? <div className="table-wrap"><table><thead><tr><th>{t('Attempt')}</th><th>{t('Status')}</th><th>{t('Started')}</th><th>{t('Duration')}</th><th>{t('Error')}</th></tr></thead><tbody>
        {step.attempts.map(a => <tr key={a.job_id}><td>#{a.number}<small><code>{a.job_id.slice(-8)}</code></small></td><td><Badge value={a.status}/></td><td className="nowrap">{date(a.started_at)}</td><td>{elapsed(a.started_at, a.finished_at)}</td><td>{a.error ? <><strong>{a.error.code}</strong><small>{a.error.message}</small></> : t('None')}</td></tr>)}
      </tbody></table></div> : <Empty title="Not dispatched yet" description="The step starts after the previous step completes and the run is not paused."/>}
      {(run.status === 'FAILED' || run.status === 'UNKNOWN') && <p className="muted text-sm">{t('Retry adds a new attempt to the step that did not complete.')}</p>}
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
  const t = useT(), { mode } = usePreferences();
  const active = isActiveRun(run.status);
  const log = useRunLog((after, limit, signal) => runLogsApi(mode).pipeline(run.id, { after, limit }, signal), active, `${mode}:${run.id}:all`, run.id);
  return <section className="step-view" aria-label={t('Full run log')}>
    <header className="step-view-head"><span className="step-view-icon"><ScrollText size={16}/></span>
      <div className="step-view-title"><h2>{t('Full run log')}</h2><p>{t('Every step in order; select a step header to collapse it.')}</p></div></header>
    <LogViewer {...log} active={active} fileName={run.id}
      groupOf={line => line.step ? { key: `${line.step}#${line.attempt ?? 1}`, title: `${t(stepLabel(line.step))}${line.attempt && line.attempt > 1 ? ` (${t('attempt')} ${line.attempt})` : ''}` } : null}/>
  </section>;
}

const actionLabels: Record<PipelineAction, string> = { pause: 'Pause after this step', resume: 'Resume', cancel: 'Cancel run', retry: 'Retry failed step' };

/** Pause, resume, cancel and retry with the run's control revision (compare-and-set). */
function Controls({ run }: { run: PipelineRun }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient(), [confirmCancel, setConfirmCancel] = useState(false);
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
  return <section className="run-controls" aria-label={t('Run controls')}>
    <p>{t(hint)}</p>
    <div className="run-controls-actions">
      {actions.map(action => <Button key={action} variant={action === 'pause' ? 'secondary' : 'primary'} disabled={mutation.isPending} onClick={() => mutation.mutate(action)}>{icons[action]}{t(actionLabels[action])}</Button>)}
      {canCancel && <Button variant="danger" disabled={mutation.isPending} onClick={() => setConfirmCancel(true)}>{icons.cancel}{t(actionLabels.cancel)}</Button>}
    </div>
    {mutation.error ? <div className="run-controls-error"><ErrorBox error={mutation.error}/></div> : null}
    <Modal open={confirmCancel} onOpenChange={value => { if (!mutation.isPending) setConfirmCancel(value); }} title="Cancel this run?" description="The running step is stopped and no further step starts. Data already written stays consistent. A cancelled run cannot be resumed or retried.">
      <ErrorBox error={mutation.error}/>
      <div className="form-actions"><Button variant="secondary" disabled={mutation.isPending} onClick={() => setConfirmCancel(false)}>{t('Keep running')}</Button><Button variant="danger" busy={mutation.isPending} onClick={() => mutation.mutate('cancel')}>{t('Confirm cancellation')}</Button></div>
    </Modal>
  </section>;
}
