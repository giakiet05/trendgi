import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { buildLifecycleGeometry } from '../src/lib/chart.ts';
import { trendBadge } from '../src/lib/text.ts';

describe('activity curve geometry', () => {
  it('scales X with time and breaks the line where a run is missing', () => {
    const geometry = buildLifecycleGeometry([
      { at: '2026-12-13T10:00:00Z', posts: 60, status: 'FALLING' },
      { at: '2026-12-13T16:00:00Z', posts: 15, status: 'ENDED' },
      { at: '2026-12-14T22:00:00Z', posts: 80, status: 'RISING' },
    ]);
    const [first, second, third] = geometry.points;
    assert.ok(Math.abs((third.x - second.x) / (second.x - first.x) - 5) < 0.05);
    assert.equal(geometry.segments.length, 2);
    assert.equal(geometry.gapBridges.length, 1);
    assert.deepEqual(geometry.bands.map(band => band.status), ['FALLING', 'ENDED', 'RISING']);
  });

  it('merges neighbouring runs of one status and keeps whole ticks', () => {
    const geometry = buildLifecycleGeometry([
      { at: '2026-12-14T04:00:00Z', posts: 0, status: 'NONE' },
      { at: '2026-12-14T10:00:00Z', posts: 41, status: 'RISING' },
      { at: '2026-12-14T16:00:00Z', posts: 30, status: 'RISING' },
    ]);
    assert.deepEqual(geometry.bands.map(band => band.status), ['NONE', 'RISING']);
    assert.equal(geometry.bands[0].x2, geometry.bands[1].x1);
    assert.deepEqual(geometry.ticks, [0, 21, 42]);
    assert.equal(geometry.points[0].y, geometry.yOf(0));
  });

  it('handles one point and none', () => {
    assert.equal(buildLifecycleGeometry([{ at: '2026-12-14T04:00:00Z', posts: 5, status: 'NONE' }]).segments.length, 1);
    assert.deepEqual(buildLifecycleGeometry([]).segments, []);
  });
});

describe('trend badge', () => {
  const now = Date.parse('2026-12-14T00:00:00Z');
  it('says a trend just ended for three days', () => {
    assert.equal(trendBadge({ trend: { status: 'RISING' }, ended_at: null }, now).text, 'Đang lên');
    assert.equal(trendBadge({ trend: null, ended_at: '2026-12-11T00:00:00Z' }, now).text, 'Vừa kết thúc');
    assert.equal(trendBadge({ trend: null, ended_at: '2026-12-10T23:59:59Z' }, now).text, 'Đã kết thúc');
    assert.equal(trendBadge({ trend: null }, now).text, 'Đã kết thúc');
  });
});
