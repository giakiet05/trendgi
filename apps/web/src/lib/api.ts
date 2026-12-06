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

/** One topic in a ranking or list. */
export interface TopicCard {
  short_id: string; slug: string; name: string; domain: string | null; rank: number | null; previous_rank: number | null;
  pinned: boolean; items: number; sources: Record<string, number>; engagement?: PublicEngagement | null;
  trend: TrendBadge | null; development: string | null; summary: string | null; last_seen_at: string;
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
  created_at: string; key_events: string[]; entities: string[]; sentiment: string | null; waves: Wave[];
  volume: { at: string; items: number }[]; evidence: Evidence[]; comments?: PublicComment[]; related: TopicLink[]; redirect_to: TopicLink | null;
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
  hotRanking(source?: string | null, domain?: string | null): Promise<Ranking>;
  topic(shortId: string): Promise<TopicPage | null>;
  archive(month: string | null, page: number): Promise<CardPage>;
  day(date: string, page: number): Promise<CardPage>;
  sitemap(): Promise<SitemapEntry[]>;
  todayStats(): Promise<SourceStats>;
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
    hotRanking: async (source, domain) => (await get<Ranking>(`/rankings/hot${query({ source, domain })}`))!,
    topic: shortId => get<TopicPage>(`/topics/${encodeURIComponent(shortId)}`, true),
    archive: async (month, page) => (await get<CardPage>(`/archive${query({ month, page })}`))!,
    day: async (date, page) => (await get<CardPage>(`/days/${encodeURIComponent(date)}${query({ page })}`))!,
    sitemap: async () => (await get<SitemapEntry[]>('/sitemap'))!,
    todayStats: async () => (await get<SourceStats>('/stats/today'))!,
  };
}
