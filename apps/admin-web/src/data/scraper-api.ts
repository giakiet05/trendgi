import { v7 as uuid } from 'uuid';
import { ApiError, queryString, request, requestPage } from './client';
import { demoSnapshot, updateDemo } from './demo-store';
import { isActiveRun, type QueueSettings, type QueueStatus, type RunControlAction, sources, type DataMode, type Keyword, type KeywordInput, type Page, type RunDay, type ScraperConfig, type ScraperRun, type ScraperSummary, type Seed, type SeedInput, type Source } from './contracts';
import { invalid, normalizeKeyword, validateSeed } from '../lib/validation';
import { configFingerprint } from '../lib/scraper-config';
import type { RuntimeConfig, RunTargetScope, Schedule, Topic } from './contracts';

export type ListQuery = Record<string, string | number | undefined>;
/** ScraperApi keeps live HTTP and synthetic mutations behind the same UI boundary. */
export interface ScraperApi {
  summaries(signal?: AbortSignal): Promise<ScraperSummary[]>;
  config(source: Source, signal?: AbortSignal): Promise<ScraperConfig>;
  runtimeConfig(source: Source, signal?: AbortSignal): Promise<RuntimeConfig>;
  saveConfig(config: ScraperConfig): Promise<ScraperConfig>;
  /** Save only the schedule at `revision`, keeping the stored parameters and enabled state (plan v0.9 section 3.8). */
  saveSchedule(source: Source, revision: number, schedule: Schedule): Promise<ScraperConfig>;
  /** Let the crawl queue start batches of a stopped source again. */
  resumeQueue(source: Source): Promise<void>;
  /** The numbers the crawl queue works with for one source. */
  queueSettings(source: Source, signal?: AbortSignal): Promise<QueueSettings>;
  /** Replace the changed numbers at `revision`; keys left out return to their defaults. */
  saveQueueSettings(source: Source, revision: number, values: Record<string, number>): Promise<QueueSettings>;
  seeds(source: Source, query: ListQuery, signal?: AbortSignal): Promise<Page<Seed>>;
  saveSeed(source: Source, input: SeedInput, id?: string): Promise<Seed>;
  /** Permanently delete a seed; later runs stop collecting it. */
  deleteSeed(source: Source, id: string): Promise<void>;
  keywords(source: Source, query: ListQuery, signal?: AbortSignal): Promise<Page<Keyword>>;
  saveKeyword(source: Source, input: KeywordInput, id?: string): Promise<Keyword>;
  /** Move a keyword into the archive, stopping collection until restored or deleted. */
  archiveKeyword(source: Source, id: string): Promise<Keyword>;
  /** Reactivate an archived keyword and reset its TTL from now. */
  restoreKeyword(source: Source, id: string): Promise<Keyword>;
  /** Permanently delete a keyword; it is no longer searched or listed. */
  deleteKeyword(source: Source, id: string): Promise<void>;
  runs(query: ListQuery, signal?: AbortSignal): Promise<Page<ScraperRun>>;
  /** Runs summed by local day and source, newest day first; takes the filters of `runs`. */
  runDays(query: ListQuery, signal?: AbortSignal): Promise<Page<RunDay>>;
  run(id: string, signal?: AbortSignal): Promise<ScraperRun>;
  control(id: string, action: RunControlAction, revision: number): Promise<ScraperRun>;
  start(source: Source, key: string, scope?: RunTargetScope): Promise<ScraperRun>;
}

