import { v7 as uuid } from 'uuid';
import { ApiError } from './client';
import { isActiveRun, processingSteps, sources, stepsByKind, type DemoState, type PipelineAction, type PipelineCriteria, type PipelineKind, type PipelineRun, type PipelineStep, type PipelineStepName, type RunReport, type StepAttempt } from './contracts';

/** Simulated step duration; long enough to pause or cancel from the UI. */
export const DEMO_STEP_MS = 1500;
const demoOffsets = sources.map(source => ({ topic: `raw-${source}`, partition: 0, start_offset: 1200, end_offset: 1450 }));
const demoCounts: Partial<Record<PipelineStepName, Record<string, number>>> = {
  SEAL_INPUT: { partitions: 4, records_sealed: 1000, expired_records: 0, offset_resets: 0 },
  STORE_OBSERVATIONS: { records_read: 1000, accepted: 992, replayed: 6, rejected_INVALID_CONTRACT: 2, items_written: 940, published_at_conflicts: 0 },
  EXTRACT_OCR: { items_selected: 940, images_cached: 120, images_read: 610, images_with_text: 402, images_without_text: 203, images_failed: 5 },
  BUILD_DOCUMENTS: { items_selected: 940, documents_written: 884, documents_unchanged: 18, documents_skipped: 38, empty_text: 7, short_text: 31, transcript_borrowed: 3 },
  SELECT_DOCUMENTS: { documents_selected: 6200, documents_excluded_reply: 410, documents_excluded_short_text: 120, documents_excluded_bot_author: 64 },
  EMBED_DOCUMENTS: { documents_eligible: 6200, embeddings_reused: 5260, embeddings_created: 940, queries: 12, query_embeddings_created: 1 },
  FILTER_OFF_QUERY: { documents_scored: 2400, documents_off_query: 380, documents_kept: 5820 },
  CLUSTER_DOCUMENTS: { documents_clustered: 5820, clusters: 42, outliers: 410 },
  MATCH_TOPICS: { clusters: 42, clusters_joined: 33, clusters_dropped: 4, clusters_skipped: 0, topics_created: 5, topics_matched: 31, candidate_topics: 58, regroup_documents: 2140, regroup_clusters: 9, regroup_asked: 6, regroup_joined: 2, regroup_created: 2, regroup_dropped: 2, regroup_skipped: 0, llm_input_tokens: 61000, llm_output_tokens: 900 },
  REVIEW_TOPICS: { topics_checked: 11, topics_kept: 9, topics_removed: 1, topics_watch: 1, topics_check_failed: 0, pairs_compared: 6, pairs_merged: 1, pairs_different: 5, pairs_unsure: 0, pairs_failed: 0, llm_input_tokens: 74000, llm_output_tokens: 17 },
  ANALYZE_TOPICS: { topics_analyzed: 9, topics_reused: 22, topics_reviewed: 9, topics_unconfirmed: 5, topics_incomplete: 2, topics_failed: 0, post_picks_failed: 0, reviews_failed: 0, facet_calls_failed: 0, facets_created: 14, facet_summaries_written: 38, llm_input_tokens: 1_234_154, llm_output_tokens: 520_530, llm_cache_hits: 18, llm_unexpected_reasoning_calls: 3 },
  DETECT_TRENDS: { topics_observed: 47, topics_with_open_trend: 6, trends_opened: 2, topics_few_posts: 36, topics_few_sources: 3, sources_down: 0 },
  UPDATE_TRENDS: { trends_updated: 8, trends_emerging: 2, trends_rising: 3, trends_falling: 2, trends_ended: 1, trends_ended_cooled_down: 1 },
};

const demoPeakRSSMB: Partial<Record<PipelineStepName, number>> = {
  SEAL_INPUT: 410,
  STORE_OBSERVATIONS: 680,
  EXTRACT_OCR: 1290,
  BUILD_DOCUMENTS: 1120,
  SELECT_DOCUMENTS: 980,
  EMBED_DOCUMENTS: 1940,
  FILTER_OFF_QUERY: 1350,
  CLUSTER_DOCUMENTS: 2680,
  MATCH_TOPICS: 1580,
  REVIEW_TOPICS: 1180,
  ANALYZE_TOPICS: 1420,
  DETECT_TRENDS: 890,
  UPDATE_TRENDS: 840,
};

