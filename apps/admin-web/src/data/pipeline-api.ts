import { ApiError, queryString, request, requestPage } from './client';
import { controlDemoRun, createDemoRun } from './demo-pipeline';
import { demoSnapshot, updateDemo } from './demo-store';
import { demoPage, type ListQuery } from './scraper-api';
import type { NotificationSendReport } from './notify-api';
import type { ConfigValue, DataMode, DocumentDetail, Item, ItemDocument, KafkaBacklog, Page, PipelineAction, PipelineCriteria, PipelineKind, PipelineRun, PipelineSummary, RawObservation } from './contracts';

/** PipelineApi: the Backend owns runs; the dashboard starts and controls them through it. */
export interface PipelineApi {
  summary(signal?: AbortSignal): Promise<PipelineSummary>;
  runs(query: ListQuery, signal?: AbortSignal): Promise<Page<PipelineRun>>;
  run(id: string, signal?: AbortSignal): Promise<PipelineRun>;
  create(kind: PipelineKind, criteria: PipelineCriteria | null, key: string, evaluatedAt?: string | null, parameters?: Record<string, ConfigValue>): Promise<PipelineRun>;
  control(id: string, action: PipelineAction, revision: number): Promise<PipelineRun>;
  /** Keep a run's documents, clusters and map past the seven days details are stored, or release them. */
  pin(id: string, pinned: boolean): Promise<PipelineRun>;
  /** Re-send a run's summary report over the enabled notification channels. */
  notify(id: string): Promise<NotificationSendReport>;
  documents(query: ListQuery, signal?: AbortSignal): Promise<Page<ItemDocument>>;
  document(id: string, signal?: AbortSignal): Promise<DocumentDetail>;
}

const root = '/api/v1/admin/pipeline';

/** Read one success envelope's data. */
async function resource<T>(path: string, init?: RequestInit): Promise<T> { return (await request<T>(path, init)).data; }

