import { v7 as uuid } from 'uuid';
import { sources, type DemoState, type KeywordProposal, type ProposalStatus, type RiskLevel, type RunTargetScope, type Source, type StoryEvent, type Topic, type TopicAnalysis, type TopicDomain, type TopicObservation, type Trend, type TrendStatus } from './contracts';
import { demoPipelineRuns } from './demo-pipeline';

const names = ['Metro và nhịp sống đô thị', 'Du lịch xanh cuối năm', 'Cà phê Việt và câu chuyện bản địa', 'Thanh toán không tiền mặt', 'Giáo dục kỹ năng số', 'An toàn thông tin cá nhân', 'Chợ phiên của người trẻ', 'Không gian đọc trong thành phố', 'Âm nhạc độc lập', 'Thói quen sống khỏe', 'Giao thông giờ cao điểm', 'Sản phẩm tái chế'];
/** Status of each topic's latest trend; null topics never got hot. */
const trendStates: (TrendStatus | null)[] = ['RISING', 'RISING', 'RISING', 'FALLING', null, 'EMERGING', 'ENDED', null, 'DISMISSED', 'FALLING', 'ENDED', null];
const domains: TopicDomain[] = ['NEWS', 'LIFESTYLE', 'LIFESTYLE', 'ECONOMY', 'TECH', 'DRAMA', 'LIFESTYLE', 'OTHER', 'ENTERTAINMENT', 'LIFESTYLE', 'NEWS', 'ECONOMY'];
/** Demo runs per topic, six hours apart. */
const RUNS = 12;

/**
 * Illustrative figures of a topic's runs. A trending topic opens its trend at the fourth run; an ended one cools down
 * two runs before the last. The YouTube crawl of run nine failed for every topic.
 * @param index Topic index in the demo list.
 * @param trendId Trend the runs belong to, or null when the topic never got hot.
 * @param at Timestamp of a moment some hours ago.
 */
function demoObservations(index: number, trendId: string | null, at: (hours: number) => string): TopicObservation[] {
  const status = trendStates[index], count = (run: number) => {
    if (!status) return 8 + index + (run % 3);
    if (status === 'ENDED') return run < 6 ? 30 + run * 12 : Math.max(6, 90 - (run - 5) * 18);
    if (status === 'FALLING') return run < 7 ? 34 + run * 12 : 106 - (run - 6) * 9;
    return 28 + index * 2 + run * 11;
  };
  return Array.from({ length: RUNS }, (_, run) => {
    const posts = count(run), previous = run >= 4 ? count(run - 4) : Math.max(4, Math.round(count(0) / 2)), open = Boolean(trendId) && run >= (status === 'EMERGING' ? RUNS - 2 : 3);
    const ended = status === 'ENDED' && run >= RUNS - 2;
    return { id: uuid(), at: at((RUNS - 1 - run) * 6 + index * .1), posts_24h: posts, previous_posts_24h: previous, channels_24h: Math.max(3, Math.round(posts * .6)),
      sources_24h: { threads: Math.round(posts * .45), tiktok: Math.round(posts * .3), youtube: run === 8 ? 0 : Math.round(posts * .1), news: Math.round(posts * .15) },
      posts: 40 + index * 6 + run * 14, down_sources: run === 8 ? { youtube: 'NO_CRAWL' as const } : {}, trend_id: open && !(ended && run === RUNS - 1) ? trendId : null,
      trend_status: !open || (ended && run === RUNS - 1) ? null : ended ? 'ENDED' as const : status === 'EMERGING' || run < 7 ? 'EMERGING' as const : posts < previous ? 'FALLING' as const : 'RISING' as const, low_streak: open ? (posts < 20 ? 1 : 0) : null,
      opening: open ? null : { opens: false, reason: status ? 'few_posts' as const : index === 4 ? 'few_sources' as const : 'few_posts' as const, threshold: 40, growth: null } };
  });
}

