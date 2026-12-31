import type { WorkedTime } from '../lib/format';

/** The canonical ingestion sources shared with the server contract. */
export type Source = 'threads' | 'tiktok' | 'youtube' | 'news' | 'facebook';
export const sources: Source[] = ['threads', 'tiktok', 'youtube', 'news', 'facebook'];
export const sourceNames: Record<Source, string> = { threads: 'Threads', tiktok: 'TikTok', youtube: 'YouTube', news: 'News', facebook: 'Facebook' };
export type DataMode = 'hybrid' | 'demo';
export type RunTargetScope = 'ALL' | 'SEEDS' | 'KEYWORDS';
export const runScopeNames: Record<RunTargetScope, string> = { ALL: 'Seeds + keywords', SEEDS: 'Seeds only', KEYWORDS: 'Keywords only' };
export type RunStatus = 'QUEUED' | 'RUNNING' | 'PAUSE_REQUESTED' | 'PAUSED' | 'RESUME_REQUESTED' | 'CANCEL_REQUESTED' | 'CANCELLED' | 'COMPLETED' | 'FAILED' | 'UNKNOWN';
export type Health = 'HEALTHY' | 'DEGRADED' | 'DOWN';
/** A trend is one hot spell of a topic (ADR-0056): open while EMERGING (its first runs), RISING or FALLING; DISMISSED only by a user. */
export type TrendStatus = 'EMERGING' | 'RISING' | 'FALLING' | 'ENDED' | 'DISMISSED';

