/** Server-side SVG geometry for the small charts; no chart library ships to the browser. */

/**
 * Percentage share of each source, largest first, summing to 100 after rounding.
 * @param counts Posts per source.
 * @returns Source keys with integer percentages; empty when there are no posts.
 */
export function sourceShares(counts: Readonly<Record<string, number>>): { source: string; percent: number; count: number }[] {
  const entries = Object.entries(counts).filter(([, count]) => count > 0).sort(([a, x], [b, y]) => y - x || a.localeCompare(b));
  const total = entries.reduce((sum, [, count]) => sum + count, 0);
  if (total === 0) return [];
  const shares = entries.map(([source, count]) => ({ source, count, exact: (count / total) * 100 }));
  const floors = shares.map(share => Math.floor(share.exact));
  let remainder = 100 - floors.reduce((sum, value) => sum + value, 0);
  const order = shares.map((share, index) => ({ index, fraction: share.exact - floors[index] })).sort((a, b) => b.fraction - a.fraction);
  for (const { index } of order) {
    if (remainder <= 0) break;
    floors[index] += 1;
    remainder -= 1;
  }
  return shares.map((share, index) => ({ source: share.source, count: share.count, percent: floors[index] }));
}

/**
 * Percentages of the parts of a topic and of the posts in none of them, summing to 100 after rounding.
 * @param facets Parts with their share, 0 to 1.
 * @returns One percentage per part in the given order, and the rest.
 */
export function facetShares(facets: readonly { share: number }[]): { percents: number[]; rest: number } {
  // Shares are fractions, so a sum a hair under 1 must not count as posts left over.
  const left = 1 - facets.reduce((sum, facet) => sum + facet.share, 0);
  const counts: Record<string, number> = Object.fromEntries(facets.map((facet, index) => [String(index), facet.share]));
  if (left > 1e-6) counts.rest = left;
  const percents = new Map(sourceShares(counts).map(share => [share.source, share.percent]));
  return { percents: facets.map((_, index) => percents.get(String(index)) ?? 0), rest: percents.get('rest') ?? 0 };
}

/** Input point of the activity curve. */
export interface LifecycleInputPoint { at: string; posts: number; status: string }

/** One point of the activity curve with its SVG position. */
export interface LifecyclePoint extends LifecycleInputPoint { ts: number; x: number; y: number }

/** SVG geometry of the activity curve on a real-time X axis. */
export interface LifecycleGeometry {
  points: LifecyclePoint[];
  bands: { status: string; x1: number; x2: number }[];
  segments: string[];
  gapBridges: { x1: number; y1: number; x2: number; y2: number }[];
  ticks: number[];
  seenPhases: string[];
  /** Counts of the days before the first run, and the dashed line that joins them to it. */
  before: LifecyclePoint[];
  beforeLine: string;
  yOf: (posts: number) => number;
}

/**
 * Statuses the latest hot period of a topic really went through; a trend can fall without ever having risen.
 * @param points Points of the activity curve.
 * @param periods Hot periods of the topic.
 * @returns Set of statuses, empty when the topic never was a trend.
 */
export function phasesOfLatestPeriod(points: readonly { at: string; status: string }[], periods: readonly { started_at: string }[]): Set<string> {
  if (periods.length === 0) return new Set();
  const start = Math.max(...periods.map(period => Date.parse(period.started_at)));
  return new Set(points.filter(point => Date.parse(point.at) >= start && point.status !== 'NONE').map(point => point.status));
}

/** Days both charts of a topic cover, as YYYY-MM-DD in Vietnam time, and the same span in milliseconds. */
export interface ChartSpan { days: string[]; start: number; end: number }

const DAY_MS = 24 * 3600 * 1000;
const VN_OFFSET_MS = 7 * 3600 * 1000;

/**
 * Span shared by the activity curve and the daily bars, from the first to the last day either of them has data for,
 * so that a day sits at the same place in both.
 * @param runs Points of the activity curve.
 * @param daily Days with posts.
 * @returns Every day in between; null when there is no data at all.
 */
export function sharedSpan(runs: readonly { at: string }[], daily: readonly { date: string }[]): ChartSpan | null {
  const days = [...runs.map(run => new Date(Date.parse(run.at) + VN_OFFSET_MS).toISOString().slice(0, 10)), ...daily.map(entry => entry.date)].sort();
  if (days.length === 0) return null;
  const first = Date.parse(days[0]), last = Date.parse(days[days.length - 1]);
  const all = Array.from({ length: Math.round((last - first) / DAY_MS) + 1 }, (_, i) => new Date(first + i * DAY_MS).toISOString().slice(0, 10));
  return { days: all, start: first - VN_OFFSET_MS, end: last + DAY_MS - VN_OFFSET_MS };
}

