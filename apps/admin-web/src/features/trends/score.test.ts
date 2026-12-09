import { describe, expect, it } from 'vitest';
import type { Item, Trend } from '../../data/contracts';
import { compareTrendsTiered, filterTrends, hasSource, sentimentOf, trendActivity } from './pages';

/** Minimal open trend with optional status, episode counts, sentiment and latest platform counts. */
function trend(id: string, items: number, extra: Partial<Trend> = {}): Trend {
  return { id, topic_id: `t-${id}`, title: id, status: 'RISING', created_at: '2026-11-01T00:00:00Z', updated_at: `2026-11-0${id.length}T00:00:00Z`,
    observations: [{ at: '2026-11-01T00:00:00Z', status: 'RISING', items, sources: { tiktok: 3 }, reasons: [] }], evidence_ids: [],
    analysis: null, latest_score: null, ...extra };
}

describe('trend ranking and filters (ADR-0053)', () => {
  it('sorts by tiered priority by default: lifecycle stage, multi-platform coverage, then volume', () => {
    const multiRising = trend('a', 20, { episode: { items: 20, sources: { tiktok: 10, news: 10 }, channels: 5 } });
    const singleRising = trend('bb', 200, { episode: { items: 200, sources: { tiktok: 200 }, channels: 5 } });
    const fallingMulti = trend('ccc', 500, { status: 'FALLING', episode: { items: 500, sources: { tiktok: 250, news: 250 }, channels: 10 } });
    const sorted = filterTrends([fallingMulti, singleRising, multiRising], [], new URLSearchParams());
    expect(sorted.map(item => item.id)).toEqual(['a', 'bb', 'ccc']);
    expect(compareTrendsTiered(multiRising, singleRising)).toBeLessThan(0);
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