/** Public schedule uses local wall-clock time; timestamps elsewhere remain UTC. */
/** Scraper schedule; `target_scope` picks the target groups each scheduled run polls (missing = ALL, as older servers send). */
/** What starts a source's automatic runs: the crawl queue, or the schedule's daily times. */
export type ScheduleMode = 'QUEUE' | 'SCHEDULE';
/** `mode` is null until an admin chooses one; the server default then applies. */
export interface Schedule { mode?: ScheduleMode | null; is_enabled: boolean; timezone: string; anchor_time: string; interval_minutes: number; target_scope?: RunTargetScope }
export type RuntimeValues = Record<string, number | boolean>;
export interface ScraperConfig { source: Source; is_enabled: boolean; schedule: Schedule; runtime_overrides: RuntimeValues | null; revision: number; created_at: string; updated_at: string }
/** Safe startup defaults observed through the backend, not an active run snapshot. */
export interface RuntimeConfig { source: Source; defaults: RuntimeValues; observed_at: string }
export interface RunCounts { media_discovered?: number | null; media_stored?: number | null; media_failed?: number | null; media_bytes_stored?: number | null; items_media_incomplete?: number | null; targets_requested: number; targets_failed: number; targets_not_attempted?: number; rate_limit_pauses?: number; items_published: number }
/** What started a scraper run: a person, a fixed time of the schedule, or a crawl queue batch. */
export type RunTrigger = 'MANUAL' | 'SCHEDULED' | 'QUEUE';
/** Display names of run triggers, matching the crawl mode names. */
export const runTriggerNames: Record<RunTrigger, string> = { MANUAL: 'Manual', SCHEDULED: 'Fixed times', QUEUE: 'Continuous crawling' };
export interface ScraperRun { control_revision?: number; control_action?: string; acknowledged_control_revision?: number; control_requested_at?: string | null; target_scope?: RunTargetScope; id: string; command_id: string; scraper_poll_id: string | null; source: Source; trigger: RunTrigger; scheduled_for?: string | null; status: RunStatus; health_status: Health | null; config_revision: number; requested_at: string; started_at: string | null; finished_at: string | null; paused_at?: string | null; paused_duration_ms?: number; counts: RunCounts; error: { code: string; message: string } | null; options?: RuntimeValues | null; targets?: { seeds: number; keywords: number } }
/** Runs of one source requested on one local calendar day (`YYYY-MM-DD`, UTC+7), summed by the server. */
export interface RunDay { day: string; source: Source; runs: number; active: number; completed: number; failed: number; cancelled: number; unknown: number; manual: number; scheduled: number; queued: number; targets_requested: number; targets_failed: number; targets_not_attempted: number; items_published: number; last_requested_at: string; duration_ms: number }
/** Active targets of one kind in the crawl queue. */
export interface QueueTargetCounts { active: number; due: number; crawled_last_day: number; failing: number }
/** What the crawl queue is doing with one source (ADR-0057). */
export interface QueueStatus { state: 'OFF' | 'STOPPED' | 'PAUSED' | 'RUNNING' | 'WAITING' | 'IDLE'; waiting_for: Source | null; paused_until: string | null; stopped_at: string | null; stop_reason: string | null; next_batch_at: string | null; seeds: QueueTargetCounts; keywords: QueueTargetCounts; target_delay_seconds: number | null; keywords_paused_until?: string | null; search_budget?: { used: number; limit: number; reset_at: string | null } | null }
/** `queue` is null for sources that run on their schedule; for queued sources `next_run_at` is the next batch. */
/** One number of the crawl queue in its unit, with its default and limits. */
export interface QueueSetting { key: string; group: 'BATCH' | 'SEEDS' | 'KEYWORDS' | 'FAILURES' | 'PACE'; unit: 'SECONDS' | 'MINUTES' | 'HOURS' | 'DAYS' | 'COUNT' | 'NUMBER'; min: number; max: number; default: number; value: number }
/** The queue settings of one source; `revision` is 0 until the first save. */
export interface QueueSettings { source: Source; revision: number; updated_at: string | null; settings: QueueSetting[] }
export interface ScraperSummary { source: Source; is_configured: boolean; is_enabled: boolean | null; schedule: Schedule | null; revision: number | null; service_status: 'READY' | 'NOT_READY' | 'UNREACHABLE'; last_run: ScraperRun | null; next_run_at?: string | null; queue?: QueueStatus | null }
export interface ChannelConfig { group?: string; publisher_id?: string; rss_index_url?: string | null; feed_urls?: string[]; default_timezone?: string | null; feed_path_prefixes?: string[] }
/** What the crawl queue remembers about one seed. */
export interface SeedCrawl { last_attempt_at: string | null; last_success_at: string | null; next_due_at: string; interval_hours: number; posts_per_day: number | null; latest_published_at: string | null; consecutive_failures: number; last_error: string | null; dormant: boolean }
/** Seeds selected by their crawls: the last one failed, no post was ever seen, or none for two weeks. */
export type SeedCrawlFilter = 'FAILING' | 'SILENT' | 'DORMANT';
export interface Seed { crawl?: SeedCrawl | null; id: string; source: Source; target_key: string; display_name: string; url?: string; is_active: boolean; channel_config: ChannelConfig | null; created_at: string; updated_at: string }
/** Why the expiry sweep or an admin stopped or flagged a keyword (ADR-0033, plan v0.9 3.13). */
export type KeywordStopReason = 'TTL' | 'TOPIC_INACTIVE' | 'EMPTY_CRAWLS' | 'REPLACED' | 'MANUAL' | 'ARCHIVED';
/** Who supplied a keyword; `topic_name` is the topic's name at approval, or its current name for keywords approved before v0.9. */
export interface KeywordOrigin { type: 'USER' | 'TOPIC'; topic_id: string | null; topic_name?: string | null }
export interface Keyword { id: string; source: Source; query: string; is_active: boolean; origin: KeywordOrigin; created_at: string; updated_at: string; activated_at?: string | null; expires_at?: string | null; archived_at?: string | null; disabled_at?: string | null; disabled_reason?: KeywordStopReason | null; flagged_reason?: KeywordStopReason | null; last_hit_at?: string | null; empty_crawls?: number; items_into_topic?: number }
export type SeedInput = Pick<Seed, 'target_key' | 'display_name' | 'url' | 'is_active' | 'channel_config'>;
export type KeywordInput = Pick<Keyword, 'query' | 'is_active'> & { expires_at?: string | null };
/** Sources that accept keyword searches (News crawls feeds only). */
export type KeywordSource = Exclude<Source, 'news'>;
export const keywordSources: KeywordSource[] = ['threads', 'tiktok', 'youtube', 'facebook'];
export type ProposalStatus = 'PENDING' | 'APPROVED' | 'REJECTED' | 'EXPIRED';
/** A search query the Processor proposed from a coherent event topic (`/api/v1/admin/keyword-proposals`); admins approve, reject or restore it. */
export interface KeywordProposal { id: string; topic_id: string; topic_name: string; query: string; status: ProposalStatus; created_by_run_id: string; namespace?: string | null; created_at: string; restored_at?: string | null; is_renewal?: boolean; natural_items_count?: number | null; revision: number; decided_at: string | null; decided_by?: 'ADMIN' | 'LLM' | null; keywords: { source: KeywordSource; keyword_id: string; created: boolean; reactivated?: boolean }[]; expired_reason?: 'TTL' | 'TOPIC_INACTIVE' | 'SUPERSEDED' | null; review?: ProposalReview | null }
/** LLM assessment of a pending proposal in LLM_ASSISTED mode (ADR-0034). */
export interface ProposalReview { decision: 'APPROVE' | 'REJECT'; score: number | null; reason: string; flags: Partial<Record<'specific' | 'novel' | 'searchable' | 'safe', boolean>>; model: string }
export type ExpiryAction = 'NOTIFY' | 'ARCHIVE';
/** Admin-editable expiry, archive, renewal and LLM auto-approve policy (`/keyword-proposals/policy`, ADR-0033, ADR-0041). */
export interface KeywordPolicy { proposal_ttl_hours: number; expire_proposals_when_topic_inactive: boolean; keyword_ttl_hours: number; user_keyword_default_ttl_hours: number | null; keyword_after_topic_inactive_hours: number; keyword_max_empty_crawls: number; action: ExpiryAction; keyword_archive_retention_days: number; proposal_archive_retention_days: number; renewal_min_natural_items: number; max_keywords_per_topic: number; max_topic_keywords: number; sweep_enabled: boolean; auto_approve: boolean; auto_approve_min_score: number; auto_approve_sources: KeywordSource[]; /** Topic keywords in use, compared with `max_topic_keywords`. */ active_topic_keywords: number; revision: number; updated_at: string }
export type KeywordPolicyInput = Omit<KeywordPolicy, 'active_topic_keywords' | 'revision' | 'updated_at'>;
export interface PageMeta { number: number; size: number; total_items: number; total_pages: number }
export interface Page<T> { items: T[]; page: PageMeta }
export interface ApiEnvelope<T> { success: true; data: T; meta: { request_id?: string; page?: PageMeta } }
export interface ApiFailure { success: false; error: { code: string; message: string; details?: { field: string; message: string }[]; request_id?: string } }

