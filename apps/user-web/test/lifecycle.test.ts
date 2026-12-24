import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { buildLifecycleGeometry, sharedSpan, phasesOfLatestPeriod } from '../src/lib/chart.ts';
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

  it('covers the same days as the daily bars, empty days included', () => {
    // 18:00 UTC on the 13th is already the 14th in Vietnam.
    const span = sharedSpan([{ at: '2026-12-13T18:00:00Z' }], [{ date: '2026-12-11' }, { date: '2026-12-15' }])!;
    assert.deepEqual(span.days, ['2026-12-11', '2026-12-12', '2026-12-13', '2026-12-14', '2026-12-15']);
    const box = { W: 560, H: 195, padL: 42, padR: 14, padT: 14, padB: 26 }, slot = (560 - 42 - 14) / 5;
    const [point] = buildLifecycleGeometry([{ at: '2026-12-13T18:00:00Z', posts: 5, status: 'EMERGING' }], box, span).points;
    assert.ok(Math.abs(point.x - (42 + slot * (3 + 1 / 24))) < 0.01);
    assert.equal(sharedSpan([], []), null);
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
    assert.deepEqual(trendBadge({ trend: { status: 'EMERGING' }, ended_at: null }, now), { text: 'Mới nổi', tone: 'blue' });
    assert.equal(trendBadge({ trend: null, ended_at: '2026-12-11T00:00:00Z' }, now).text, 'Vừa kết thúc');
    assert.equal(trendBadge({ trend: null, ended_at: '2026-12-10T23:59:59Z' }, now).text, 'Đã kết thúc');
    assert.equal(trendBadge({ trend: null }, now).text, 'Đã kết thúc');
  });
});

test('the status steps only count what the latest hot period went through', () => {
  const points = [
    { at: '2026-10-01T00:00:00Z', status: 'RISING' }, { at: '2026-10-02T00:00:00Z', status: 'ENDED' }, { at: '2026-10-10T00:00:00Z', status: 'NONE' },
    { at: '2026-10-20T00:00:00Z', status: 'EMERGING' }, { at: '2026-10-21T00:00:00Z', status: 'FALLING' },
  ];
  assert.deepEqual([...phasesOfLatestPeriod(points, [{ started_at: '2026-10-20T00:00:00Z' }, { started_at: '2026-10-01T00:00:00Z' }])], ['EMERGING', 'FALLING']);
  assert.equal(phasesOfLatestPeriod(points, []).size, 0);
});
