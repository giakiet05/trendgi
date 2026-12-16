/**
 * Client of the server's read-only public API (`/api/public/v1`, ADR-0046). Types mirror
 * `apps/server/internal/publication/dto.go`; only allowlisted fields exist there.
 */

/** Open trend state shown as a badge. */
export interface TrendBadge { status: string; wave: number }

/** Per-platform observed engagement metrics on the public site; null means unreported (e.g. News). */
export interface PublicSourceEngagement { posts: number; posts_with_metrics: number; views: number | null; interactions: number | null }

/** Aggregated observed engagement for one public topic (plan v0.9.8). */
export interface PublicEngagement {
  views_total: number | null;
  interactions_total: number | null;
  posts_total: number;
  posts_with_metrics: number;
  by_source: Record<string, PublicSourceEngagement>;
}

/** TrendScore component weights used during evaluation. */
export interface PublicScoreWeights { burst: number | null; velocity: number | null; spread: number | null; coverage: number | null; engagement: number | null }

/** 0-100 TrendScore and its five 0-1 components (B, V, S, C, E). */
export interface PublicTrendScore {
  score: number | null;
  burst: number | null;
  velocity: number | null;
  spread: number | null;
  coverage: number | null;
  engagement: number | null;
  weights?: PublicScoreWeights | null;
}

/** Sentiment probability distribution across positive, neutral and negative classes. */
export interface PublicSentiment { positive: number; neutral: number; negative: number }

/** Actionable guidance for one audience (Marketing or Social Management). */
export interface PublicAudienceGuidance {
  stance: string | null;
  probabilities?: Record<string, number>;
  rationale: string | null;
  actions: string[];
}

/** Audience-split actionable guidance for a trend. */
export interface PublicGuidance {
  marketing?: PublicAudienceGuidance | null;
  social_management?: PublicAudienceGuidance | null;
}

/** One 6-hour activity window in a trend's spread timeline. */
export interface PublicDynamicsWindow { start: string; posts: number; channels: number; new_channels: number }

/** Aggregate spread metrics of a trend (without exposing individual small-channel handles). */
export interface PublicDynamics {
  evaluated_at: string;
  window_hours: number;
  first_post_at: string;
  first_source: string;
  posts: number;
  channels: number;
  outside_seed_share: number | null;
  top_channels_share: number | null;
  source_shares: Record<string, number>;
  windows: PublicDynamicsWindow[];
}

/** Member posts on one local calendar day (YYYY-MM-DD, UTC+7) per source. */
export interface PublicDailyCount { date: string; counts: Record<string, number> }

/** Unusual activity (z-score) and lifecycle status at one evaluation. */
export interface PublicZPoint { at: string; z: number | null; status: string }

/** One chronological point on a trend's lifecycle curve, including pre-trend buildup. */
export interface PublicLifecyclePoint {
  at: string;
  share_24h: number | null;
  smoothed_share_24h?: number | null;
  status: string;
}

/** One deduplicated dated development of a trend's story. */
export interface PublicStoryEvent {
  date: string | null;
  text: string;
  major?: boolean;
  first_seen_at: string;
}

/** One chronological development snapshot of a trend. */
export interface PublicTimelineStep {
  at: string;
  status: string;
  development: string | null;
  summary: string | null;
  key_events: string[];
}

/** One topic in a ranking or list. */
export interface TopicCard {
  short_id: string; slug: string; name: string; domain: string | null; rank: number | null; previous_rank: number | null;
  pinned: boolean; items: number; items_24h?: number | null; score?: number | null; sentiment?: string | null; risk?: string | null;
  sources: Record<string, number>; engagement?: PublicEngagement | null;
  trend: TrendBadge | null; development: string | null; summary: string | null; last_seen_at: string;
}

/** Optional filters for the Explore / Archive endpoint. */
export interface ArchiveFilters {
  q?: string | null;
  domain?: string | null;
  status?: string | null;
  sentiment?: string | null;
  risk?: string | null;
  sort?: string | null;
}

/** The "Hot nhất" ranking. */
export interface Ranking { kind: string; evaluated_at: string | null; previous_evaluated_at: string | null; entries: TopicCard[] }

/** One heating-up episode of a topic. */
export interface Wave { number: number; status: string; started_at: string; peak_at: string | null; ended_at: string | null }

/** One source post behind a topic. */
export interface Evidence { title: string | null; source: string; channel: string; url: string; published_at: string | null; interactions: number | null }

/** Link to another topic. */
export interface TopicLink { short_id: string; slug: string; name: string }

/** One anonymized top comment sampled from a topic's posts (plan v0.9.8 3.9, no author identity). */
export interface PublicComment { text: string; source: string; likes: number | null; published_at: string | null; url: string }