/** Analytical read models are UI contracts, not a proposed backend wire schema. */
export interface Metrics { views: number | null; likes: number | null; comments: number | null; shares: number | null }
export interface Item { id: string; source: Source; title: string | null; text: string | null; url: string; author: string; published_at: string | null; collected_at: string; topic_id: string | null; observations: { at: string; metrics: Metrics }[]; discovery: { method: string; target: string | null; query: string | null }; language: string | null }
/** Why an unopened topic did or did not open a trend in one run; `growth` is null for topics that need none. */
export interface TrendOpening { opens: boolean; reason: 'confirmed' | 'growing' | 'few_posts' | 'few_channels' | 'few_sources' | 'not_passed' | 'not_compared' | 'not_growing'; threshold: number; growth: number | null }
/** Why a source counts as down in one run: no successful crawl, or far fewer posts than usual. */
export type OutageReason = 'NO_CRAWL' | 'LOW_VOLUME';
/** Figures of a topic in one run; `trend_id` and `trend_status` are the trend the run left open or just ended. */
export interface TopicObservation {
  id: string; at: string; posts_24h: number; previous_posts_24h: number; channels_24h: number; sources_24h: Partial<Record<Source, number>>;
  posts: number; down_sources: Partial<Record<Source, OutageReason>>;
  trend_id: string | null; trend_status: TrendStatus | null; low_streak: number | null; opening: TrendOpening | null;
}
/** Member documents published on one local day (YYYY-MM-DD, UTC+7), per source. */
export interface TopicDay { date: string; counts: Partial<Record<Source, number>> }
/** Tab key on the Topics screen: every visible topic, those the LLM confirmed as one story, or not, and hidden ones. */
export type TopicTab = 'ALL' | 'CONFIRMED' | 'UNCONFIRMED' | 'HIDDEN';
/** Subject area of a topic (plan v0.9.1 3.13, ADR-0047): seven domains plus OTHER. */
export type TopicDomain = 'NEWS' | 'DRAMA' | 'ECONOMY' | 'TECH' | 'ENTERTAINMENT' | 'SPORTS' | 'LIFESTYLE' | 'OTHER';
export interface TopicDomainOverride { value: TopicDomain; updated_at: string }
export type Sentiment = 'POSITIVE' | 'NEUTRAL' | 'NEGATIVE';
export type RiskLevel = 'LOW' | 'MEDIUM' | 'HIGH';
/** Stance towards using a topic in marketing, and towards managing public opinion about it. */
export type MarketingStance = 'RIDE' | 'CAUTIOUS' | 'AVOID';
export type SocialManagementStance = 'MONITOR' | 'WATCH' | 'INTERVENE';
/** One audience's stance, rationale and concrete actions. */
export interface AudienceGuidance<S extends string = string> { stance: S | null; rationale: string | null; actions: string[] }
/** A member post the LLM picked for readers, with the short title it wrote. */
export interface SelectedPost { item_id: string; source: Source; display_title: string }
/**
 * What the LLM last wrote about a topic. The name, identity and domain are written once and live on the topic;
 * `review_status` is PENDING until sentiment and risk have been graded, REFUSED or FAILED when the model gave none.
 */