/** Read one canonical success envelope without exposing transport data to pages. */
async function resource<T>(path: string, init?: RequestInit): Promise<T> { return (await request<T>(path, init)).data; }
const root = '/api/v1/admin/scrapers';
const live: ScraperApi = {
  summaries: signal => resource(root, { signal }),
  config: (source, signal) => resource(`${root}/${source}/config`, { signal }),
  runtimeConfig: (source, signal) => resource(`${root}/${source}/runtime-config`, { signal }),
  saveConfig: config => resource(`${root}/${config.source}/config`, { method: 'PUT', body: JSON.stringify({ expected_revision: config.revision, is_enabled: config.is_enabled, schedule: config.schedule, runtime_overrides: config.runtime_overrides }) }),
  saveSchedule: (source, revision, schedule) => resource(`${root}/${source}/schedule`, { method: 'PUT', body: JSON.stringify({ expected_revision: revision, schedule }) }),
  resumeQueue: async source => { await request(`${root}/${source}/queue/resume`, { method: 'POST' }); },
  queueSettings: (source, signal) => resource(`${root}/${source}/queue/settings`, { signal }),
  saveQueueSettings: (source, revision, values) => resource(`${root}/${source}/queue/settings`, { method: 'PUT', body: JSON.stringify({ expected_revision: revision, values }) }),
  seeds: (source, query, signal) => requestPage(`${root}/${source}/seed-channels?${queryString(query)}`, signal),
  saveSeed: (source, input, id) => resource(`${root}/${source}/seed-channels${id ? '/'+id : ''}`, { method: id ? 'PUT' : 'POST', body: JSON.stringify(input) }),
  deleteSeed: async (source, id) => { await request(`${root}/${source}/seed-channels/${encodeURIComponent(id)}`, { method: 'DELETE' }); },
  keywords: (source, query, signal) => requestPage(`${root}/${source}/keywords?${queryString(query)}`, signal),
  saveKeyword: (source, input, id) => resource(`${root}/${source}/keywords${id ? '/'+id : ''}`, { method: id ? 'PUT' : 'POST', body: JSON.stringify(input) }),
  archiveKeyword: (source, id) => resource(`${root}/${source}/keywords/${encodeURIComponent(id)}/archive`, { method: 'POST' }),
  restoreKeyword: (source, id) => resource(`${root}/${source}/keywords/${encodeURIComponent(id)}/restore`, { method: 'POST' }),
  deleteKeyword: async (source, id) => { await request(`${root}/${source}/keywords/${encodeURIComponent(id)}`, { method: 'DELETE' }); },
  runs: (query, signal) => requestPage(`${root}/runs?${queryString(query)}`, signal),
  runDays: (query, signal) => requestPage(`${root}/runs/daily?${queryString(query)}`, signal),
  run: (id, signal) => resource(`${root}/runs/${id}`, { signal }),
  control: (id, action, revision) => resource(`${root}/runs/${id}/${action}`, { method: 'POST', body: JSON.stringify({expected_control_revision:revision}) }),
  start: (source, key, scope = 'ALL') => resource(`${root}/${source}/runs${scope === 'ALL' ? '' : scope === 'SEEDS' ? '/seeds' : '/keywords'}`, { method: 'POST', headers: { 'Idempotency-Key': key } }),
};

/** Return a stable filtered page; synthetic lists implement only supported queries. */
export function demoPage<T extends { id: string }>(items: T[], query: ListQuery, defaultSort: string): Page<T> {
  const sortRaw = String(query.sort || defaultSort);
  const sort = sortRaw.replace(/^-/, '');
  const direction = sortRaw.startsWith('-') ? -1 : 1;
  const sorted = [...items].sort((a, b) => {
    const av = String((a as Record<string, unknown>)[sort] ?? ''), bv = String((b as Record<string, unknown>)[sort] ?? '');
    return av.localeCompare(bv, 'vi') * direction || a.id.localeCompare(b.id);
  });
  const number = Math.max(1, Number(query['page[number]']) || 1), size = Math.max(1, Math.min(100, Number(query['page[size]']) || 10));
  return { items: sorted.slice((number - 1)*size, number*size), page: { number, size, total_items: items.length, total_pages: Math.ceil(items.length/size) } };
}

/** Require a synthetic resource while matching the real API's stable error codes. */
function found<T>(value: T | undefined, code: string): T { if (value === undefined) throw new ApiError(code, 'Record not found.'); return structuredClone(value); }

/**
 * Display name of a demo topic: the user's override, else the LLM name, else the keyword name.
 *
 * @param topics Demo topics.
 * @param id Topic ID.
 * @returns The name, or null when the topic does not exist.
 */
function demoTopicName(topics: Topic[], id: string): string | null {
  const topic = topics.find(t => t.id === id);
  return topic ? topic.name_override || topic.name : null;
}

/** Whether a demo seed passes the crawl filter of the seed list. */
function matchesCrawl(seed: Seed, filter: string | number | undefined): boolean {
  const crawl = seed.crawl;
  if (!filter) return true;
  return filter === 'FAILING' ? (crawl?.consecutive_failures ?? 0) > 0 : filter === 'DORMANT' ? Boolean(crawl?.dormant) : Boolean(crawl?.last_success_at && !crawl.latest_published_at);
}

