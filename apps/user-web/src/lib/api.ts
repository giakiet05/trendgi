/**
 * Client of the server's read-only public API (`/api/public/v1`, ADR-0046). Types mirror
 * `apps/server/internal/publication/dto.go`; only allowlisted fields exist there.
 */

/** State of a topic's open trend; `number` says how many times the topic has been hot, this time included. */
export interface TrendBadge { status: string; number: number; started_at: string }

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

/** Actionable guidance for one audience (Marketing or Social Management). */
export interface PublicAudienceGuidance {
  stance: string | null;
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

/** One run on a topic's activity curve: posts of the 24 hours before `at`. */
export interface PublicLifecyclePoint {
  at: string;
  posts: number;
  /** EMERGING, RISING or FALLING while a trend was open, ENDED in the run that closed it, NONE otherwise. */
  status: string;
}

/** One dated development of a topic's story. */
export interface PublicStoryEvent {
  date: string | null;
  text: string;
  major?: boolean;
  first_seen_at: string;
}

/** One chronological content update of a topic. */
export interface PublicTimelineStep { at: string; development: string | null; summary: string | null }

/** One topic in a ranking or list. */
export interface TopicCard {
  short_id: string; slug: string; name: string; domain: string | null; rank: number | null; previous_rank: number | null; score?: number | null;
  pinned: boolean; items: number; items_24h?: number | null; sentiment?: string | null; risk?: string | null;
  sources: Record<string, number>; engagement?: PublicEngagement | null;
  trend: TrendBadge | null; ended_at?: string | null; development: string | null; summary: string | null; last_seen_at: string;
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

/** One period in which a topic was hot. */
export interface TrendPeriod { number: number; status: string; started_at: string; peak_posts: number; peak_at: string | null; ended_at: string | null }

/** One source post behind a topic. */
export interface Evidence { title: string | null; source: string; channel: string; url: string; published_at: string | null; interactions: number | null }

/** One part of a large topic, such as a team in a football season; `share` is of the posts about the topic, 0 to 1. */
export interface PublicFacet { name: string; summary: string; posts: number; share: number; new_24h: number; evidence: Evidence[] }

/** Link to another topic. */
export interface TopicLink { short_id: string; slug: string; name: string }

/** One anonymized top comment sampled from a topic's posts (plan v0.9.8 3.9, no author identity). */
export interface PublicComment { text: string; source: string; likes: number | null; published_at: string | null; url: string }

/** A topic page. */
export interface TopicPage extends TopicCard {
  created_at: string;
  timeline?: PublicTimelineStep[];
  story_events?: PublicStoryEvent[];
  entities: string[];
  sentiment: string | null;
  risk?: string | null;
  /** What could turn into a media risk; missing on topics written before it existed. */
  risk_reason?: string | null;
  guidance?: PublicGuidance | null;
  dynamics?: PublicDynamics | null;
  trends: TrendPeriod[];
  daily?: PublicDailyCount[];
  lifecycle?: PublicLifecyclePoint[];
  /** Parts of a large topic, largest first; empty when it has none. */
  facets?: PublicFacet[];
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