export interface TopicAnalysis {
  summary: string | null; entities: string[]; selected_posts: SelectedPost[]; development: string | null;
  marketing: AudienceGuidance<MarketingStance> | null; social_management: AudienceGuidance<SocialManagementStance> | null;
  sentiment: Sentiment | null; risk: RiskLevel | null; risk_reason: string | null; review_status: 'PENDING' | 'OK' | 'FAILED' | 'REFUSED' | null; model: string; analyzed_at: string;
}
/** What a reader sees of one development and a user may change; `date` is YYYY-MM-DD or null. */
export interface StoryEventValue { date: string | null; text: string; major: boolean }
/** One development of a topic's story, recorded once by the analysis that first saw it; `original` holds the recorded values once a user changed them. */
export interface StoryEvent extends StoryEventValue { id: string; first_seen_run_id: string; first_seen_at: string; original: StoryEventValue | null }
/** Why a human hid a topic from the topic lists. */
export type HideReason = 'SPAM' | 'DUPLICATE' | 'OUT_OF_SCOPE' | 'OTHER';
/** A manual hide of a topic; reversible with unhide, recorded in the action history. */
export interface TopicHidden { reason: HideReason; note: string; at: string }
/** Why the review step took a topic down: it no longer held its own story, or it was merged into the topic `into`. */
export interface TopicRemoval { reason: 'OFF_MATTER' | 'DUPLICATE'; into: string | null; at: string }
/**
 * One check of the review step: MATTER asks whether the topic still holds its story, PAIR whether two topics are one, NAME the same because of their names.
 * `probabilities` are the LLM's, per answer; `other` is the other topic of a pair and `survivor` tells whether the topic asked about is the one a merge keeps, listed first in the question.
 */
export interface TopicCheck {
  id: string; kind: 'MATTER' | 'PAIR' | 'NAME'; at: string; outcome: 'KEPT' | 'REMOVED' | 'WATCH' | 'FAILED' | 'MERGED' | 'DIFFERENT' | 'UNSURE' | 'HELD'; signals: string[];
  probabilities: Record<string, number> | null; sampled: number | null; posts: number | null; similarity: number | null; shared: number | null;
  other: { id: string; name: string } | null; survivor: boolean; undone_at: string | null;
}
/** Per-platform observed engagement totals; views and interactions are null (never 0) when a platform reports none (plan v0.9.8 3.1). */
export interface SourceEngagement { posts: number; posts_with_metrics: number; views: number | null; interactions: number | null }
/** Precomputed engagement summary for a topic or trend episode (plan v0.9.8 3.1). */
export interface EngagementSummary { views_total: number | null; interactions_total: number | null; posts_total: number; posts_with_metrics: number; by_source: Partial<Record<Source, SourceEngagement>>; top_item_ids: string[] }
/** Topic lifecycle: ACTIVE seen in the last day, DORMANT up to eight days, ARCHIVED older. */
export type TopicLifecycle = 'ACTIVE' | 'DORMANT' | 'ARCHIVED';
/** Spread numbers of a topic (v0.5 round 3); shares are 0-1, null when unknown. */
export interface TopicDynamics { evaluated_at: string; window_hours: number; first_post_at: string; first_source: Source; posts: number; channels: number;
  windows: { start: string; posts: number; channels: number; new_channels: number }[]; outside_seed_share: number | null;
  source_shares: Partial<Record<Source, number>>; top_channels: { channel: string; posts: number }[]; top_channels_share: number | null; engagement_change: null }
