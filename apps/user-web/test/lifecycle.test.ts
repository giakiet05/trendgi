import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { buildLifecycleGeometry } from '../src/lib/chart.ts';

describe('lifecycle chart geometry (plan v0.9.18)', () => {
  it('scales X proportionally to timestamps and splits gaps wider than 12h', () => {
    const geom = buildLifecycleGeometry([
      { at: '2026-12-13T10:00:00Z', share_24h: 0.01, status: 'FALLING' },
      { at: '2026-12-13T16:00:00Z', share_24h: 0.012, status: 'ENDED' },
      // 30-hour gap while ended before revival
      { at: '2026-12-14T22:00:00Z', share_24h: 0.008, status: 'RISING' },
    ], 0.006, 0.003);

    const dxShort = geom.enriched[1].x - geom.enriched[0].x;
    const dxGap = geom.enriched[2].x - geom.enriched[1].x;
    assert.ok(Math.abs(dxGap / dxShort - 5) < 0.05, `expected 30h gap to be ~5x 6h step, got ${dxGap / dxShort}`);
    assert.equal(geom.segments.length, 2);
    assert.equal(geom.gapBridges.length, 1);
    assert.equal(geom.endPct, 0.3);
  });

  it('prefers smoothed_share_24h and skips active-phase 0% clustering misses', () => {
    const geom = buildLifecycleGeometry([
      { at: '2026-12-14T04:00:00Z', share_24h: 0.025, smoothed_share_24h: 0.021, status: 'STABLE' },
      { at: '2026-12-14T10:00:00Z', share_24h: 0, status: 'STABLE' },
      { at: '2026-12-14T16:00:00Z', share_24h: 0.019, status: 'STABLE' },
    ]);

    assert.equal(geom.valid.length, 2);
    assert.ok(Math.abs(geom.valid[0].pct - 2.1) < 1e-6);
    assert.equal(geom.enriched[1].pct, null);
    assert.equal(geom.segments.length, 2);
  });
});
