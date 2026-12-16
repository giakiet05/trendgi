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

/** Input point for the trend lifecycle SVG curve. */
export interface LifecycleInputPoint {
  at: string;
  share_24h: number | null;
  smoothed_share_24h?: number | null;
  status: string;
}

/** Computed SVG geometry of a trend lifecycle chart on a real-time X axis (plan v0.9.18). */
export interface LifecycleGeometry {
  enriched: { at: string; status: string; ts: number; pct: number | null; x: number; y: number | null }[];
  valid: { at: string; status: string; ts: number; pct: number; x: number; y: number }[];
  bands: { status: string; x1: number; x2: number }[];
  segments: string[];
  gapBridges: { x1: number; y1: number; x2: number; y2: number }[];
  prePct: number | null;
  endPct: number | null;
  maxPct: number;
  ticks: number[];
  seenPhases: string[];
  yOf: (pct: number) => number;
}

const ACTIVE_PHASES = new Set(['CANDIDATE', 'RISING', 'STABLE', 'PEAKED', 'FALLING']);
const GAP_BREAK_MS = 12 * 3600 * 1000;

/**
 * Compute real-time SVG coordinates, phase bands, and gap-aware polyline segments for LifecycleChart.
 * Prefers `smoothed_share_24h`, skips legacy active-phase 0% clustering misses, and breaks lines over gaps > 12h.
 * @param points Chronological lifecycle points.
 * @param preTrendShare Frozen pre-trend 24h share, or null.
 * @param endLevel Effective end-level 24h share, or null.
 * @returns Computed geometry for SVG rendering.
 */
export function buildLifecycleGeometry(
  points: readonly LifecycleInputPoint[],
  preTrendShare: number | null = null,
  endLevel: number | null = null,
  box = { W: 560, H: 195, padL: 42, padR: 14, padT: 14, padB: 26 },
): LifecycleGeometry {
  const plotW = box.W - box.padL - box.padR;
  const plotH = box.H - box.padT - box.padB;

  const base = points.map((p, i) => {
    const parsed = Date.parse(p.at);
    const hasSmoothed = p.smoothed_share_24h !== undefined && p.smoothed_share_24h !== null && Number.isFinite(p.smoothed_share_24h);
    const hasRaw = p.share_24h !== null && Number.isFinite(p.share_24h);
    const isMiss = !hasSmoothed && hasRaw && p.share_24h === 0 && ACTIVE_PHASES.has(p.status);
    const chosen = hasSmoothed ? p.smoothed_share_24h! : (hasRaw && !isMiss ? p.share_24h! : null);
    return {
      at: p.at,
      status: p.status,
      i,
      ts: Number.isFinite(parsed) ? parsed : i * 6 * 3600 * 1000,
      pct: chosen !== null ? chosen * 100 : null,
    };
  });

  const prePct = preTrendShare !== null && Number.isFinite(preTrendShare) ? preTrendShare * 100 : null;
  const endPct = endLevel !== null && Number.isFinite(endLevel) && endLevel > 0 ? endLevel * 100 : null;
  const validPcts = base.filter(p => p.pct !== null).map(p => p.pct!);
  const maxPct = Math.max(0.5, ...validPcts, prePct ?? 0, endPct ?? 0);

  const tMin = base.length > 0 ? base[0].ts : 0;
  const tMax = base.length > 1 ? base[base.length - 1].ts : tMin;
  const tSpan = tMax - tMin;
  const xOf = (ts: number, i: number) =>
    tSpan > 0 ? box.padL + ((ts - tMin) / tSpan) * plotW : (base.length <= 1 ? box.padL + plotW / 2 : box.padL + (i / (base.length - 1)) * plotW);
  const yOf = (pct: number) => box.padT + plotH - (pct / maxPct) * plotH;

  const enriched = base.map(p => ({
    at: p.at,
    status: p.status,
    ts: p.ts,
    pct: p.pct,
    x: xOf(p.ts, p.i),
    y: p.pct !== null ? yOf(p.pct) : null,
  }));
  const valid = enriched.filter((p): p is { at: string; status: string; ts: number; pct: number; x: number; y: number } => p.pct !== null && p.y !== null);

  const defaultHalfStep = tSpan > 0 ? Math.min(plotW / 2, ((6 * 3600 * 1000) / tSpan) * plotW / 2) : plotW / 2;
  const bands: { status: string; x1: number; x2: number }[] = [];
  enriched.forEach((p, i) => {
    const prevPt = i > 0 ? enriched[i - 1] : null;
    const nextPt = i < enriched.length - 1 ? enriched[i + 1] : null;
    const prevGap = prevPt !== null && (p.ts - prevPt.ts) > GAP_BREAK_MS;
    const nextGap = nextPt !== null && (nextPt.ts - p.ts) > GAP_BREAK_MS;
    const left = prevPt && !prevGap ? (prevPt.x + p.x) / 2 : Math.max(box.padL, p.x - defaultHalfStep);
    const right = nextPt && !nextGap ? (p.x + nextPt.x) / 2 : Math.min(box.W - box.padR, p.x + defaultHalfStep);
    const prevBand = bands.at(-1);
    if (prevBand && prevBand.status === p.status && !prevGap) {
      prevBand.x2 = right;
    } else {
      bands.push({ status: p.status, x1: left, x2: right });
    }
  });

  const segments: string[] = [];
  const gapBridges: { x1: number; y1: number; x2: number; y2: number }[] = [];
  let current: string[] = [];
  let lastValid: { ts: number; x: number; y: number } | null = null;
  enriched.forEach(p => {
    if (p.pct !== null && p.y !== null) {
      if (lastValid !== null && (p.ts - lastValid.ts) > GAP_BREAK_MS) {
        if (current.length > 0) {
          segments.push(current.join(' '));
          current = [];
        }
        gapBridges.push({ x1: lastValid.x, y1: lastValid.y, x2: p.x, y2: p.y });
      }
      current.push(`${p.x.toFixed(1)},${p.y.toFixed(1)}`);
      lastValid = { ts: p.ts, x: p.x, y: p.y };
    } else if (current.length > 0) {
      segments.push(current.join(' '));
      current = [];
    }
  });
  if (current.length > 0) segments.push(current.join(' '));

  return {
    enriched,
    valid,
    bands,
    segments,
    gapBridges,
    prePct,
    endPct,
    maxPct,
    ticks: [0, maxPct / 2, maxPct],
    seenPhases: Array.from(new Set(enriched.map(p => p.status))),
    yOf,
  };
}