/** Developments of a demo story over three days. */
function demoEvents(name: string, at: (hours: number) => string): StoryEvent[] {
  const day = (hours: number) => new Date(Date.parse(at(hours)) + 7 * 3600000).toISOString().slice(0, 10), first = uuid(), second = uuid();
  return [
    { id: uuid(), original: null, date: day(60), text: `Thảo luận về ${name.toLocaleLowerCase('vi')} bắt đầu xuất hiện trên nhiều kênh độc lập.`, major: true, first_seen_run_id: first, first_seen_at: at(54) },
    { id: uuid(), original: null, date: day(36), text: 'Báo chí đưa tin, cộng đồng chia sẻ trải nghiệm.', major: false, first_seen_run_id: first, first_seen_at: at(30) },
    { id: uuid(), original: null, date: null, text: 'Nhiều ý kiến trái chiều được bàn luận trong các nhóm.', major: false, first_seen_run_id: second, first_seen_at: at(1) },
  ];
}

/** Synthetic analysis of a confirmed demo topic; topic 9 waits for its grades, topic 11 was never written. */
function demoAnalysis(name: string, index: number, analyzedAt: string): TopicAnalysis | null {
  if (index === 11) return null;
  const graded = index !== 9, risk: RiskLevel = index === 5 ? 'HIGH' : index % 3 === 0 ? 'MEDIUM' : 'LOW', lower = name.toLocaleLowerCase('vi');
  return { summary: `Các bài viết minh họa xoay quanh ${lower}. Nội dung ghi nhận các mốc cập nhật chính và phản hồi của cộng đồng trên nhiều nền tảng trong bản demo.`,
    entities: [name.split(' ').slice(0, 2).join(' '), 'Cộng đồng mạng Việt Nam'], selected_posts: [], development: `Thảo luận về ${lower} tiếp tục lan rộng.`,
    marketing: { stance: index === 5 ? 'AVOID' : index % 3 === 0 ? 'CAUTIOUS' : 'RIDE', rationale: 'Nội dung minh họa cho bản demo.', actions: ['Đọc bài gốc trước khi làm nội dung ăn theo.'] },
    social_management: { stance: index === 5 ? 'WATCH' : 'MONITOR', rationale: 'Nội dung minh họa cho bản demo.', actions: ['Theo dõi các lần chạy tiếp theo.'] },
    sentiment: graded ? index === 5 ? 'NEGATIVE' : index % 3 === 0 ? 'NEUTRAL' : 'POSITIVE' : null, risk: graded ? risk : null, risk_reason: 'Nội dung minh họa, không có tranh cãi thật.', review_status: graded ? 'OK' : 'PENDING', model: 'Demo analysis, synthetic', analyzed_at: analyzedAt };
}

