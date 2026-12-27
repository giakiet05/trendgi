import { sources, type DemoState, type Source, type Topic, type Trend } from './contracts';
import type { AnalyticsList, AnalyticsListItem, Insights } from './analytics-queries';
import { dailyTotals, isOpenTrend, topicDomain, topicName } from './topics';
import { inPeriod, pageNumber, searchKey } from '../lib/format';

/** List row of a demo topic, in the shape the server sends. */
function topicRow(topic: Topic, trends: Trend[]): AnalyticsListItem {
  const latest = topic.observations.at(-1), open = trends.find(trend => trend.topic_id === topic.id && isOpenTrend(trend));
  return { id: topic.id, name: topicName(topic), domain: topicDomain(topic), sentiment: topic.analysis?.sentiment ?? null, risk: topic.analysis?.risk ?? null, size: topic.size,
    posts_24h: latest?.posts_24h ?? 0, previous_posts_24h: latest?.previous_posts_24h ?? 0, channels_24h: latest?.channels_24h ?? 0, sources: topic.sources, engagement: topic.engagement,
    confirmed: topic.confirmed, archived: topic.archived, hidden: topic.hidden, open_trend_id: open?.id, status: open?.status, sparkline: dailyTotals(topic), updated_at: topic.last_seen_at };
}

/** List row of a demo trend; everything but its figures comes from its topic. */
export function trendRow(trend: Trend, topic: Topic | undefined): AnalyticsListItem {
  return { id: trend.id, topic_id: trend.topic_id, name: topic ? topicName(topic) : trend.name, domain: topic ? topicDomain(topic) : trend.domain, sentiment: trend.sentiment, risk: trend.risk,
    size: topic?.size ?? 0, posts_24h: trend.posts_24h, previous_posts_24h: trend.previous_posts_24h, channels_24h: trend.channels_24h, sources: trend.sources_24h, engagement: topic?.engagement,
    status: trend.status, peak_posts: trend.peak_posts, started_at: trend.started_at, ended_at: trend.ended_at, end_reason: trend.end_reason, label: trend.label, updated_at: trend.updated_at };
}

/** Score open demo trends the way the server does (ADR-0058): logarithms against the largest value of each part. */
function withScores(rows: AnalyticsListItem[]): AnalyticsListItem[] {
  const parts = [{ weight: .5, of: (row: AnalyticsListItem) => row.posts_24h }, { weight: .25, of: (row: AnalyticsListItem) => row.size },
    { weight: .25, of: (row: AnalyticsListItem) => row.engagement?.interactions_total ?? null }];
  const open = rows.filter(row => !row.ended_at), scales = parts.map(part => Math.log1p(Math.max(0, ...open.map(row => part.of(row) ?? 0))) || 1);
  return rows.map(row => {
    const known = parts.flatMap((part, index) => { const value = part.of(row); return value == null ? [] : [{ weight: part.weight, share: Math.log1p(value) / scales[index] }]; });
    const score = known.reduce((sum, part) => sum + part.weight * part.share, 0) / known.reduce((sum, part) => sum + part.weight, 0);
    return { ...row, score: row.ended_at ? null : Math.round(score * 1000) / 10 };
  });
}

/** Rows matching the filters shared by both lists; `NONE` and `UNCLASSIFIED` keep rows without a value. */
function matches(row: AnalyticsListItem, params: URLSearchParams, text: string): boolean {
  const same = (key: string, value: string | null | undefined, none: string) => { const wanted = params.get(key); return !wanted || (wanted === none ? !value : value === wanted); };
  const source = params.get('source');
  return searchKey(text).includes(searchKey(params.get('q') || '')) && (!source || (row.sources[source as keyof typeof row.sources] ?? 0) > 0)
    && same('domain', row.domain, 'UNCLASSIFIED') && same('sentiment', row.sentiment, 'NONE') && same('risk', row.risk, 'NONE');
}

const byName = (a: AnalyticsListItem, b: AnalyticsListItem) => a.name.localeCompare(b.name, 'vi') || a.id.localeCompare(b.id);
const byRecent = (a: AnalyticsListItem, b: AnalyticsListItem) => b.updated_at.localeCompare(a.updated_at) || a.id.localeCompare(b.id);

/**
 * Answer a topic or trend list from the demo store with the rules of `GET /analytics/{topics,trends}`, so demo mode
 * shows the same screens as the live one.
 * @param state Demo records.
 * @param collection Topics or trends.
 * @param params URL filters, tab, sort and page.
 * @param size Page size.
 */