/** Compute a synthetic RunReport matching the Go server's BuildRunReport rules for demo mode. */
function buildDemoReport(run: PipelineRun): RunReport {
  const memoryLimitMB = 3072;
  const threshold = 85;
  let peakRSSMB: number | undefined;
  let peakRSSStep: string | undefined;
  const totals = { sealed: 0, created: 0, analyzed: 0, reused: 0, incomplete: 0, failed: 0, postPicks: 0, reviews: 0, facetFailed: 0, facets: 0, summaries: 0, opened: 0, updated: 0, input: 0, output: 0, cache: 0, unexpected: 0 };
  for (const step of runSteps(run)) {
    for (const att of step.attempts) {
      if (att.peak_rss_mb != null && (peakRSSMB == null || att.peak_rss_mb > peakRSSMB)) {
        peakRSSMB = att.peak_rss_mb;
        peakRSSStep = step.name;
      }
    }
    const c = step.attempts.at(-1)?.counts;
    if (!c) continue;
    totals.input += c.llm_input_tokens ?? 0;
    totals.output += c.llm_output_tokens ?? 0;
    totals.cache += c.llm_cache_hits ?? 0;
    totals.unexpected += c.llm_unexpected_reasoning_calls ?? 0;
    if (step.name === 'SEAL_INPUT') totals.sealed += c.records_sealed ?? 0;
    if (step.name === 'MATCH_TOPICS') totals.created += c.topics_created ?? 0;
    if (step.name === 'ANALYZE_TOPICS') {
      totals.analyzed += c.topics_analyzed ?? 0;
      totals.reused += c.topics_reused ?? 0;
      totals.incomplete += c.topics_incomplete ?? 0;
      totals.failed += c.topics_failed ?? 0;
      totals.postPicks += c.post_picks_failed ?? 0;
      totals.reviews += c.reviews_failed ?? 0;
      totals.facetFailed += c.facet_calls_failed ?? 0;
      totals.facets += c.facets_created ?? 0;
      totals.summaries += c.facet_summaries_written ?? 0;
    }
    if (step.name === 'DETECT_TRENDS') totals.opened += c.trends_opened ?? 0;
    if (step.name === 'UPDATE_TRENDS') totals.updated += c.trends_updated ?? 0;
  }
  const warnings: string[] = [];
  if (totals.incomplete > 0) warnings.push('TOPICS_INCOMPLETE');
  if (totals.failed > 0) warnings.push('TOPICS_FAILED');
  if (totals.postPicks > 0) warnings.push('POST_PICKS_FAILED');
  if (totals.reviews > 0) warnings.push('REVIEWS_FAILED');
  if (totals.facetFailed > 0) warnings.push('FACET_CALLS_FAILED');
  if (totals.unexpected > 0) warnings.push('UNEXPECTED_REASONING_TOKENS');
  if (peakRSSMB != null && (peakRSSMB / memoryLimitMB) * 100 >= threshold) warnings.push('HIGH_MEMORY_USAGE');
  warnings.sort();
  const verdict = run.status === 'FAILED' || run.error ? 'FAILED' : warnings.length > 0 ? 'WARNING' : 'OK';
  return {
    verdict, warnings, duration_ms: run.worked_ms ?? 0, peak_rss_mb: peakRSSMB, peak_rss_step: peakRSSStep,
    memory_limit_mb: memoryLimitMB, memory_threshold_percent: threshold,
    records_sealed: totals.sealed, topics_created: totals.created, topics_analyzed: totals.analyzed, topics_reused: totals.reused,
    topics_incomplete: totals.incomplete, topics_failed: totals.failed, post_picks_failed: totals.postPicks, reviews_failed: totals.reviews,
    facet_calls_failed: totals.facetFailed, facets_created: totals.facets, facet_summaries_written: totals.summaries,
    trends_opened: totals.opened, trends_updated: totals.updated,
    llm_input_tokens: totals.input, llm_output_tokens: totals.output, llm_cache_hits: totals.cache,
    llm_unexpected_reasoning_calls: totals.unexpected, topic_effort: 'none', facet_effort: 'none',
    error_code: run.error?.code, error_message: run.error?.message,
  };
}