/** Create relationally consistent synthetic observations, never live source claims. */
export function createDemoState(clock = new Date()): DemoState {
  const now = clock.getTime();
  const at = (hours: number) => new Date(now - hours * 3600000).toISOString();
  const schedule = { is_enabled: false, timezone: 'Asia/Ho_Chi_Minh', anchor_time: '06:00', interval_minutes: 30 };
  const configs = sources.map(source => ({ source, is_enabled: source !== 'youtube', schedule: { ...schedule, target_scope: (source === 'news' ? 'SEEDS' : 'ALL') as RunTargetScope }, runtime_overrides: null, revision: 1, created_at: at(336), updated_at: at(2) }));
  const seeds = sources.flatMap((source, s) => Array.from({ length: source === 'news' ? 3 : 4 }, (_, i) => ({
    id: uuid(), source, target_key: source === 'youtube' ? `UC${String(i + 1).padStart(22, '0')}` : source === 'news' ? ['vnexpress', 'tuoitre', 'thanhnien'][i] : `channel_demo_${s}_${i + 1}`,
    display_name: source === 'news' ? ['VnExpress', 'Tuổi Trẻ', 'Thanh Niên'][i] : `Community channel ${i + 1}`,
    is_active: i !== 3, channel_config: source === 'news' ? { publisher_id: ['vnexpress.net', 'tuoitre.vn', 'thanhnien.vn'][i], feed_urls: [['https://vnexpress.net/rss/tin-moi-nhat.rss'], ['https://tuoitre.vn/rss/tin-moi-nhat.rss'], ['https://thanhnien.vn/rss/home.rss']][i], default_timezone: 'Asia/Ho_Chi_Minh' } : source === 'youtube' ? { group: 'community' } : null,
    created_at: at(120 + i), updated_at: at(i + 1),
  })));
  const topicIds = names.map(() => uuid());
  // Seven local (UTC+7) publication days ending today; shares give each topic a stable source mix.
  const days = Array.from({ length: 7 }, (_, d) => new Date(now + 7 * 3600000 - (6 - d) * 86400000).toISOString().slice(0, 10));
  const shares: Record<Source, number> = { threads: 1, tiktok: .8, youtube: .35, news: .6, facebook: .5 };
  const dailyOf = (index: number) => days.map((date, d) => ({ date, counts: Object.fromEntries(sources.map(source => [source,
    source === 'news' && index % 4 === 1 ? 0 : Math.round((6 + index * 2) * (1 + d * (index % 3 === 0 ? .35 : .08)) * shares[source])])) as Record<Source, number> }));
  const trendIds = names.map((_, index) => trendStates[index] ? uuid() : null);
  const topics: Topic[] = names.map((name, index) => ({ id: topicIds[index], name, name_override: null, subject: index === 11 ? null : name, matter: index === 11 ? null : `Thảo luận quanh ${name.toLocaleLowerCase('vi')}`,
    domain: index === 11 ? null : domains[index], domain_override: null, confirmed: index !== 11, archived: false, created_at: at(200 + index * 3), last_seen_at: at(index * .1), lifecycle_status: 'ACTIVE',
    size: 0, sources: {}, clusters: 1, daily: dailyOf(index), representative_ids: [], sample_ids: [], anchor_ids: [], observations: demoObservations(index, trendIds[index], at), analysis: demoAnalysis(name, index, at(index * .1)),
    events: index === 11 ? [] : demoEvents(name, at), deleted_events: [], hidden: null, removed: null, reanalyze_requested_at: null, embedding_model: 'demo', engagement: null, dynamics: null, top_comments: [], facets: [], facets_kind: 'NOT_ASKED', facets_other_size: 0, facets_off_topic_size: 0 }));
  const items = names.flatMap((name, index) => Array.from({ length: 6 }, (_, i) => {
    const source: Source = sources[(index + i) % 4];
    return { id: uuid(), source, title: i % 3 === 0 ? null : `${name}: góc nhìn ${i + 1}`, text: `Nội dung minh họa về ${name.toLocaleLowerCase('vi')}. Một góc nhìn từ cộng đồng với các câu chuyện, trải nghiệm và thảo luận liên quan. Đây là data tổng hợp dành cho bản demo, không phải bài đăng đã được thu thập.`,
      url: source === 'news' ? 'https://vnexpress.net/' : source === 'threads' ? 'https://www.threads.net/' : source === 'tiktok' ? 'https://www.tiktok.com/' : 'https://www.youtube.com/',
      author: source === 'news' ? 'Tòa soạn minh họa' : `Tác giả demo ${i + 1}`, published_at: i === 5 ? null : at(12 - i + index), collected_at: at(5 - i * .5 + index * .1), topic_id: index === 11 && i > 2 ? null : topicIds[index],
      observations: Array.from({ length: 3 }, (_, o) => ({ at: at(4 - o + index * .1), metrics: { views: source === 'news' ? null : (index + 1) * 1400 + i * 600 + o * 350, likes: source === 'news' ? null : 230 + i * 37 + o * 11, comments: source === 'news' ? null : 16 + i * 4 + o * 3, shares: source === 'news' ? null : i === 0 ? 0 : 8 + o * 2 } })),
      discovery: { method: i % 2 ? 'keyword_search' : 'seed_channel', target: i % 2 ? null : 'channel_demo', query: i % 2 ? name.toLocaleLowerCase('vi') : null }, language: 'vi',
    };
  }));
  for (const topic of topics) {
    topic.sources = Object.fromEntries(sources.map(source => [source, topic.daily.reduce((sum, entry) => sum + (entry.counts[source] ?? 0), 0)]));
    topic.size = Object.values(topic.sources).reduce((sum, value) => sum + (value ?? 0), 0);
    const members = items.filter(item => item.topic_id === topic.id).map(item => item.id);
    topic.representative_ids = members.slice(0, 3);
    topic.sample_ids = members.slice(3);
    topic.anchor_ids = topic.analysis ? members.slice(0, 2) : [];
    if (topic.analysis) topic.analysis.selected_posts = members.slice(0, 2).map((id, order) => ({ item_id: id, source: items.find(item => item.id === id)!.source, display_title: `${topic.name}: bài tiêu biểu ${order + 1}` }));
  }
  // Only the first topic is large enough to have parts; the last one still waits for its summary.
  const large = topics[0], sized = (share: number) => Math.round(large.size * share);
  large.facets_kind = 'EVENT';
  large.facets = [
    { name: 'Trải nghiệm', summary: 'Nhiều người kể lại trải nghiệm của mình và chia sẻ hình ảnh.', share: .3 },
    { name: 'Chi phí', summary: 'Giá cả được bàn nhiều nhất, có ý kiến cho là cao hơn năm trước.', share: .5 },
    { name: 'An toàn', summary: null, share: .05 },
  ].map((part, index) => ({ ...part, id: uuid(), description: `Bài về ${part.name.toLocaleLowerCase('vi')}`, size: sized(part.share), new_24h: 3 - index, last_seen_at: at(index), representative_ids: part.summary ? large.representative_ids.slice(index, index + 1) : [] }));
  large.facets_other_size = large.size - large.facets.reduce((sum, facet) => sum + facet.size, 0);
  const trends: Trend[] = topics.flatMap((topic, index) => {
    const id = trendIds[index], status = trendStates[index];
    if (!id || !status) return [];
    const observations = topic.observations.filter(run => run.trend_id === id), last = observations.at(-1)!, peak = observations.reduce((best, run) => run.posts_24h > best.posts_24h ? run : best);
    const closed = status === 'ENDED' || status === 'DISMISSED';
    return [{ id, topic_id: topic.id, name: topic.name, summary: topic.analysis?.summary ?? null, domain: topic.domain, sentiment: topic.analysis?.sentiment ?? null, risk: topic.analysis?.risk ?? null, status,
      started_at: observations[0].at, updated_at: last.at, observed_at: last.at, ended_at: closed ? last.at : null, end_reason: status === 'ENDED' ? 'COOLED_DOWN' as const : null, open_reason: 'confirmed' as const, open_threshold: 40,
      posts_24h: last.posts_24h, previous_posts_24h: last.previous_posts_24h, channels_24h: last.channels_24h, sources_24h: last.sources_24h, peak_posts: peak.posts_24h, peak_at: peak.at, low_streak: last.low_streak ?? 0,
      observations, dismissed_by: null, dismissal: null, label: null }];
  });
  // The first topic was hot once before: a topic that heats up again gets a new trend.
  trends.push({ ...structuredClone(trends[0]), id: uuid(), status: 'ENDED', started_at: at(180), ended_at: at(110), updated_at: at(110), observed_at: at(110), end_reason: 'COOLED_DOWN', posts_24h: 12, previous_posts_24h: 24, peak_posts: 74, peak_at: at(150), low_streak: 8, observations: [] });
  topics[2].dynamics = { evaluated_at: at(0), window_hours: 6, first_post_at: at(152), first_source: 'news', posts: 186, channels: 41,
    windows: Array.from({ length: 8 }, (_, j) => ({ start: at((8 - j) * 6), posts: [4, 6, 5, 9, 18, 31, 44, 38][j], channels: [3, 4, 4, 6, 10, 15, 19, 17][j], new_channels: [1, 1, 0, 2, 5, 7, 6, 3][j] })),
    outside_seed_share: .62, source_shares: { tiktok: .48, threads: .22, youtube: .18, news: .12 },
    top_channels: [{ channel: 'tiktok:vtv24news', posts: 21 }, { channel: 'news:vnexpress', posts: 14 }], top_channels_share: .24, engagement_change: null };
  // Manual review demo: one topic hidden as out of scope, one trend dismissed by a user, one trend confirmed.
  topics[7].hidden = { reason: 'OUT_OF_SCOPE', note: 'Not relevant to the monitored domain.', at: at(3) };
  const dismissed = trends.find(trend => trend.status === 'DISMISSED')!;
  dismissed.dismissed_by = 'USER';
  dismissed.dismissal = { reason: 'NOT_AN_EVENT', note: '', at: at(2), status_before: 'RISING' };
  trends[0].label = { value: 'CONFIRMED', note: 'Matches news coverage.', at: at(1) };
  const runs = sources.flatMap((source, index) => ['COMPLETED', 'COMPLETED', 'UNKNOWN'].map((state, j) => ({ id: uuid(), command_id: uuid(), scraper_poll_id: j === 2 ? null : uuid(), source, trigger: 'MANUAL' as const, status: state as 'COMPLETED' | 'UNKNOWN', health_status: j === 2 ? null : index === 1 ? 'DEGRADED' as const : 'HEALTHY' as const, config_revision: 1, requested_at: at(j * 12 + index), started_at: at(j * 12 + index), finished_at: at(j * 12 + index - .05), counts: { targets_requested: 3, targets_failed: index === 1 ? 1 : 0, items_published: j === 2 ? 0 : 74 + index * 29 }, error: j === 2 ? { code: 'POLL_UNAVAILABLE', message: 'The outcome could not be confirmed after the scraper restarted.' } : null })));
  return { version: 7, configs, seeds, proposals: demoProposals(topics, at), keywords: sources.filter(s => s !== 'news').flatMap(source => names.slice(0, 5).map((query, index) => ({ id: uuid(), source, query: query.toLocaleLowerCase('vi'), is_active: index !== 4, origin: { type: index === 1 ? 'TOPIC' as const : 'USER' as const, topic_id: index === 1 ? topicIds[1] : null }, created_at: at(120), updated_at: at(1) }))), runs, topics, trends, items, pipelineRuns: demoPipelineRuns(at), updated_at: at(0) };
}

/** Demo search queries per topic, as ANALYZE_TOPICS would propose them for confirmed topics. */
const proposalQueries: Record<number, string[]> = { 0: ['metro số 1 vận hành', 'giờ chạy metro'], 2: ['cà phê muối'], 6: ['chợ phiên cuối tuần'], 7: ['không gian đọc mới mở'] };

/** Synthetic keyword proposals: three pending, one approved and one rejected. */
function demoProposals(topics: DemoState['topics'], at: (hours: number) => string): KeywordProposal[] {
  const runId = uuid(), statuses: ProposalStatus[] = ['PENDING', 'PENDING', 'APPROVED', 'PENDING', 'REJECTED'];
  return Object.entries(proposalQueries).flatMap(([index, queries]) => queries.map(query => ({ index: Number(index), query }))).map(({ index, query }, position) => {
    const status = statuses[position] ?? 'PENDING';
    return { id: uuid(), topic_id: topics[index].id, topic_name: topics[index].name, query, status, created_by_run_id: runId,
      created_at: at(6 + position), revision: status === 'PENDING' ? 0 : 1, decided_at: status === 'PENDING' ? null : at(position), keywords: [] };
  });
}