/** Local calendar day (`YYYY-MM-DD`, UTC+7) of an instant, as the server groups runs. */
function localDay(value: string): string { return new Date(Date.parse(value) + 7 * 3_600_000).toISOString().slice(0, 10); }

/** Demo runs matching the filters of the run list. */
function demoRuns(query: ListQuery): ScraperRun[] {
  return demoSnapshot().runs.filter(r => (!query['filter[source]'] || r.source === query['filter[source]']) && (!query['filter[status]'] || String(query['filter[status]']).split(',').includes(r.status))
    && (!query['filter[trigger]'] || r.trigger === query['filter[trigger]']) && (!query['filter[day]'] || localDay(r.requested_at) === query['filter[day]']));
}

/** Sum demo runs by local day and source like the server. */
function demoRunDays(runs: ScraperRun[]): (RunDay & { id: string })[] {
  const days = new Map<string, RunDay & { id: string }>();
  for (const run of runs) {
    const day = localDay(run.requested_at), id = `${day}:${run.source}`;
    const sum = days.get(id) ?? { id, day, source: run.source, runs: 0, active: 0, completed: 0, failed: 0, cancelled: 0, unknown: 0, manual: 0, scheduled: 0, queued: 0, targets_requested: 0, targets_failed: 0, targets_not_attempted: 0, items_published: 0, last_requested_at: run.requested_at, duration_ms: 0 };
    sum.runs++;
    sum[run.trigger === 'QUEUE' ? 'queued' : run.trigger === 'MANUAL' ? 'manual' : 'scheduled']++;
    if (isActiveRun(run.status)) sum.active++;
    else sum[run.status.toLowerCase() as 'completed' | 'failed' | 'cancelled' | 'unknown']++;
    sum.targets_requested += run.counts.targets_requested; sum.targets_failed += run.counts.targets_failed; sum.targets_not_attempted += run.counts.targets_not_attempted ?? 0;
    sum.items_published += run.counts.items_published;
    if (run.requested_at > sum.last_requested_at) sum.last_requested_at = run.requested_at;
    if (run.started_at && run.finished_at) sum.duration_ms += Math.max(0, Date.parse(run.finished_at) - Date.parse(run.started_at) - (run.paused_duration_ms ?? 0));
    days.set(id, sum);
  }
  return [...days.values()];
}

/** Queue status of a demo source switched to continuous crawling; null while it runs on its schedule. */
function demoQueue(source: Source): QueueStatus | null {
  const state = demoSnapshot(), config = state.configs.find(c => c.source === source);
  if (config?.schedule.mode !== 'QUEUE') return null;
  const count = (items: { source: Source; is_active: boolean }[]) => ({ active: items.filter(item => item.source === source && item.is_active).length, due: 0, crawled_last_day: 0, failing: 0 });
  return { state: config.is_enabled && config.schedule.is_enabled ? 'IDLE' : 'OFF', waiting_for: null, paused_until: null, stopped_at: null, stop_reason: null, next_batch_at: null, seeds: count(state.seeds), keywords: count(state.keywords), target_delay_seconds: null };
}

/** A few queue numbers of a demo source; the live server sends the full list. */
function demoQueueDefaults(source: Source): QueueSettings['settings'] {
  const rest = source === 'facebook' || source === 'youtube' ? 15 : 5;
  return [
    { key: 'batch_size', group: 'BATCH', unit: 'COUNT', min: 1, max: 100, default: 25, value: 25 },
    { key: 'targets_per_day', group: 'BATCH', unit: 'COUNT', min: 0, max: 20000, default: 0, value: 0 },
    { key: 'normal_interval_hours', group: 'SEEDS', unit: 'HOURS', min: 1, max: 720, default: 24, value: 24 },
    { key: 'keyword_interval_hours', group: 'KEYWORDS', unit: 'HOURS', min: 1, max: 720, default: 6, value: 6 },
    { key: 'blocked_pause_minutes', group: 'FAILURES', unit: 'MINUTES', min: 1, max: 10080, default: rest, value: rest },
  ];
}
/** Queue settings saved in demo mode; they last until the page reloads. */
const demoQueueSettings = new Map<Source, QueueSettings>();