/** Build an attempt record. */
function attempt(number: number, status: StepAttempt['status'], at: string, finished: string | null, extra: Partial<StepAttempt> = {}): StepAttempt {
  return { number, job_id: uuid(), status, accepted_at: at, started_at: at, finished_at: finished, progress: null, counts: null, error: null, ...extra };
}

/** Build a run skeleton with every defined step PENDING, mirroring the Backend definition. */
function skeleton(kind: PipelineKind, criteria: PipelineCriteria | null, requestedAt: string, commandId: string, evaluatedAt: string | null = null): PipelineRun {
  const pending = (names: PipelineStepName[]): PipelineStep[] => names.map(name => ({ name, status: 'PENDING', attempts: [] }));
  return { id: uuid(), command_id: commandId, kind, trigger: 'MANUAL', status: 'QUEUED', criteria, evaluated_at: evaluatedAt, parameters: null, sealed: null, preprocessing_version: null,
    stages: [{ name: 'PREPROCESSING', steps: pending(stepsByKind[kind]) }, { name: 'PROCESSING', steps: pending(processingSteps) }],
    control_revision: 0, control_action: '', control_requested_at: null, error: null, requested_at: requestedAt, started_at: null, finished_at: null, pinned: false, details_expired_at: null };
}

/** Set the running time from the attempts, like the Backend does for every run it returns. */
function countWork(run: PipelineRun): PipelineRun {
  const attempts = runSteps(run).flatMap(step => step.attempts);
  run.worked_ms = attempts.reduce((sum, item) => sum + (item.started_at && item.finished_at ? Date.parse(item.finished_at) - Date.parse(item.started_at) : 0), 0);
  run.working_since = attempts.find(item => !item.finished_at && inFlight(item.status))?.started_at ?? null;
  return run;
}

/** Synthetic history: a completed ingest whose INGEST step was interrupted then retried, and a failed reprocess to retry. */
export function demoPipelineRuns(at: (hoursAgo: number) => string): PipelineRun[] {
  const ingest = skeleton('INGEST', null, at(2), uuid());
  const [seal, ing, ocr, build] = ingest.stages[0].steps;
  Object.assign(seal, { status: 'COMPLETED', attempts: [attempt(1, 'COMPLETED', at(2), at(2), { counts: demoCounts.SEAL_INPUT, peak_rss_mb: demoPeakRSSMB.SEAL_INPUT })] });
  Object.assign(ing, { status: 'COMPLETED', attempts: [attempt(1, 'FAILED', at(2), at(1.98), { error: { code: 'INTERRUPTED', message: 'The worker shut down during the job.' } }), attempt(2, 'COMPLETED', at(1.9), at(1.88), { counts: demoCounts.STORE_OBSERVATIONS, peak_rss_mb: demoPeakRSSMB.STORE_OBSERVATIONS })] });
  Object.assign(ocr, { status: 'COMPLETED', attempts: [attempt(1, 'COMPLETED', at(1.88), at(1.88), { counts: demoCounts.EXTRACT_OCR, peak_rss_mb: demoPeakRSSMB.EXTRACT_OCR })] });
  Object.assign(build, { status: 'COMPLETED', attempts: [attempt(1, 'COMPLETED', at(1.88), at(1.87), { counts: demoCounts.BUILD_DOCUMENTS, peak_rss_mb: demoPeakRSSMB.BUILD_DOCUMENTS })] });
  ingest.stages[1].steps.forEach((step, index) => Object.assign(step, { status: 'COMPLETED',
    attempts: [attempt(1, 'COMPLETED', at(1.87 - index * 0.01), at(1.86 - index * 0.01), { counts: demoCounts[step.name] ?? null, peak_rss_mb: demoPeakRSSMB[step.name] })] }));
  Object.assign(ingest, { status: 'COMPLETED', sealed: { offsets: demoOffsets, criteria: null, evaluated_at: at(2) }, preprocessing_version: 'v1', started_at: at(2), finished_at: at(1.84), control_revision: 1, control_action: 'retry' });
  const criteria: PipelineCriteria = { sources: null, last_seen_from: at(48), last_seen_until: at(1) };
  const reprocess = skeleton('REPROCESS', criteria, at(1), uuid());
  const [rSeal, rOcr, rBuild] = reprocess.stages[0].steps;
  Object.assign(rSeal, { status: 'COMPLETED', attempts: [attempt(1, 'COMPLETED', at(1), at(1), { counts: { partitions: 0, records_sealed: 0, expired_records: 0, offset_resets: 0 }, peak_rss_mb: 390 })] });
  Object.assign(rOcr, { status: 'COMPLETED', attempts: [attempt(1, 'COMPLETED', at(1), at(1), { counts: { items_selected: 120, images_cached: 0, images_read: 0 }, peak_rss_mb: 860 })] });
  const failure = { code: 'STEP_FAILED', message: 'Py4JJavaError: executor lost (demo)' };
  Object.assign(rBuild, { status: 'FAILED', attempts: [attempt(1, 'FAILED', at(1), at(0.98), { error: failure, peak_rss_mb: 1640 })] });
  Object.assign(reprocess, { status: 'FAILED', sealed: { offsets: [], criteria, evaluated_at: at(1) }, preprocessing_version: 'v1', started_at: at(1), finished_at: at(0.98), error: failure });
  return [reprocess, ingest].map(run => {
    countWork(run);
    run.report = buildDemoReport(run);
    return run;
  });
}

