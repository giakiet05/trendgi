/** Server-side SVG geometry for the small charts; no chart library ships to the browser. */

/** SVG polyline and area points for a series. */
export interface SeriesShape { line: string; area: string; last: { x: number; y: number } | null }

/**
 * Map values to SVG coordinates inside a width × height box.
 * @param values Counts in time order; an empty series gives empty shapes.
 * @param padding Vertical padding so the stroke is not clipped.
 * @returns Points for a polyline, a closed area polygon and the last point.
 */
export function seriesShape(values: readonly number[], width: number, height: number, padding = 4): SeriesShape {
  if (values.length === 0) return { line: '', area: '', last: null };
  const max = Math.max(1, ...values);
  const step = values.length > 1 ? width / (values.length - 1) : 0;
  const points = values.map((value, index) => ({
    x: values.length > 1 ? index * step : width / 2,
    y: height - padding - (Math.max(0, value) / max) * (height - padding * 2),
  }));
  const line = points.map(point => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(' ');
  const first = points[0], last = points[points.length - 1];
  return { line, area: `${first.x.toFixed(1)},${height} ${line} ${last.x.toFixed(1)},${height}`, last };
}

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