const live: PipelineApi = {
  summary: signal => resource(`${root}/summary`, { signal }),
  runs: (query, signal) => requestPage(`${root}/runs?${queryString(query)}`, signal),
  run: (id, signal) => resource(`${root}/runs/${encodeURIComponent(id)}`, { signal }),
  create: (kind, criteria, key, evaluatedAt, parameters) => resource(`${root}/runs`, { method: 'POST', headers: { 'Idempotency-Key': key },
    body: JSON.stringify({ kind, ...(criteria ? { criteria } : {}), ...(evaluatedAt ? { evaluated_at: evaluatedAt } : {}), ...(parameters && Object.keys(parameters).length ? { parameters } : {}) }) }),
  control: (id, action, revision) => resource(`${root}/runs/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: JSON.stringify({ expected_control_revision: revision }) }),
  pin: (id, pinned) => resource(`${root}/runs/${encodeURIComponent(id)}/${pinned ? 'pin' : 'unpin'}`, { method: 'POST' }),
  notify: id => resource(`${root}/runs/${encodeURIComponent(id)}/notify`, { method: 'POST' }),
  documents: (query, signal) => requestPage(`${root}/documents?${queryString(query)}`, signal),
  document: (id, signal) => resource(`${root}/documents/${encodeURIComponent(id)}`, { signal }),
};

export const demoVersion = 'v1';

/** Derive one synthetic document per demo item, mirroring the real composition (title, then text). */
export function demoDocument(item: Item, runId: string): ItemDocument {
  const parts = ([['title', item.title], ['text', item.text]] as const).filter(([, value]) => value && value.trim());
  const texts: string[] = [];
  const observation = `${item.id}:obs:${item.observations.length}`, origins: Record<string, string> = {};
  for (const [part, value] of parts) {
    const normalized = value!.normalize('NFC').split('\n').map(line => line.split(/\s+/).filter(Boolean).join(' ')).join('\n').trim();
    if (normalized && !texts.includes(normalized)) { texts.push(normalized); origins[part] = observation; }
  }
  const text = texts.join('\n');
  return { id: item.id, content_item_id: item.id, preprocessing_version: demoVersion, observation_id: observation,
    source: item.source, published_at: item.published_at, collected_at: item.collected_at, analysis_text: text, parts: { title: item.title, text: item.text, transcript: null, ocr: null, hashtags: [], sources: origins },
    char_length: text.length, built_by_run_id: runId, built_at: item.collected_at };
}

/** Build every synthetic document from the shared demo items. */
function demoDocuments(): ItemDocument[] {
  const state = demoSnapshot(), runId = state.pipelineRuns.find(run => run.kind === 'INGEST' && run.status === 'COMPLETED')?.id ?? '';
  return state.items.map(item => demoDocument(item, runId));
}

/** Apply the closed server filters to synthetic documents. */
function filterDocuments(documents: ItemDocument[], query: ListQuery): ItemDocument[] {
  const search = String(query['filter[q]'] ?? '').toLocaleLowerCase('vi');
  return documents.filter(doc => (!query['filter[source]'] || doc.source === query['filter[source]'])
    && (!query['filter[version]'] || doc.preprocessing_version === query['filter[version]'])
    && (!query['filter[run_id]'] || doc.built_by_run_id === query['filter[run_id]'])
    && (!search || doc.analysis_text.toLocaleLowerCase('vi').includes(search)));
}

/** Synthetic watermarks: demo topics keep receiving events after the last completed ingest run. */
export function demoBacklog(runs: PipelineRun[]): KafkaBacklog {
  const last = runs.find(run => run.kind === 'INGEST' && run.status === 'COMPLETED');
  const partitions = (last?.sealed?.offsets ?? []).map((offset, index) => {
    const high = offset.end_offset + 12 * (index + 1);
    return { topic: offset.topic, partition: offset.partition, low: 0, high, next: offset.end_offset, pending: high - offset.end_offset, expired: 0 };
  });
  return { available: true, pending: partitions.reduce((sum, p) => sum + p.pending, 0), expired: 0, partitions };
}

/** Require a synthetic record, matching the live API's not-found codes. */
function found<T>(value: T | undefined, code: string): T { if (value === undefined) throw new ApiError(code, 'Record not found.', [], undefined, 404); return structuredClone(value); }

/** Run a demo mutation and return a detached copy of the affected run. */
function mutate(change: (state: ReturnType<typeof demoSnapshot>, now: string) => PipelineRun): PipelineRun {
  let result: PipelineRun | undefined;
  updateDemo(state => { result = structuredClone(change(state, new Date().toISOString())); });
  return result!;
}

const demo: PipelineApi = {
  summary: async () => {
    const state = demoSnapshot(), documents = demoDocuments();
    return { observations: state.items.reduce((sum, item) => sum + item.observations.length, 0), items: state.items.length,
      documents: [{ version: demoVersion, documents: documents.length }],
      latest_run: structuredClone(state.pipelineRuns[0] ?? null),
      active_run: structuredClone(state.pipelineRuns.find(run => ['QUEUED', 'RUNNING', 'PAUSE_REQUESTED', 'PAUSED', 'RESUME_REQUESTED', 'CANCEL_REQUESTED'].includes(run.status)) ?? null),
      backlog: demoBacklog(state.pipelineRuns) };
  },
  runs: async query => demoPage(demoSnapshot().pipelineRuns.filter(run => (!query['filter[kind]'] || run.kind === query['filter[kind]']) && (!query['filter[status]'] || run.status === query['filter[status]'])), query, '-requested_at'),
  run: async id => found(demoSnapshot().pipelineRuns.find(run => run.id === id), 'PIPELINE_RUN_NOT_FOUND'),
  create: async (kind, criteria, key, evaluatedAt) => mutate((state, now) => createDemoRun(state, kind, criteria, key, now, evaluatedAt ?? null)),
  control: async (id, action, revision) => mutate((state, now) => controlDemoRun(state, id, action, revision, now)),
  pin: async (id, pinned) => mutate(state => { const run = found(state.pipelineRuns.find(item => item.id === id), 'PIPELINE_RUN_NOT_FOUND'); state.pipelineRuns.find(item => item.id === id)!.pinned = pinned; return { ...run, pinned }; }),
  notify: async () => { throw new ApiError('DEMO_UNAVAILABLE', 'Notifications run on the server; switch to live data to send reports.', [], undefined, 409); },
  documents: async query => demoPage(filterDocuments(demoDocuments(), query), query, '-collected_at'),
  document: async id => {
    const state = demoSnapshot(), item = state.items.find(entry => entry.id === id);
    const document = found(item && demoDocuments().find(doc => doc.id === id), 'ITEM_DOCUMENT_NOT_FOUND');
    const observations: RawObservation[] = item!.observations.map((observation, index) => ({ id: `${item!.id}:obs:${index + 1}`, url: item!.url, published_at: item!.published_at, collected_at: observation.at,
      title: item!.title, text: item!.text, tags: null, language: item!.language, transcript: null, author: { external_id: null, username: null, display_name: item!.author, followers: null },
      metrics: { observed_at: observation.at, method: 'public_web', ...observation.metrics, reposts: null, quotes: null, saves: null }, discovery: { scope: 'seed', ...item!.discovery },
      kafka: { topic: `raw-${item!.source}`, partition: 0, offset: 1200 + index } })).reverse();
    return { document, item: { id: item!.id, source: item!.source, external_id: item!.id, content_type: 'post', canonical_url: item!.url, published_at: item!.published_at, author_external_id: null,
      first_seen_at: item!.observations[0]?.at ?? item!.collected_at, last_seen_at: item!.collected_at, observation_count: item!.observations.length, latest_observation_id: document.observation_id }, observations };
  },
};

/** Preprocessing version of the newest run, else the highest stored version; documents of older versions are superseded. */
export function currentVersion(summary: PipelineSummary | undefined): string | undefined {
  return summary?.latest_run?.preprocessing_version ?? summary?.documents.map(v => v.version).sort().at(-1);
}

/** Select the live API in hybrid mode and synthetic data in demo mode; failures never fall back. */
export function pipelineApi(mode: DataMode): PipelineApi { return mode === 'demo' ? demo : live; }