/** A topic page. */
export interface TopicPage extends TopicCard {
  created_at: string;
  keywords?: string[];
  key_events: string[];
  timeline?: PublicTimelineStep[];
  story_events?: PublicStoryEvent[];
  entities: string[];
  sentiment: string | null;
  sentiment_breakdown?: PublicSentiment | null;
  risk?: string | null;
  latest_score?: PublicTrendScore | null;
  guidance?: PublicGuidance | null;
  recommendations?: string[];
  dynamics?: PublicDynamics | null;
  waves: Wave[];
  volume: { at: string; items: number }[];
  daily?: PublicDailyCount[];
  z_series?: PublicZPoint[];
  lifecycle?: PublicLifecyclePoint[];
  pre_trend_share?: number | null;
  end_level?: number | null;
  evidence: Evidence[];
  comments?: PublicComment[];
  related: TopicLink[];
  redirect_to: TopicLink | null;
}

/** A page of topic cards. */
export interface CardPage { entries: TopicCard[]; page: number; pages: number; total: number }

/** One URL of the sitemap. */
export interface SitemapEntry { short_id: string; slug: string; updated_at: string }

/** Posts collected today per source. */
export interface SourceStats { date: string; sources: Record<string, number> }

/** Raised when the API answers with an error other than 404, or cannot be reached. */
export class PublicApiError extends Error {
  readonly status: number;
  /**
   * @param message What failed, without response bodies.
   * @param status HTTP status, 0 when the server could not be reached.
   */
  constructor(message: string, status: number) {
    super(message);
    this.name = 'PublicApiError';
    this.status = status;
  }
}

/** Fetch function the client uses; tests pass a fake. */
export type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;

/** Read-only client of the public API. */
export interface PublicApi {
  hotRanking(source?: string | null, domain?: string | null, namespace?: string | null): Promise<Ranking>;
  topic(shortId: string, namespace?: string | null): Promise<TopicPage | null>;
  archive(month: string | null, page: number, namespace?: string | null, filters?: ArchiveFilters): Promise<CardPage>;
  day(date: string, page: number, namespace?: string | null): Promise<CardPage>;
  sitemap(): Promise<SitemapEntry[]>;
  todayStats(namespace?: string | null): Promise<SourceStats>;
  namespaces(): Promise<string[]>;
}

/** Per-request timeout so a slow backend fails the page instead of hanging it. */
const timeoutMs = 8000;

/**
 * Build a client over the API base URL.
 * @param baseUrl For example `http://server:8080/api/public/v1`.
 * @param fetcher The fetch implementation, `fetch` by default.
 * @returns The client; `topic` resolves null on 404, everything else throws PublicApiError on failure.
 */
export function createPublicApi(baseUrl: string, fetcher: Fetcher = fetch): PublicApi {
  const root = baseUrl.replace(/\/+$/, '');
  async function get<T>(path: string, allowMissing = false): Promise<T | null> {
    let response: Response;
    try {
      response = await fetcher(`${root}${path}`, { headers: { Accept: 'application/json' }, signal: AbortSignal.timeout(timeoutMs) });
    } catch (error) {
      throw new PublicApiError(`public API unreachable for ${path}: ${error instanceof Error ? error.message : String(error)}`, 0);
    }
    if (allowMissing && response.status === 404) return null;
    if (!response.ok) throw new PublicApiError(`public API ${path} answered ${response.status}`, response.status);
    const envelope = await response.json() as { success?: boolean; data?: T };
    if (envelope.success !== true || envelope.data === undefined) throw new PublicApiError(`public API ${path} returned an invalid envelope`, response.status);
    return envelope.data;
  }
  const query = (values: Record<string, string | number | null | undefined>) => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(values)) if (value !== null && value !== undefined && value !== '') params.set(key, String(value));
    const text = params.toString();
    return text ? `?${text}` : '';
  };
  return {
    hotRanking: async (source, domain, namespace) => (await get<Ranking>(`/rankings/hot${query({ source, domain, namespace })}`))!,
    topic: (shortId, namespace) => get<TopicPage>(`/topics/${encodeURIComponent(shortId)}${query({ namespace })}`, true),
    archive: async (month, page, namespace, filters) => (await get<CardPage>(`/archive${query({
      month,
      page,
      namespace,
      q: filters?.q,
      domain: filters?.domain,
      status: filters?.status,
      sentiment: filters?.sentiment,
      risk: filters?.risk,
      sort: filters?.sort,
    })}`))!,
    day: async (date, page, namespace) => (await get<CardPage>(`/days/${encodeURIComponent(date)}${query({ page, namespace })}`))!,
    sitemap: async () => (await get<SitemapEntry[]>('/sitemap'))!,
    todayStats: async namespace => (await get<SourceStats>(`/stats/today${query({ namespace })}`))!,
    namespaces: async () => {
      const data = await get<{ namespaces?: string[] }>('/namespaces', true);
      return Array.isArray(data?.namespaces) ? data.namespaces : [];
    },
  };
}
