import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { createPublicApi, PublicApiError, type TopicPage } from '../src/lib/api.ts';
import { facetShares, sourceShares } from '../src/lib/chart.ts';
import { dayPath, parseDaySegment, parseMonth, parsePage, parseTopicSegment, topicPath } from '../src/lib/routes.ts';
import { canonicalUrl, homeJsonLd, pageTitle, robotsTxt, sitemapXml, topicDescription, topicJsonLd } from '../src/lib/seo.ts';
import { clip, domainName, domains, formatCompact, formatDate, formatDateTime, formatDuration, formatLongDate, formatNumber, rankMovement } from '../src/lib/text.ts';

/** A topic page as the API returns it. */
function topic(overrides: Partial<TopicPage> = {}): TopicPage {
  return {
    short_id: 'bbbb2222', slug: 'mua-lon-gay-ngap-tp-hcm', name: 'Mưa lớn gây ngập TP.HCM', domain: 'NEWS', rank: 1, previous_rank: 3, pinned: false,
    items: 300, sources: { news: 3, tiktok: 5 }, trend: { status: 'RISING', number: 2, started_at: '2026-12-04T07:00:00Z' }, development: 'Đợt 2: mưa trở lại giờ tan tầm',
    summary: 'Mưa trái mùa gây ngập.', last_seen_at: '2026-12-05T07:00:00Z', created_at: '2026-12-03T10:00:00Z', entities: [],
    sentiment: 'NEGATIVE', trends: [], evidence: [], related: [], redirect_to: null, ...overrides,
  };
}

describe('routes', () => {
  it('builds and parses topic paths', () => {
    assert.equal(topicPath(topic()), '/chu-de/mua-lon-gay-ngap-tp-hcm-bbbb2222');
    assert.deepEqual(parseTopicSegment('mua-lon-gay-ngap-tp-hcm-bbbb2222'), { slug: 'mua-lon-gay-ngap-tp-hcm', shortId: 'bbbb2222' });
    assert.deepEqual(parseTopicSegment('bbbb2222'), { slug: '', shortId: 'bbbb2222' });
    for (const bad of ['mua-lon', 'mua-lon-BBBB2222', 'x-bbbb222', 'x-bbbb22220', '../etc-bbbb222z']) assert.equal(parseTopicSegment(bad), null, bad);
  });

  it('parses day, month and page values', () => {
    assert.equal(dayPath('2026-12-05'), '/ngay/05-12-2026');
    assert.equal(parseDaySegment('05-12-2026'), '2026-12-05');
    assert.equal(parseDaySegment('31-02-2026'), null);
    assert.equal(parseDaySegment('2026-12-05'), null);
    assert.equal(parseMonth('2026-12'), '2026-12');
    assert.equal(parseMonth('2026-13'), null);
    assert.equal(parseMonth(null), null);
    assert.equal(parsePage('3'), 3);
    for (const bad of [null, '0', '-1', '1.5', 'abc', '99999']) assert.equal(parsePage(bad), 1);
  });
});