/** One anonymized top comment sampled from a topic's evidence posts (plan v0.9.8 3.9, no author identity). */
export interface TopicComment { id: string; item_id: string; source: Source; text: string; likes: number | null; published_at: string | null; url: string }
/** One part of a large topic, such as a team in a football season. `name` and `description` never change; `summary` is null until it has enough posts, and readers do not see it before. */
/** What came of looking for the parts of a topic; null for topics looked at before this was stored. */
export type FacetsKind = 'EVENT' | 'INCIDENT' | 'UNSETTLED' | 'UNANSWERED' | 'NOT_ASKED';
export interface TopicFacet { id: string; name: string; description: string; summary: string | null; size: number; share: number; new_24h: number; last_seen_at: string | null; representative_ids: string[] }
/**
 * A story followed across runs. `subject`, `matter`, the anchor posts, the name and the domain are its identity:
 * written once and then locked. `archived` marks topics of the pipeline before ADR-0056, kept for reading only.
 */
export interface Topic {
  id: string; name: string; name_override: string | null; subject: string | null; matter: string | null; domain: TopicDomain | null; domain_override: TopicDomainOverride | null;
  confirmed: boolean; archived: boolean; created_at: string; last_seen_at: string; last_run_id?: string; stale_unanalyzed?: boolean; lifecycle_status: TopicLifecycle | null;
  size: number; sources: Partial<Record<Source, number>>; clusters: number; daily: TopicDay[]; representative_ids: string[]; sample_ids: string[]; anchor_ids: string[];
  observations: TopicObservation[]; analysis: TopicAnalysis | null; events: StoryEvent[]; deleted_events: StoryEvent[]; hidden: TopicHidden | null; removed: TopicRemoval | null; reanalyze_requested_at: string | null;
  embedding_model: string | null; engagement: EngagementSummary | null; dynamics: TopicDynamics | null; top_comments: TopicComment[];
  facets: TopicFacet[]; facets_kind: FacetsKind | null; facets_other_size: number; facets_off_topic_size: number;
}
/** Why a trend ended: the topic cooled down, a user hid it, the review step removed or merged it, or the migration to ADR-0056 closed it. */
export type TrendEndReason = 'COOLED_DOWN' | 'TOPIC_HIDDEN' | 'TOPIC_REMOVED' | 'TOPIC_MERGED' | 'ARCHIVED';
/** One hot spell of a topic. It holds figures only: the name, summary, domain, sentiment and risk are its topic's. */
export interface Trend {
  id: string; topic_id: string; name: string; summary: string | null; domain: TopicDomain | null; sentiment: Sentiment | null; risk: RiskLevel | null;
  status: TrendStatus; started_at: string; updated_at: string; observed_at: string | null; ended_at: string | null; end_reason: TrendEndReason | null;
  open_reason: 'confirmed' | 'growing' | null; open_threshold: number | null; posts_24h: number; previous_posts_24h: number; channels_24h: number;
  sources_24h: Partial<Record<Source, number>>; peak_posts: number; peak_at: string | null; low_streak: number; observations: TopicObservation[];
  dismissed_by: 'USER' | null; dismissal: TrendDismissal | null; label: TrendLabel | null;
}
/** One LLM analysis of a topic, kept after a newer one replaces it (plan v0.7 T4). */
export interface TopicAnalysisRecord { run_id: string; evaluated_at: string; reason: string; member_count: number; name: string | null; summary: string | null; domain: string | null; development: string | null; sentiment: string | null; risk: string | null; model: string | null }
/** Why a human dismissed a trend. */
export type DismissReason = 'FALSE_ALARM' | 'NOT_AN_EVENT' | 'DUPLICATE' | 'OTHER';
/** A manual dismissal of a trend; `status_before` is restored by the restore action. */
export interface TrendDismissal { reason: DismissReason; note: string; at: string; status_before: TrendStatus }
/** Ground-truth label a human gave a trend, exported for evaluation. */
export type TrendLabelValue = 'CONFIRMED' | 'FALSE_ALARM';
export interface TrendLabel { value: TrendLabelValue; note: string; at: string }
/** Subject kind of a manual action. */
export type ActionSubject = 'TOPIC' | 'TREND';
/** One manual action with the state before and after it (`GET /api/v1/admin/analytics/actions`), newest first. */
export interface ManualAction { id: string; subject: ActionSubject; subject_id: string; action: string; reason: string | null; note: string | null; before: unknown; after: unknown; at: string }
/** Pipeline runs mirror `/api/v1/admin/pipeline`: the Backend orchestrates, the Processor worker runs one step at a time. */
export type PipelineKind = 'INGEST' | 'REPROCESS' | 'EVALUATE';
export const pipelineKindNames: Record<PipelineKind, string> = { INGEST: 'Ingest', REPROCESS: 'Reprocess', EVALUATE: 'Evaluate' };
export type PipelineStage = 'PREPROCESSING' | 'PROCESSING';
/** `EVALUATE_TRENDS` and `ANALYZE_TRENDS` (ADR-0056) and `DISCOVER_TOPICS` (ADR-0013) are retired and only appear in older runs. */
export type PipelineStepName = 'SEAL_INPUT' | 'STORE_OBSERVATIONS' | 'EXTRACT_OCR' | 'BUILD_DOCUMENTS' | 'SELECT_DOCUMENTS' | 'EMBED_DOCUMENTS' | 'FILTER_OFF_QUERY'
  | 'CLUSTER_DOCUMENTS' | 'MATCH_TOPICS' | 'REVIEW_TOPICS' | 'ANALYZE_TOPICS' | 'DETECT_TRENDS' | 'UPDATE_TRENDS' | 'EVALUATE_TRENDS' | 'ANALYZE_TRENDS' | 'DISCOVER_TOPICS';