const RUN_STEP_MS = 6 * 3600 * 1000;
/** Runs further apart than this missed at least one evaluation, so the line is not drawn through. */
const GAP_BREAK_MS = 12 * 3600 * 1000;

/**
 * Posts of each day before the system first looked at a topic, counted back from when the posts were published.
 *
 * The posts of a day are the posts of the 24 hours up to its midnight, so they share the scale of the curve. Nothing is
 * known about the trend state of those days.
 * @param daily Days with posts.
 * @param firstRun Time of the first point of the curve.
 * @returns One point at the end of every whole day from the first day with posts to the first run.
 */
export function daysBeforeTracking(daily: readonly { date: string; counts: Readonly<Record<string, number>> }[], firstRun: string): LifecycleInputPoint[] {
  const run = Date.parse(firstRun), totals = new Map(daily.map(entry => [entry.date, Object.values(entry.counts).reduce((sum, count) => sum + count, 0)]));
  const first = [...totals.keys()].sort()[0], points: LifecycleInputPoint[] = [];
  if (first === undefined) return points;
  for (let day = Date.parse(first); day + DAY_MS - VN_OFFSET_MS < run; day += DAY_MS) {
    points.push({ at: new Date(day + DAY_MS - VN_OFFSET_MS).toISOString(), posts: totals.get(new Date(day).toISOString().slice(0, 10)) ?? 0, status: 'BEFORE' });
  }
  return points;
}

/**
 * Compute coordinates, status bands and gap-aware line segments of the activity curve.
 * @param input Chronological points.
 * @param box Chart size and paddings.
 * @param range Time span of the X axis in milliseconds; the span of the points when left out.
 * @param earlier Points before the first run, drawn apart because the system was not watching yet.
 * @returns Geometry for SVG rendering.
 */
export function buildLifecycleGeometry(input: readonly LifecycleInputPoint[], box = { W: 560, H: 195, padL: 42, padR: 14, padT: 14, padB: 26 }, range?: { start: number; end: number }, earlier: readonly LifecycleInputPoint[] = []): LifecycleGeometry {
  const plotW = box.W - box.padL - box.padR, plotH = box.H - box.padT - box.padB;
  // An even maximum keeps the middle tick a whole number of posts.
  const highest = Math.max(2, ...input.map(point => point.posts), ...earlier.map(point => point.posts)), max = highest + highest % 2;
  const yOf = (posts: number) => box.padT + plotH - (posts / max) * plotH;
  const times = input.map(point => Date.parse(point.at));
  const start = range?.start ?? times[0] ?? 0, span = (range?.end ?? times.at(-1) ?? 0) - start;
  const place = (point: LifecycleInputPoint): LifecyclePoint => {
    const ts = Date.parse(point.at);
    return { ...point, ts, x: span > 0 ? box.padL + ((ts - start) / span) * plotW : box.padL + plotW / 2, y: yOf(point.posts) };
  };
  const points = input.map(place), before = earlier.map(place);
  const halfStep = span > 0 ? Math.min(plotW / 2, (RUN_STEP_MS / span) * plotW / 2) : plotW / 2;
  const bands: LifecycleGeometry['bands'] = [], gapBridges: LifecycleGeometry['gapBridges'] = [], lines: string[][] = [];
  points.forEach((point, i) => {
    const previous = points[i - 1], next = points[i + 1];
    const gapBefore = previous !== undefined && point.ts - previous.ts > GAP_BREAK_MS;
    const gapAfter = next !== undefined && next.ts - point.ts > GAP_BREAK_MS;
    const x1 = previous && !gapBefore ? (previous.x + point.x) / 2 : Math.max(box.padL, point.x - halfStep);
    const x2 = next && !gapAfter ? (point.x + next.x) / 2 : Math.min(box.W - box.padR, point.x + halfStep);
    const band = bands.at(-1);
    if (band && band.status === point.status && !gapBefore) band.x2 = x2;
    else bands.push({ status: point.status, x1, x2 });
    if (gapBefore) gapBridges.push({ x1: previous.x, y1: previous.y, x2: point.x, y2: point.y });
    if (!previous || gapBefore) lines.push([]);
    lines.at(-1)!.push(`${point.x.toFixed(1)},${point.y.toFixed(1)}`);
  });
  return { points, bands, gapBridges, segments: lines.map(line => line.join(' ')), ticks: [0, max / 2, max],
    seenPhases: [...new Set(points.map(point => point.status))], before,
    beforeLine: before.length === 0 ? '' : [...before, ...points.slice(0, 1)].map(point => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(' '), yOf };
}