describe('text', () => {
  it('formats in Vietnam time', () => {
    assert.equal(formatDate('2026-12-04T17:30:00Z'), '05/12/2026');
    assert.equal(formatDateTime('2026-12-05T07:00:00Z'), '14:00, 05/12/2026');
    assert.equal(formatLongDate('2026-12-05T07:00:00Z'), 'Thứ Bảy, 05/12/2026');
  });

  it('formats numbers the Vietnamese way', () => {
    assert.equal(formatNumber(1240), '1.240');
    assert.equal(formatNumber(999), '999');
    assert.equal(formatCompact(1_200_000), '1,2 triệu');
    assert.equal(formatCompact(2_000_000), '2 triệu');
    assert.equal(formatCompact(4300), '4.300');
    assert.deepEqual(formatDuration('2026-12-12T05:00:00Z', '2026-12-13T23:00:00Z'), { value: '42', unit: 'giờ' });
    assert.deepEqual(formatDuration('2026-12-08T11:00:00Z', '2026-12-14T23:00:00Z'), { value: '6,5', unit: 'ngày' });
    assert.deepEqual(formatDuration('2026-12-08T11:00:00Z', '2026-12-18T11:00:00Z'), { value: '10', unit: 'ngày' });
  });

  it('describes rank movement', () => {
    assert.deepEqual(rankMovement(1, 3), { text: '▲ 2', tone: 'up' });
    assert.deepEqual(rankMovement(4, 3), { text: '▼ 1', tone: 'down' });
    assert.deepEqual(rankMovement(2, null), { text: 'Mới', tone: 'new' });
    assert.deepEqual(rankMovement(2, 2), { text: '=', tone: 'same' });
    assert.equal(rankMovement(null, 2), null);
  });

  it('clips at word boundaries and names domains', () => {
    assert.equal(clip('ngắn', 20), 'ngắn');
    const clipped = clip('Mưa trái mùa kéo dài khiến nhiều tuyến đường ngập sâu vào giờ tan tầm', 30);
    assert.ok(clipped.length <= 30 && clipped.endsWith('…') && !clipped.includes(' …'), clipped);
    assert.equal(domainName('SPORTS'), 'Thể thao');
    assert.equal(domainName('UNKNOWN'), null);
    assert.equal(domainName('OTHER'), 'Khác');
    assert.ok(!domains.some(domain => domain.code === 'OTHER'), 'OTHER gets no chip or domain page');
  });
});

describe('chart', () => {
  it('splits source shares to exactly 100 percent', () => {
    const shares = sourceShares({ tiktok: 1, news: 1, facebook: 1, youtube: 0 });
    assert.equal(shares.reduce((sum, share) => sum + share.percent, 0), 100);
    assert.equal(shares.length, 3);
    assert.deepEqual(sourceShares({}), []);
    assert.equal(sourceShares({ news: 3, tiktok: 1 })[0].source, 'news');
  });

  it('gives each part of a topic its percentage and names the rest', () => {
    assert.deepEqual(facetShares([{ share: 0.6 }, { share: 0.25 }]), { percents: [60, 25], rest: 15 });
    assert.deepEqual(facetShares([{ share: 1 / 3 }, { share: 1 / 3 }, { share: 1 / 3 }]), { percents: [34, 33, 33], rest: 0 });
    assert.deepEqual(facetShares([{ share: 0.1 + 0.2 }, { share: 0.7 }]), { percents: [30, 70], rest: 0 });
    assert.deepEqual(facetShares([]), { percents: [], rest: 100 });
  });
});