export type StepStatus = 'PENDING' | 'QUEUED' | 'RUNNING' | 'CANCEL_REQUESTED' | 'COMPLETED' | 'FAILED' | 'CANCELLED' | 'UNKNOWN';
export type PipelineAction = 'pause' | 'resume' | 'cancel' | 'retry';
/** Preprocessing steps per kind; Processing steps follow when the Backend has Processing enabled. */
export const stepsByKind: Record<PipelineKind, PipelineStepName[]> = { INGEST: ['SEAL_INPUT', 'STORE_OBSERVATIONS', 'EXTRACT_OCR', 'BUILD_DOCUMENTS'], REPROCESS: ['SEAL_INPUT', 'EXTRACT_OCR', 'BUILD_DOCUMENTS'], EVALUATE: ['SEAL_INPUT'] };
export const processingSteps: PipelineStepName[] = ['SELECT_DOCUMENTS', 'EMBED_DOCUMENTS', 'FILTER_OFF_QUERY', 'CLUSTER_DOCUMENTS', 'MATCH_TOPICS', 'REVIEW_TOPICS', 'ANALYZE_TOPICS', 'DETECT_TRENDS', 'UPDATE_TRENDS'];
export interface Offset { topic: string; partition: number; start_offset: number; end_offset: number }
export interface PipelineCriteria { sources: Source[] | null; last_seen_from: string; last_seen_until: string }
export interface StepAttempt { number: number; job_id: string; status: StepStatus; accepted_at: string | null; started_at: string | null; finished_at: string | null; progress: Record<string, number> | null; counts: Record<string, number> | null; peak_rss_mb?: number | null; error: { code: string; message: string } | null }
export type RunReportVerdict = 'OK' | 'WARNING' | 'FAILED';
export interface RunReport {
  verdict: RunReportVerdict; warnings: string[]; duration_ms: number; peak_rss_mb?: number | null; peak_rss_step?: string;
  memory_limit_mb: number; memory_threshold_percent: number; records_sealed: number; topics_created: number;
  topics_analyzed: number; topics_reused: number; topics_incomplete: number; topics_failed: number;
  post_picks_failed: number; reviews_failed: number; facet_calls_failed: number; facets_created: number;
  facet_summaries_written: number; trends_opened: number; trends_updated: number;
  llm_input_tokens: number; llm_output_tokens: number; llm_cache_hits: number; llm_unexpected_reasoning_calls: number;
  topic_effort?: string; facet_effort?: string; error_code?: string; error_message?: string;
}
export interface PipelineStep { name: PipelineStepName; status: StepStatus; attempts: StepAttempt[] }
export interface PipelineRun extends WorkedTime { id: string; command_id: string; kind: PipelineKind; trigger: 'MANUAL' | 'SCHEDULED' | 'BACKTEST'; scheduled_for?: string | null; status: RunStatus; criteria: PipelineCriteria | null; evaluated_at?: string | null; parameters?: Record<string, unknown> | null; config_revision?: number; overrides?: { key: string; before: unknown; after: unknown }[]; sealed: { offsets: Offset[]; criteria: PipelineCriteria | null; evaluated_at: string | null } | null; preprocessing_version: string | null; stages: { name: PipelineStage; steps: PipelineStep[] }[]; control_revision: number; control_action: string; control_requested_at: string | null; error: { code: string; message: string } | null; requested_at: string; started_at: string | null; finished_at: string | null; pinned?: boolean; details_expired_at?: string | null; auto_retries?: number; auto_retried_step?: string; report?: RunReport }
/** Cleaned, uncut content parts a compose recipe joins (ADR-0035); null for documents built before they existed. */
export interface DocumentParts { title: string | null; text: string | null; transcript: string | null; ocr: string | null; hashtags: string[]; sources?: Record<string, string> | null }
export interface ItemDocument { id: string; content_item_id: string; preprocessing_version: string; observation_id: string; source: Source; published_at: string | null; collected_at: string; analysis_text: string; parts?: DocumentParts | null; char_length: number; built_by_run_id: string; built_at: string }
export interface ContentItem { id: string; source: Source; external_id: string; content_type: string; canonical_url: string; published_at: string | null; author_external_id: string | null; first_seen_at: string; last_seen_at: string; observation_count: number; latest_observation_id: string }
export interface ObservationMetrics { observed_at: string; method: string; views: number | null; likes: number | null; comments: number | null; shares: number | null; reposts: number | null; quotes: number | null; saves: number | null }
export interface RawObservation { id: string; url: string; published_at: string | null; collected_at: string; title: string | null; text: string | null; tags: string[] | null; language: string | null; transcript: { status: string; language: string | null; text: string | null; error_code: string | null } | null; author: { external_id: string | null; username: string | null; display_name: string | null; followers: number | null }; metrics: ObservationMetrics | null; discovery: { method: string; scope: string; target: string | null; query: string | null }; kafka: { topic: string; partition: number; offset: number } }
export interface DocumentDetail { document: ItemDocument; item: ContentItem | null; observations: RawObservation[] }
export interface PartitionBacklog { topic: string; partition: number; low: number; high: number; next: number; pending: number; expired: number }
/** Kafka events not yet ingested, computed from watermarks and the last completed ingest run; `available` is false when Kafka could not be read. */
export interface KafkaBacklog { available: boolean; pending: number; expired: number; partitions: PartitionBacklog[] }
export interface PipelineSummary { observations: number; items: number; documents: { version: string; documents: number }[]; latest_run: PipelineRun | null; active_run: PipelineRun | null; backlog: KafkaBacklog }
export interface DemoState { version: 7; configs: ScraperConfig[]; seeds: Seed[]; keywords: Keyword[]; runs: ScraperRun[]; topics: Topic[]; trends: Trend[]; items: Item[]; pipelineRuns: PipelineRun[]; proposals: KeywordProposal[]; updated_at: string }