/** Steps of a run in execution order. */
export function runSteps(run: PipelineRun): PipelineStep[] { return run.stages.flatMap(stage => stage.steps); }

/** First step that has not completed, or undefined when all completed. */
function currentStep(run: PipelineRun): PipelineStep | undefined { return runSteps(run).find(step => step.status !== 'COMPLETED'); }

const inFlight = (status: StepAttempt['status']) => status === 'QUEUED' || status === 'RUNNING' || status === 'CANCEL_REQUESTED';

/** Create a demo run with the same idempotency and single-active-run rules as the Backend. */
export function createDemoRun(state: DemoState, kind: PipelineKind, criteria: PipelineCriteria | null, commandId: string, now: string, evaluatedAt: string | null = null): PipelineRun {
  const existing = state.pipelineRuns.find(run => run.command_id === commandId);
  if (existing) return existing;
  if (state.pipelineRuns.some(run => isActiveRun(run.status))) throw new ApiError('PIPELINE_RUN_ALREADY_ACTIVE', 'Another pipeline run is still active.', [], undefined, 409);
  if ((kind === 'REPROCESS') !== (criteria !== null)) throw new ApiError('VALIDATION_FAILED', 'Criteria are required for reprocess runs only.', [{ field: 'criteria', message: 'Invalid for this kind' }], undefined, 422);
  if ((kind === 'EVALUATE') !== (evaluatedAt !== null)) throw new ApiError('VALIDATION_FAILED', 'An evaluation time is required for evaluate runs only.', [{ field: 'evaluated_at', message: 'Invalid for this kind' }], undefined, 422);
  if (evaluatedAt && Date.parse(evaluatedAt) > Date.parse(now)) throw new ApiError('VALIDATION_FAILED', 'The request contains invalid values.', [{ field: 'evaluated_at', message: 'must not be in the future' }], undefined, 422);
  const latest = state.pipelineRuns.filter(item => item.status === 'COMPLETED' && item.sealed?.evaluated_at).map(item => item.sealed!.evaluated_at!).sort().at(-1);
  if (evaluatedAt && latest && Date.parse(evaluatedAt) < Date.parse(latest)) throw new ApiError('PIPELINE_EVALUATION_OUT_OF_ORDER', 'The evaluation time is earlier than the last completed evaluation.', [], undefined, 409);
  const run = skeleton(kind, criteria, now, commandId, evaluatedAt);
  state.pipelineRuns.unshift(run);
  // Like the Backend, the first step is dispatched as soon as the run is created.
  advanceDemoRun(run, Date.parse(now));
  return run;
}