describe('seo', () => {
  it('builds titles, descriptions, canonicals, sitemap and robots', () => {
    assert.equal(pageTitle('Mưa lớn'), 'Mưa lớn - Trend Gì?');
    assert.match(pageTitle(), /^Trend Gì\?.*Trend Việt Nam/);
    assert.equal(canonicalUrl('https://trendgi.io.vn', '/'), 'https://trendgi.io.vn/');
    assert.equal(canonicalUrl('https://trendgi.io.vn/', '/'), 'https://trendgi.io.vn/');
    assert.equal(canonicalUrl('https://trendgi.io.vn', '/gioi-thieu'), 'https://trendgi.io.vn/gioi-thieu');
    assert.equal(topicDescription(topic()), 'Đợt 2: mưa trở lại giờ tan tầm. Mưa trái mùa gây ngập.');
    assert.match(topicDescription(topic({ development: null, summary: null })), /Mưa lớn gây ngập TP.HCM/);
    const xml = sitemapXml('https://trendgi.io.vn', [{ short_id: 'bbbb2222', slug: 'a&b', updated_at: '2026-12-05T07:00:00Z' }]);
    assert.match(xml, /<loc>https:\/\/trendgi\.io\.vn\/chu-de\/a&amp;b-bbbb2222<\/loc><lastmod>2026-12-05T07:00:00Z<\/lastmod>/);
    assert.match(xml, /<loc>https:\/\/trendgi\.io\.vn\/<\/loc>/);
    assert.equal(robotsTxt('https://trendgi.io.vn'), 'User-agent: *\nAllow: /\n\nSitemap: https://trendgi.io.vn/sitemap.xml\n');
  });

  it('builds home JSON-LD with Trend Gì? site name and square logo', () => {
    const parsed = JSON.parse(homeJsonLd('https://trendgi.io.vn'));
    const website = parsed['@graph'][0];
    const org = parsed['@graph'][1];
    assert.equal(website['@type'], 'WebSite');
    assert.equal(website.name, 'Trend Gì?');
    assert.deepEqual(website.alternateName, ['Trend Gì', 'TrendGi']);
    assert.equal(website.url, 'https://trendgi.io.vn/');
    assert.equal(org['@type'], 'Organization');
    assert.equal(org.name, 'Trend Gì?');
    assert.equal(org.logo.url, 'https://trendgi.io.vn/icon-512.png');
    assert.equal(org.logo.width, 512);
  });

  it('escapes JSON-LD so a name cannot close the script tag', () => {
    const json = topicJsonLd('https://trendgi.io.vn', topic({ name: '</script><b>x' }));
    assert.ok(!json.includes('</script>'));
    const parsed = JSON.parse(json);
    assert.equal(parsed['@graph'][0].headline, '</script><b>x');
  });

  it('never mentions the internal system name', () => {
    const everything = [pageTitle(), pageTitle('x'), topicJsonLd('https://trendgi.io.vn', topic()), sitemapXml('https://trendgi.io.vn', [])].join('\n');
    assert.ok(!/socitrend|khóa luận|đồ án/i.test(everything));
  });
});

describe('api client', () => {
  /** Fake fetch that answers by path. */
  function fakeFetch(routes: Record<string, { status: number; body?: unknown }>) {
    const seen: string[] = [];
    const fetcher = async (input: string) => {
      seen.push(input);
      const path = new URL(input).pathname + new URL(input).search;
      const route = routes[path];
      if (!route) throw new TypeError('connection refused');
      return new Response(JSON.stringify(route.body ?? {}), { status: route.status });
    };
    return { fetcher, seen };
  }

  it('reads data and turns 404 into null for topics', async () => {
    const { fetcher, seen } = fakeFetch({
      '/api/public/v1/rankings/hot?source=tiktok': { status: 200, body: { success: true, data: { kind: 'hot', evaluated_at: null, previous_evaluated_at: null, entries: [] } } },
      '/api/public/v1/topics/ffffffff': { status: 404, body: { success: false } },
      '/api/public/v1/archive?month=2026-12&page=2': { status: 200, body: { success: true, data: { entries: [], page: 2, pages: 2, total: 21 } } },
    });
    const api = createPublicApi('http://server:8080/api/public/v1/', fetcher);
    assert.equal((await api.hotRanking('tiktok', null)).kind, 'hot');
    assert.equal(await api.topic('ffffffff'), null);
    assert.equal((await api.archive('2026-12', 2)).total, 21);
    assert.equal(seen[0], 'http://server:8080/api/public/v1/rankings/hot?source=tiktok');
  });

  it('throws on server errors, bad envelopes and unreachable servers', async () => {
    const { fetcher } = fakeFetch({
      '/api/public/v1/sitemap': { status: 503, body: { success: false } },
      '/api/public/v1/stats/today': { status: 200, body: { success: false } },
    });
    const api = createPublicApi('http://server:8080/api/public/v1', fetcher);
    await assert.rejects(api.sitemap(), (error: unknown) => error instanceof PublicApiError && error.status === 503);
    await assert.rejects(api.todayStats(), PublicApiError);
    await assert.rejects(api.day('2026-12-05', 1), (error: unknown) => error instanceof PublicApiError && error.status === 0);
  });
});