/** Identify executions that still occupy their source, including parked runs. */
export function isActiveRun(status: RunStatus | undefined): boolean {
  return status !== undefined && ['QUEUED', 'RUNNING', 'PAUSE_REQUESTED', 'PAUSED', 'RESUME_REQUESTED', 'CANCEL_REQUESTED'].includes(status);
}
export type RunControlAction = 'pause' | 'resume' | 'cancel';
/**
 * The running deployment: system mode (ADR-0020; `dev` exposes development-only features such as backtest series)
 * and the release tag the server runs (`main` or `dev` outside a tagged release).
 */
export interface SystemInfo { mode: 'dev' | 'production'; backtest_enabled?: boolean; version?: string }
/** One partition of a Kafka read-point reset: where reading continued before and where it starts after. */
export interface ResetPartition { topic: string; partition: number; low: number; high: number; before: number; after: number }
/** A Kafka read-point reset; `at` is when events entered Kafka (close to collection time), not publication time. */
export interface OffsetReset { id: string; requested_at: string; target: 'time' | 'earliest' | 'latest'; at: string | null; reason: string; partitions: ResetPartition[] }
/** Status of a backtest series. */
export type BacktestStatus = 'RUNNING' | 'PAUSED' | 'COMPLETED' | 'FAILED' | 'CANCELLED';
/** A backtest series: EVALUATE runs at past times in its own topic namespace (`name`). */
/** Language models of the worker: `decision` grades clusters and reactions, `response` writes topics. */
export interface LanguageModels { decision_provider: string; decision_model: string; response_provider: string; response_model: string }
/** A backtest series; `models` is fixed when it was created and null while its LLM is off. */
export interface BacktestSeries extends WorkedTime { models?: LanguageModels | null; id: string; name: string; from: string; to: string; step_hours: number; parameter_overrides?: Record<string, ConfigValue>; parameters?: Record<string, unknown> | null; config_revision?: number; overrides?: { key: string; before: unknown; after: unknown }[]; status: BacktestStatus; next_at: string | null; run_ids: string[]; active_run_id: string; error: string; created_at: string; updated_at: string; finished_at: string | null; total: number; completed: number }
/** Severity of a stored run log line (INFO and above are stored). */
export type LogLevel = 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL';
/** One log line of a pipeline or scraper run (ADR-0021). */
export interface RunLogEntry { id: string; run_id: string; kind: 'PIPELINE' | 'SCRAPER' | 'BACKUP'; step?: string; attempt?: number; target?: string; at: string; level: LogLevel; logger?: string; message: string; fields?: Record<string, unknown>; exception: string | null }
/** Lines after a cursor; `next` is the cursor for the following read and stays put when nothing new arrived. */
export interface RunLogPage { items: RunLogEntry[]; next: string }
/** Filters of the run log endpoints. */
export interface RunLogQuery { after?: string; step?: string; target?: string; level?: 'WARNING' | 'ERROR'; limit?: number }
/** One editable processing parameter with its accepted range (v0.5 round 2). */
/**
 * One editable processing parameter. `visible_when` maps other keys to the value they must hold for the form to
 * show this field (ADR-0048).
 */