const transitions: Record<PipelineAction, (status: PipelineRun['status']) => PipelineRun['status'] | null> = {
  pause: status => (status === 'RUNNING' || status === 'QUEUED' ? 'PAUSE_REQUESTED' : null),
  resume: status => (status === 'PAUSED' ? 'RESUME_REQUESTED' : null),
  cancel: status => (isActiveRun(status) && status !== 'CANCEL_REQUESTED' ? 'CANCEL_REQUESTED' : null),
  retry: status => (status === 'FAILED' || status === 'UNKNOWN' ? 'QUEUED' : null),
};

/** Apply a control request with compare-and-set, mirroring the Backend's conflict rules. */
export function controlDemoRun(state: DemoState, id: string, action: PipelineAction, expected: number, now: string): PipelineRun {
  const run = state.pipelineRuns.find(item => item.id === id);
  if (!run) throw new ApiError('PIPELINE_RUN_NOT_FOUND', 'The pipeline run was not found.', [], undefined, 404);
  if (run.control_revision === expected + 1 && run.control_action === action) return run;
  const next = run.control_revision === expected ? transitions[action](run.status) : null;
  if (!next) throw new ApiError('PIPELINE_CONTROL_CONFLICT', 'The run state or control revision has changed.', [], undefined, 409);
  if (action === 'retry' && state.pipelineRuns.some(other => other.id !== id && isActiveRun(other.status))) throw new ApiError('PIPELINE_RUN_ALREADY_ACTIVE', 'Another pipeline run is still active.', [], undefined, 409);
  Object.assign(run, { status: next, control_revision: expected + 1, control_action: action, control_requested_at: now });
  if (action === 'retry') Object.assign(run, { error: null, finished_at: null });
  const step = currentStep(run), last = step?.attempts.at(-1);
  if (action === 'cancel' && step && last && inFlight(last.status)) { last.status = 'CANCEL_REQUESTED'; step.status = 'CANCEL_REQUESTED'; }
  advanceDemoRun(run, Date.parse(now));
  return run;
}

/** Finish a run with a terminal status. */
function finish(run: PipelineRun, status: PipelineRun['status'], at: string, error: PipelineRun['error'] = null) { Object.assign(run, { status, finished_at: at, error }); }

/** Advance one active demo run by at most one step completion and one dispatch. */
export function advanceDemoRun(run: PipelineRun, now: number): boolean {
  const changed = advance(run, now);
  if (changed) countWork(run);
  return changed;
}

/** Apply the transition of `advanceDemoRun`. */
function advance(run: PipelineRun, now: number): boolean {
  if (!isActiveRun(run.status)) return false;
  const at = new Date(now).toISOString();
  if (run.status === 'RESUME_REQUESTED') run.status = 'RUNNING';
  let step = currentStep(run);
  const last = step?.attempts.at(-1);
  if (step && last && inFlight(last.status)) {
    if (now - Date.parse(last.started_at ?? at) < DEMO_STEP_MS) return run.status === 'RUNNING';
    if (last.status === 'CANCEL_REQUESTED') {
      Object.assign(last, { status: 'CANCELLED', finished_at: at }); step.status = 'CANCELLED';
      finish(run, 'CANCELLED', at);
      return true;
    }
    Object.assign(last, { status: 'COMPLETED', finished_at: at, counts: demoCounts[step.name] ?? null }); step.status = 'COMPLETED';
    if (step.name === 'SEAL_INPUT') run.sealed = { offsets: run.kind === 'INGEST' ? demoOffsets : [], criteria: run.criteria, evaluated_at: run.evaluated_at ?? at };
    run.preprocessing_version = 'v1';
    step = currentStep(run);
  } else if (step && last && !inFlight(last.status) && step.status !== 'PENDING' && run.status !== 'QUEUED') {
    return false;
  }
  if (!step) { finish(run, 'COMPLETED', at); return true; }
  if (run.status === 'CANCEL_REQUESTED') { finish(run, 'CANCELLED', at); return true; }
  if (run.status === 'PAUSE_REQUESTED') { run.status = 'PAUSED'; return true; }
  if (run.status === 'PAUSED') return false;
  step.attempts.push(attempt(step.attempts.length + 1, 'RUNNING', at, null));
  step.status = 'RUNNING';
  run.status = 'RUNNING';
  run.started_at ??= at;
  return true;
}
