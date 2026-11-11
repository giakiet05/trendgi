/** The four canonical ingestion sources shared with the server contract. */
export type Source = 'threads' | 'tiktok' | 'youtube' | 'news';
export const sources: Source[] = ['threads', 'tiktok', 'youtube', 'news'];
export const sourceNames: Record<Source, string> = { threads: 'Threads', tiktok: 'TikTok', youtube: 'YouTube', news: 'News / RSS' };
export type DataMode = 'hybrid' | 'demo';
export type RunTargetScope = 'ALL' | 'SEEDS' | 'KEYWORDS';
export const runScopeNames: Record<RunTargetScope, string> = { ALL: 'Seeds + keywords', SEEDS: 'Seeds only', KEYWORDS: 'Keywords only' };
export type RunStatus = 'QUEUED' | 'RUNNING' | 'PAUSE_REQUESTED' | 'PAUSED' | 'RESUME_REQUESTED' | 'CANCEL_REQUESTED' | 'CANCELLED' | 'COMPLETED' | 'FAILED' | 'UNKNOWN';
export type Health = 'HEALTHY' | 'DEGRADED' | 'DOWN';
export type TrendStatus = 'CANDIDATE' | 'RISING' | 'PEAKED' | 'FALLING' | 'ENDED' | 'DISMISSED' | 'ARCHIVED';
export type TopicStatus = 'INSUFFICIENT_DATA' | 'LOW_POTENTIAL' | 'STABLE_TOPIC' | 'POTENTIAL_TOPIC';

/** Public schedule uses local wall-clock time; timestamps elsewhere remain UTC. */
export interface Schedule { is_enabled: boolean; timezone: string; anchor_time: string; interval_minutes: number }
export type RuntimeValues = Record<string, number | boolean>;
export interface ScraperConfig { source: Source; is_enabled: boolean; schedule: Schedule; runtime_overrides: RuntimeValues | null; revision: number; created_at: string; updated_at: string }
/** Safe startup defaults observed through the backend, not an active run snapshot. */
export interface RuntimeConfig { source: Source; defaults: RuntimeValues; observed_at: string }
export interface RunCounts { media_discovered?: number | null; media_stored?: number | null; media_failed?: number | null; media_bytes_stored?: number | null; items_media_incomplete?: number | null; targets_requested: number; targets_failed: number; items_published: number }
export interface ScraperRun { control_revision?: number; control_action?: string; acknowledged_control_revision?: number; control_requested_at?: string | null; target_scope?: RunTargetScope; id: string; command_id: string; scraper_poll_id: string | null; source: Source; trigger: 'MANUAL' | 'SCHEDULED'; status: RunStatus; health_status: Health | null; config_revision: number; requested_at: string; started_at: string | null; finished_at: string | null; counts: RunCounts; error: { code: string; message: string } | null }
export interface ScraperSummary { source: Source; is_configured: boolean; is_enabled: boolean | null; schedule: Schedule | null; revision: number | null; service_status: 'READY' | 'NOT_READY' | 'UNREACHABLE'; last_run: ScraperRun | null }
export interface ChannelConfig { group?: string; publisher_id?: string; rss_index_url?: string | null; feed_urls?: string[]; default_timezone?: string | null; feed_path_prefixes?: string[] }
export interface Seed { id: string; source: Source; target_key: string; display_name: string; is_active: boolean; channel_config: ChannelConfig | null; created_at: string; updated_at: string }
export interface Keyword { id: string; source: Source; query: string; is_active: boolean; origin: { type: 'USER' | 'TOPIC'; topic_id: string | null }; created_at: string; updated_at: string }
export type SeedInput = Pick<Seed, 'target_key' | 'display_name' | 'is_active' | 'channel_config'>;
export type KeywordInput = Pick<Keyword, 'query' | 'is_active'>;
export interface PageMeta { number: number; size: number; total_items: number; total_pages: number }
export interface Page<T> { items: T[]; page: PageMeta }
export interface ApiEnvelope<T> { success: true; data: T; meta: { request_id?: string; page?: PageMeta } }
export interface ApiFailure { success: false; error: { code: string; message: string; details?: { field: string; message: string }[]; request_id?: string } }

/** Analytical read models are UI contracts, not a proposed backend wire schema. */
export interface Metrics { views: number | null; likes: number | null; comments: number | null; shares: number | null }
export interface Item { id: string; source: Source; title: string | null; text: string | null; url: string; author: string; published_at: string | null; collected_at: string; topic_id: string | null; observations: { at: string; metrics: Metrics }[]; discovery: { method: string; target: string | null; query: string | null }; language: string | null }
export interface TopicObservation { id: string; at: string; status: TopicStatus; enough_data: 'TRUE' | 'FALSE' | 'UNKNOWN'; direction: 'INCREASING' | 'STABLE' | 'FALLING' | 'UNKNOWN'; items: number; authors: number | null; platforms: number; outside_seed_ratio: number | null; reasons: string[]; coverage: string }
export interface Topic { id: string; name: string; created_at: string; observations: TopicObservation[] }
export interface TrendObservation { at: string; status: TrendStatus; score: number | null; burst: number | null; velocity: number | null; spread: number | null; items: number; sources: Partial<Record<Source, number>>; reasons: string[] }
export interface Trend { id: string; topic_id: string; title: string; status: TrendStatus; created_at: string; updated_at: string; observations: TrendObservation[]; evidence_ids: string[]; analysis: { summary: string; sentiment: { positive: number; neutral: number; negative: number }; risk: 'LOW' | 'MEDIUM' | 'HIGH'; recommendations: string[]; generated_at: string; model: string } | null }
export interface ProcessorConfig { id: string; name: string; revision: number; schedule: Schedule; filter_config: Record<string, unknown>; algorithm_config: Record<string, unknown>; updated_at: string }
export interface StepAttempt { id: string; step: string; attempt_number: number; status: 'RUNNING' | 'COMPLETED' | 'FAILED'; started_at: string; completed_at: string | null; error: string | null }
export interface ProcessingRun { id: string; processor_config_id: string; config_revision: number; config_snapshot: ProcessorConfig; batch_id: string; status: RunStatus; trigger: 'MANUAL' | 'SCHEDULED'; current_step: string | null; created_at: string; completed_at: string | null; offsets: { topic: string; partition: number; start_offset: number; last_offset: number }[]; step_attempts: StepAttempt[]; item_counts: { input: number; accepted: number; rejected: number }; output_counts: { topics: number; trends: number } | null; error: string | null }
export interface DemoState { version: 1; configs: ScraperConfig[]; seeds: Seed[]; keywords: Keyword[]; runs: ScraperRun[]; topics: Topic[]; trends: Trend[]; items: Item[]; processorConfigs: ProcessorConfig[]; processingRuns: ProcessingRun[]; updated_at: string }

/** Identify executions that still occupy their source, including parked runs. */
export function isActiveRun(status: RunStatus | undefined): boolean {
  return status !== undefined && ['QUEUED', 'RUNNING', 'PAUSE_REQUESTED', 'PAUSED', 'RESUME_REQUESTED', 'CANCEL_REQUESTED'].includes(status);
}
export type RunControlAction = 'pause' | 'resume' | 'cancel';