export interface ConfigField { key: string; group: 'analysis' | 'data' | 'documents' | 'keywords' | 'embedding' | 'clustering' | 'matching' | 'review' | 'facets' | 'trend_open' | 'trend_close' | 'outage'; label: string; description: string; kind: 'integer' | 'number' | 'enum' | 'multiselect'; min?: number; max?: number; options?: string[]; visible_when?: Record<string, string> }
/** A typed editable processing parameter, including a nonempty source selection. */
export type ConfigValue = number | string | string[];
/** Processing configuration new runs snapshot, with its editable fields and their current values. */
export interface ProcessingConfig { revision: number; updated_at: string; note: string; parameters: Record<string, unknown>; fields: ConfigField[]; values: Record<string, ConfigValue | null> }
/** Automatic INGEST schedule owned by the server (v0.6 round 0); `next_run_at` is null while disabled. */
export interface IngestSchedule { revision: number; enabled: boolean; anchor_time: string; interval_minutes: number; timezone: string; updated_at: string; next_run_at: string | null }
/** One analytics reset (v0.6 round 1, dev mode): its scope and the documents each collection lost. */
export interface AnalyticsReset { id: string; at: string; include_backtests: boolean; deleted: Record<string, number> }
/** The window an EVALUATE run at T needs to cluster every stored document. */
export interface ReclusterPreview { evaluated_at: string; earliest: string | null; window_hours: number; documents: number; missing_vectors: number; preprocessing_version: string; stored_versions: Record<string, number> }
/** One configuration revision with what changed. */
export interface ConfigRevision { id: string; revision: number; changes: { key: string; before: unknown; after: unknown }[]; note: string; at: string }