const demo: ScraperApi = {
  runtimeConfig: async source => {
    const defaults:Record<string,number|boolean>=source==='news'?{request_timeout_seconds:20,worker_count:8,item_limit_per_feed:0}:{seed_item_limit:100,keyword_item_limit:100,seed_timeout_seconds:180,keyword_timeout_seconds:300,poll_timeout_seconds:3600,download_images:true};
    if(source==='tiktok'||source==='youtube')defaults.fetch_transcript=true;
    if(source==='youtube'){defaults.fetch_comments=false;defaults.comments_per_target=10;defaults.comments_per_post=20;}
    if(source==='tiktok')defaults.captcha_reload_rounds=1;
    if(source==='tiktok'||source==='facebook'){defaults.target_delay_min_seconds=10;defaults.target_delay_max_seconds=source==='tiktok'?30:25;}
    else if(source!=='news'){defaults.target_delay_seconds=source==='threads'?4:1;if(source==='youtube')defaults.request_timeout_seconds=30;}
    return {source,observed_at:new Date().toISOString(),defaults};
  },
  summaries: async () => sources.map(source => {
    const state = demoSnapshot(), config = state.configs.find(c => c.source === source);
    return { source, is_configured: !!config, is_enabled: config?.is_enabled ?? null, schedule: config?.schedule ?? null, revision: config?.revision ?? null, service_status: source === 'tiktok' ? 'NOT_READY' : 'READY', last_run: state.runs.filter(r => r.source === source).sort((a,b) => b.requested_at.localeCompare(a.requested_at))[0] || null, queue: demoQueue(source) };
  }),
  // The demo queue never stops, so there is nothing to resume.
  resumeQueue: async () => {},
  queueSettings: async source => structuredClone(demoQueueSettings.get(source) ?? { source, revision: 0, updated_at: null, settings: demoQueueDefaults(source) }),
  saveQueueSettings: async (source, revision, values) => {
    if ((demoQueueSettings.get(source)?.revision ?? 0) !== revision) throw new ApiError('CONFIG_REVISION_CONFLICT', 'The configuration changed. Load the latest revision to compare.');
    const next: QueueSettings = { source, revision: revision + 1, updated_at: new Date().toISOString(), settings: demoQueueDefaults(source).map(setting => ({ ...setting, value: values[setting.key] ?? setting.default })) };
    demoQueueSettings.set(source, next);
    return structuredClone(next);
  },
  config: async source => found(demoSnapshot().configs.find(c => c.source === source), 'SCRAPER_NOT_FOUND'),
  saveConfig: async input => {
    const current=found(demoSnapshot().configs.find(c=>c.source===input.source),'SCRAPER_NOT_FOUND');
    if(current.revision!==input.revision)throw new ApiError('CONFIG_REVISION_CONFLICT','The configuration changed. Load the latest revision to compare.');
    if(input.source==='news'&&input.schedule.mode==='QUEUE')invalid('schedule.mode','News reads feeds on its schedule; use SCHEDULE');
    if(input.source==='news'&&input.schedule.target_scope==='KEYWORDS')invalid('schedule.target_scope','News has no keyword targets; use ALL or SEEDS');
    if(configFingerprint(current)===configFingerprint(input))return current;
    let result = input;
    updateDemo(state => { const current = found(state.configs.find(c => c.source === input.source), 'SCRAPER_NOT_FOUND'); if (current.revision !== input.revision) throw new ApiError('CONFIG_REVISION_CONFLICT', 'The configuration changed. Load the latest revision to compare.'); result = { ...structuredClone(input), revision: input.revision + 1, updated_at: new Date().toISOString() }; state.configs = state.configs.map(c => c.source === input.source ? result : c); });
    return result;
  },
  saveSchedule: async (source, revision, schedule) => {
    if (source === 'news' && schedule.target_scope === 'KEYWORDS') invalid('schedule.target_scope', 'News has no keyword targets; use ALL or SEEDS');
    let result: ScraperConfig | undefined;
    updateDemo(state => {
      const current = found(state.configs.find(c => c.source === source), 'SCRAPER_NOT_FOUND');
      if (current.revision !== revision) throw new ApiError('CONFIG_REVISION_CONFLICT', 'The configuration changed. Load the latest revision to compare.');
      result = { ...current, schedule: structuredClone(schedule), revision: revision + 1, updated_at: new Date().toISOString() };
      state.configs = state.configs.map(c => c.source === source ? result! : c);
    });
    return result!;
  },
  seeds: async (source, query) => demoPage(demoSnapshot().seeds.filter(s => s.source === source && (query['filter[is_active]'] === undefined || String(s.is_active) === query['filter[is_active]']) && matchesCrawl(s, query['filter[crawl]'])), query, 'display_name'),
  saveSeed: async (source, raw, id) => {
    const input = validateSeed(source, raw), now = new Date().toISOString();
    let result: Seed;
    updateDemo(state => {
      const previous = id ? found(state.seeds.find(s => s.source === source && s.id === id), 'SEED_CHANNEL_NOT_FOUND') : undefined;
      if (state.seeds.some(s => s.source === source && s.target_key === input.target_key && s.id !== id)) throw new ApiError('DUPLICATE_SEED_CHANNEL', 'This target already exists for the source.');
      result = { ...input, id: id || uuid(), source, created_at: previous?.created_at || now, updated_at: now };
      state.seeds = [...state.seeds.filter(s => s.id !== id), result];
    });
    return result!;
  },
  deleteSeed: async (source, id) => {
    updateDemo(state => {
      found(state.seeds.find(s => s.source === source && s.id === id), 'SEED_CHANNEL_NOT_FOUND');
      state.seeds = state.seeds.filter(s => s.id !== id);
    });
  },
  deleteKeyword: async (source, id) => {
    if (source === 'news') throw new ApiError('SOURCE_CAPABILITY_UNSUPPORTED', 'News does not support keywords.');
    updateDemo(state => {
      found(state.keywords.find(k => k.source === source && k.id === id), 'KEYWORD_NOT_FOUND');
      state.keywords = state.keywords.filter(k => k.id !== id);
    });
  },
  keywords: async (source, query) => {
    if (source === 'news') throw new ApiError('SOURCE_CAPABILITY_UNSUPPORTED', 'News does not support keywords.');
    const state = demoSnapshot();
    // Like the server, keywords stored without a topic name show the topic's current name.
    const named = state.keywords.map(k => k.origin.topic_id && !k.origin.topic_name ? { ...k, origin: { ...k.origin, topic_name: demoTopicName(state.topics, k.origin.topic_id) } } : k);
    return demoPage(named.filter(k =>
      k.source === source &&
      (query['filter[is_active]'] === undefined || String(k.is_active) === query['filter[is_active]']) &&
      (!query['filter[origin]'] || k.origin.type === query['filter[origin]']) &&
      (!query['filter[topic_id]'] || k.origin.topic_id === query['filter[topic_id]']) &&
      (query['filter[archived]'] === undefined || String(Boolean(k.archived_at)) === query['filter[archived]']),
    ), query, 'query');
  },
  saveKeyword: async (source, raw, id) => {
    if (source === 'news') throw new ApiError('SOURCE_CAPABILITY_UNSUPPORTED', 'News does not support keywords.');
    const input = { ...raw, query: normalizeKeyword(raw.query) }, now = new Date().toISOString();
    let result: Keyword;
    updateDemo(state => {
      const previous = id ? found(state.keywords.find(k => k.id === id && k.source === source), 'KEYWORD_NOT_FOUND') : undefined;
      if (state.keywords.some(k => k.source === source && k.query === input.query && k.id !== id)) throw new ApiError('DUPLICATE_KEYWORD', 'This keyword already exists for the source.');
      result = {
        ...previous, ...input, source, id: id || uuid(),
        created_at: previous?.created_at || now, updated_at: now,
        activated_at: input.is_active && !previous?.is_active ? now : previous?.activated_at ?? (input.is_active ? now : null),
        archived_at: input.is_active ? null : previous?.archived_at ?? null,
        origin: previous?.origin || { type: 'USER', topic_id: null },
      };
      state.keywords = [...state.keywords.filter(k => k.id !== id), result];
    });
    return result!;
  },
  archiveKeyword: async (source, id) => {
    if (source === 'news') throw new ApiError('SOURCE_CAPABILITY_UNSUPPORTED', 'News does not support keywords.');
    const now = new Date().toISOString();
    let result: Keyword;
    updateDemo(state => {
      const current = found(state.keywords.find(k => k.id === id && k.source === source), 'KEYWORD_NOT_FOUND');
      result = { ...current, is_active: false, archived_at: now, disabled_at: now, disabled_reason: 'ARCHIVED', flagged_reason: null, updated_at: now };
      state.keywords = state.keywords.map(k => k.id === id ? result : k);
    });
    return result!;
  },
  restoreKeyword: async (source, id) => {
    if (source === 'news') throw new ApiError('SOURCE_CAPABILITY_UNSUPPORTED', 'News does not support keywords.');
    const now = new Date().toISOString();
    let result: Keyword;
    updateDemo(state => {
      const current = found(state.keywords.find(k => k.id === id && k.source === source), 'KEYWORD_NOT_FOUND');
      const expiredUser = current.origin.type === 'USER' && current.expires_at && Date.parse(current.expires_at) <= Date.now();
      result = {
        ...current, is_active: true, activated_at: now, archived_at: null, disabled_at: null, disabled_reason: null,
        flagged_reason: null, empty_crawls: 0, expires_at: expiredUser ? null : current.expires_at ?? null, updated_at: now,
      };
      state.keywords = state.keywords.map(k => k.id === id ? result : k);
    });
    return result!;
  },
  runs: async query => demoPage(demoRuns(query), query, '-requested_at'),
  runDays: async query => demoPage(demoRunDays(demoRuns(query)), { ...query, sort: '-day' }, '-day'),
  run: async id => found(demoSnapshot().runs.find(r => r.id === id), 'SCRAPER_RUN_NOT_FOUND'),
  control: async (id, action, revision) => {
    let result: ScraperRun;
    updateDemo(state => {
      const run = found(state.runs.find(r => r.id === id), 'SCRAPER_RUN_NOT_FOUND');
      const current = run.control_revision || 0;
      if (current === revision + 1 && run.control_action === action) { result = structuredClone(run); return; }
      const allowed = action === 'pause' ? run.status === 'RUNNING' : action === 'resume' ? run.status === 'PAUSED' : isActiveRun(run.status) && run.status !== 'CANCEL_REQUESTED';
      if (current !== revision || !allowed) throw new ApiError('SCRAPER_CONTROL_CONFLICT', 'The run state or control revision changed.');
      run.control_revision = current + 1;
      run.control_action = action;
      run.acknowledged_control_revision = current + 1;
      run.control_requested_at = new Date().toISOString();
      run.status = action === 'pause' ? 'PAUSED' : action === 'resume' ? 'RUNNING' : 'CANCELLED';
      if (action === 'cancel') run.finished_at = new Date().toISOString();
      state.runs = state.runs.map(existing => existing.id === id ? run : existing);
      result = structuredClone(run);
    });
    return result!;
  },
  start: async (source, key, scope = 'ALL') => {
    const state = demoSnapshot(), existing = state.runs.find(r => r.command_id === key);
    if (existing) { if (existing.source !== source || (existing.target_scope || 'ALL') !== scope) throw new ApiError('IDEMPOTENCY_KEY_REUSED', 'This key belongs to another source.'); return structuredClone(existing); }
    if (source === 'news' && scope === 'KEYWORDS') throw new ApiError('SOURCE_CAPABILITY_UNSUPPORTED', 'News does not support keywords.');
    const cfg = found(state.configs.find(c => c.source === source), 'SCRAPER_NOT_FOUND');
    if (!cfg.is_enabled) throw new ApiError('SCRAPER_DISABLED', 'This scraper is disabled.');
    if (state.runs.some(r => r.source === source && isActiveRun(r.status))) throw new ApiError('SCRAPER_RUN_ALREADY_ACTIVE', 'This source already has an active run.');
    const count = (scope === 'KEYWORDS' ? 0 : state.seeds.filter(s => s.source === source && s.is_active).length) + (scope === 'SEEDS' || source === 'news' ? 0 : state.keywords.filter(k => k.source === source && k.is_active).length);
    if (!count) throw new ApiError('NO_ACTIVE_TARGETS', 'There are no active targets.');
    const run: ScraperRun = { id: uuid(), command_id: key, scraper_poll_id: uuid(), source, target_scope: scope, trigger: 'MANUAL', status: 'QUEUED', health_status: null, config_revision: cfg.revision, requested_at: new Date().toISOString(), started_at: null, finished_at: null, counts: { targets_requested: count, targets_failed: 0, items_published: 0 }, error: null };
    updateDemo(s => { s.runs.unshift(run); });
    return run;
  },
};

/** Select an explicit provider; live failures never fall back to synthetic records. */
export function scraperApi(mode: DataMode): ScraperApi { return mode === 'demo' ? demo : live; }