export function demoList(state: Pick<DemoState, 'topics' | 'trends'>, collection: 'topics' | 'trends', params: URLSearchParams, size: number): AnalyticsList {
  const status = params.get('status') || '', sort = params.get('sort') || '';
  let rows: AnalyticsListItem[], counts: Record<string, number>;
  if (collection === 'topics') {
    const activity = params.get('activity') || 'ACTIVE', tab = params.get('tab') || 'ALL';
    const found = state.topics.filter(topic => activity === 'ALL' || (topic.lifecycle_status ?? 'ACTIVE') === activity)
      .map(topic => ({ row: topicRow(topic, state.trends), text: [topicName(topic), topic.subject, topic.matter, topic.analysis?.summary].filter(Boolean).join(' ') }))
      .filter(({ row, text }) => matches(row, params, text) && (!status || (status === 'NONE' ? !row.open_trend_id : row.status === status))).map(({ row }) => row);
    const tabs: Record<string, AnalyticsListItem[]> = { ALL: found.filter(row => !row.hidden), CONFIRMED: found.filter(row => !row.hidden && row.confirmed),
      UNCONFIRMED: found.filter(row => !row.hidden && !row.confirmed), HIDDEN: found.filter(row => row.hidden) };
    counts = Object.fromEntries(Object.entries(tabs).map(([key, list]) => [key, list.length]));
    rows = (tabs[tab] ?? tabs.ALL).sort(sort === 'name' ? byName : sort === 'recent' ? byRecent : (a, b) => b.size - a.size || byName(a, b));
  } else {
    const topics = new Map(state.topics.map(topic => [topic.id, topic])), label = params.get('label') || '';
    const scores = new Map(withScores(state.trends.map(trend => trendRow(trend, topics.get(trend.topic_id)))).map(row => [row.id, row.score]));
    rows = state.trends.filter(trend => status === 'ALL' || (status === 'USER_DISMISSED' ? trend.dismissed_by === 'USER' : status ? trend.status === status : isOpenTrend(trend)))
      .filter(trend => !label || (label === 'NONE' ? !trend.label : trend.label?.value === label))
      // A trend matches a period when it was open on any day of it.
      .filter(trend => (!params.get('to') || inPeriod(trend.started_at, undefined, params.get('to') || undefined)) && (!params.get('from') || !trend.ended_at || inPeriod(trend.ended_at, params.get('from') || undefined, undefined)))
      .map(trend => ({ ...trendRow(trend, topics.get(trend.topic_id)), score: scores.get(trend.id) })).filter(row => matches(row, params, row.name));
    const growth = (row: AnalyticsListItem) => row.posts_24h / Math.max(1, row.previous_posts_24h);
    rows.sort(sort === 'name' ? byName : sort === 'updated' ? byRecent : sort === 'started' ? (a, b) => (b.started_at ?? '').localeCompare(a.started_at ?? '')
      : sort === 'growth' ? (a, b) => growth(b) - growth(a) : sort === 'posts' ? (a, b) => b.posts_24h - a.posts_24h || byName(a, b) : (a, b) => (b.score ?? -1) - (a.score ?? -1) || b.posts_24h - a.posts_24h || byName(a, b));
    counts = { ALL: rows.length };
  }
  const number = pageNumber(params.get('page')), total = Math.max(1, Math.ceil(rows.length / size));
  return { items: rows.slice((number - 1) * size, number * size), counts, page: { number, size, total_items: rows.length, total_pages: total } };
}

/**
 * Dashboard aggregates of the demo store, in the shape of `GET /analytics/insights`.
 * @param state Demo records.
 */
export function demoInsights(state: Pick<DemoState, 'topics' | 'trends' | 'updated_at'>): Insights {
  const counts: Record<string, number> = { ACTIVE: 0, DORMANT: 0, ARCHIVED: 0 }, sentiment: Record<string, number> = {}, days = new Map<string, Partial<Record<Source, number>>>(), bySource: Partial<Record<Source, number>> = {};
  for (const topic of state.topics) {
    counts[topic.lifecycle_status ?? 'ACTIVE'] += 1;
    if (topic.analysis?.sentiment) sentiment[topic.analysis.sentiment] = (sentiment[topic.analysis.sentiment] ?? 0) + 1;
    for (const day of topic.daily) {
      const totals = days.get(day.date) ?? {};
      for (const source of sources) { const count = day.counts[source] ?? 0; totals[source] = (totals[source] ?? 0) + count; bySource[source] = (bySource[source] ?? 0) + count; }
      days.set(day.date, totals);
    }
  }
  const leaderboard = demoList(state, 'trends', new URLSearchParams(), 10).items, top = leaderboard.find(row => row.status === 'RISING') ?? leaderboard.find(row => row.status === 'EMERGING'), trend = state.trends.find(entry => entry.id === top?.id);
  return { counts, posts: Object.values(bySource).reduce((sum, count) => sum + count, 0), trends: state.trends.length, rising: state.trends.filter(entry => entry.status === 'RISING').length, emerging: state.trends.filter(entry => entry.status === 'EMERGING').length, sources: bySource, sentiment,
    daily: [...days.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([date, totals]) => ({ date, counts: totals })), topics: demoList(state, 'topics', new URLSearchParams(), 6).items, leaderboard, updated_at: state.updated_at,
    highlight: top && trend ? { row: top, summary: trend.summary, activity: trend.observations.map(run => ({ at: run.at, posts: run.posts_24h })) } : null };
}
