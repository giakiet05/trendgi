import { describe, expect, it } from 'vitest';
import type { Item, Trend } from '../../data/contracts';
import { filterTrends, hasSource, sentimentOf, trendActivity, trendScore } from './pages';

/** Minimal open trend with an optional score, sentiment and latest platform counts. */
function trend(id: string, score: number | null, extra: Partial<Trend> = {}): Trend {
  return { id, topic_id: `t-${id}`, title: id, status: 'RISING', created_at: '2026-11-01T00:00:00Z', updated_at: `2026-11-0${id.length}T00:00:00Z`,
    observations: [{ at: '2026-11-01T00:00:00Z', status: 'RISING', items: 10, sources: { tiktok: 3 }, reasons: [] }], evidence_ids: [],
    analysis: null, latest_score: score === null ? null : { score, burst: null, velocity: null, spread: null, coverage: null, engagement: null }, ...extra };
}

describe('trend ranking and filters (plan v0.8 3.5, 3.10)', () => {
  it('sorts by TrendScore by default with unscored trends last', () => {
    const sorted = filterTrends([trend('a', 20), trend('bb', null), trend('ccc', 75)], [], new URLSearchParams());
    expect(sorted.map(item => item.id)).toEqual(['ccc', 'a', 'bb']);
    expect(trendScore(sorted[0])).toBe(75);
    expect(filterTrends([trend('a', 20), trend('ccc', 75)], [], new URLSearchParams('sort=updated')).map(item => item.id)).toEqual(['ccc', 'a']);
  });

  it('filters by platform from the latest window and by sentiment', () => {
    const analysed = trend('a', 10, { analysis: { summary: null, sentiment: { positive: 0.2, neutral: 0.1, negative: 0.7 }, risk: null } as Trend['analysis'] });
    const chosen = trend('bb', 10, { analysis: { summary: null, sentiment: null, sentiment_choice: 'POSITIVE', risk: null } as Trend['analysis'] });
    expect(sentimentOf(analysed)).toBe('NEGATIVE');
    expect(sentimentOf(chosen)).toBe('POSITIVE');
    expect(filterTrends([analysed, chosen, trend('ccc', 5)], [], new URLSearchParams('sentiment=NEGATIVE')).map(item => item.id)).toEqual(['a']);
    expect(filterTrends([analysed, chosen, trend('ccc', 5)], [], new URLSearchParams('sentiment=NONE')).map(item => item.id)).toEqual(['ccc']);
    expect(hasSource(analysed, [] as Item[], 'tiktok')).toBe(true);
    expect(hasSource(analysed, [] as Item[], 'youtube')).toBe(false);
  });

  it('reads platforms and posts from the whole episode when the latest window is empty', () => {
    const quiet = trend('a', 80, { episode: { items: 18, sources: { news: 12, threads: 6 }, channels: 9 },
      observations: [{ at: '2026-11-01T00:00:00Z', status: 'CANDIDATE', items: 0, sources: {}, reasons: [] }] });
    expect(trendActivity(quiet)).toEqual({ items: 18, sources: { news: 12, threads: 6 } });
    expect(hasSource(quiet, [] as Item[], 'threads')).toBe(true);
    expect(hasSource(quiet, [] as Item[], 'tiktok')).toBe(false);
    expect(trendActivity(trend('b', 10))).toEqual({ items: 10, sources: { tiktok: 3 } });
  });
});
