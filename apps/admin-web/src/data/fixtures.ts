import { v7 as uuid } from 'uuid';
import { sources, type DemoState, type KeywordProposal, type ProposalStatus, type RunTargetScope, type Source, type TopicAnalysis, type TopicCoherence, type TopicDetection, type Topic, type Trend, type TrendStatus } from './contracts';
import { demoPipelineRuns } from './demo-pipeline';

const names = ['Metro và nhịp sống đô thị', 'Du lịch xanh cuối năm', 'Cà phê Việt và câu chuyện bản địa', 'Thanh toán không tiền mặt', 'Giáo dục kỹ năng số', 'An toàn thông tin cá nhân', 'Chợ phiên của người trẻ', 'Không gian đọc trong thành phố', 'Âm nhạc độc lập', 'Thói quen sống khỏe', 'Giao thông giờ cao điểm', 'Sản phẩm tái chế'];
/**
 * Illustrative detection of a demo topic observation: topics with an open trend stand out from their baseline in recent windows.
 * @param index Topic index in the demo list.
 * @param window Observation index, oldest first.
 * @returns A detection in the live contract shape; topics without coverage stay undecided.
 */
function demoDetection(index: number, window: number): TopicDetection {
  const items = 22 + index * 3 + window * 9;
  if (index === 4 || index === 11 || window === 1) {
    return { decision: 'UNKNOWN', z: null, items, expected: null, baseline_windows: [items - 4, null, null], channels: 12, spread: .7,
      gates: { coverage: 'UNKNOWN', volume: 'TRUE', channels: 'TRUE', coherent: 'TRUE' }, reasons: ['BASELINE_THIN'], window_hours: 6 };
  }
  const trending = ['RISING', 'PEAKED', 'CANDIDATE'].includes(trendStates[index]) && window >= 2;
  const expected = trending ? Math.round(items / 3) : items - 2;
  const z = Number(((items - expected) / Math.sqrt(expected + 1)).toFixed(2));
  return { decision: trending ? 'TRUE' : 'FALSE', z, items, expected,
    baseline_windows: [expected - 2, expected, expected + 3], channels: 10 + index, spread: .72,
    gates: { coverage: 'TRUE', volume: 'TRUE', channels: 'TRUE', coherent: index === 8 ? 'FALSE' : 'TRUE' },
    reasons: index === 8 ? ['FLAGGED_INCOHERENT'] : [trending ? 'ABOVE_THRESHOLD' : 'BELOW_THRESHOLD'], window_hours: 6 };
}

const trendStates: TrendStatus[] = ['RISING', 'RISING', 'PEAKED', 'FALLING', 'CANDIDATE', 'RISING', 'ENDED', 'ARCHIVED', 'DISMISSED', 'PEAKED', 'FALLING', 'CANDIDATE'];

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
  const topics = names.map((name, index) => ({ id: topicIds[index], name, created_at: at(200 + index * 3),
    keywords: name.toLocaleLowerCase('vi').split(' ').filter(word => word.length > 1).slice(0, 6).map((term, k) => ({ term, weight: Number((.5 / (k + 1)).toFixed(3)) })),
    daily: dailyOf(index), size: 0, sources: {} as Partial<Record<Source, number>>, representative_ids: [] as string[], sample_ids: [] as string[], observations: Array.from({ length: 8 }, (_, j) => ({
    id: uuid(), at: at((7 - j) * 6 + index * .2), status: (index === 4 || index === 11 ? 'INSUFFICIENT_DATA' : index === 8 ? 'LOW_POTENTIAL' : index === 2 || index === 9 ? 'STABLE_TOPIC' : 'POTENTIAL_TOPIC') as DemoState['topics'][number]['observations'][number]['status'],
    enough_data: (index === 4 || index === 11 ? 'UNKNOWN' : 'TRUE') as 'TRUE' | 'UNKNOWN', direction: (index === 4 || index === 11 ? 'UNKNOWN' : index === 3 || index === 10 ? 'FALLING' : index === 2 ? 'STABLE' : 'INCREASING') as 'UNKNOWN' | 'FALLING' | 'STABLE' | 'INCREASING',
    items: 22 + index * 3 + j * (index === 3 ? 1 : 9), authors: index === 4 ? null : 12 + j * 4, platforms: index === 4 ? 1 : 3,
    outside_seed_ratio: index === 4 ? null : .32 + j * .04,
    reasons: index === 4 || index === 11 ? ['Not enough comparable observation windows.', 'Coverage is unknown for one source.'] : ['Activity observed across multiple windows.', 'Discussion includes independent authors.'],
    coverage: index === 4 || index === 11 ? 'Insufficient coverage for cross-source comparison.' : 'Three platforms have completed collection in the observation window.',
    detection: demoDetection(index, j),
  })), analysis: demoTopicAnalysis(name, index, at(index * .2)), hidden: null as Topic['hidden'] }));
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
    topic.sources = Object.fromEntries(sources.map(source => [source, topic.daily.reduce((sum, entry) => sum + entry.counts[source], 0)]));
    topic.size = Object.values(topic.sources).reduce((sum, value) => sum + (value ?? 0), 0);
    const members = items.filter(item => item.topic_id === topic.id).map(item => item.id);
    topic.representative_ids = members.slice(0, 3);
    topic.sample_ids = members.slice(3);
  }
  const trends = names.map((name, index) => ({ id: uuid(), topic_id: topicIds[index], title: name, status: trendStates[index], created_at: at(180 + index * 2), updated_at: at(index * .2),
    dismissed_by: null as Trend['dismissed_by'], dismissal: null as Trend['dismissal'], label: null as Trend['label'],
    observations: Array.from({ length: 8 }, (_, j) => ({ at: at((7 - j) * 6 + index * .2), status: j < 2 ? 'CANDIDATE' as const : trendStates[index], detection: demoDetection(index, j), items: 22 + index * 3 + j * 9, sources: { threads: 10 + j * 3, tiktok: 8 + j * 2, youtube: 4 + j, news: j * 3 }, reasons: index === 4 || index === 11 ? ['WAITING_FOR_DATA'] : ['TREND_DETECTED'] })),
    evidence_ids: items.filter(item => item.topic_id === topicIds[index]).slice(0, 4).map(item => item.id),
    analysis: index === 4 || index === 11 ? null : {
      title: name,
      summary: `Thảo luận về ${name.toLocaleLowerCase('vi')} xuất hiện trong nhiều nhóm nội dung. Các quan sát demo minh họa cách hệ thống theo dõi hoạt động và độ lan rộng qua thời gian.`,
      key_events: [`Thảo luận về ${name.toLocaleLowerCase('vi')} bắt đầu tăng mạnh trên nhiều kênh độc lập.`, 'Các bài chia sẻ trải nghiệm và phản hồi cộng đồng xuất hiện dồn dập trong 6 giờ gần nhất.'],
      entities: [name.split(' ').slice(0, 2).join(' '), 'Cộng đồng mạng Việt Nam'],
      sentiment: { positive: index === 5 ? .18 : .52, neutral: index === 5 ? .28 : index % 3 === 0 ? .23 : .38, negative: index === 5 ? .54 : index % 3 === 0 ? .25 : .10 },
      risk: index === 5 ? 'HIGH' as const : index % 3 === 0 ? 'MEDIUM' as const : 'LOW' as const,
      risk_probabilities: index === 5 ? { LOW: .08, MEDIUM: .24, HIGH: .68 } : index % 3 === 0 ? { LOW: .22, MEDIUM: .61, HIGH: .17 } : { LOW: .78, MEDIUM: .17, HIGH: .05 },
      recommendations: ['Monitor changes across subsequent observation windows.', 'Read the original evidence before using analytical conclusions.'],
      generated_at: at(index * .2),
      model: 'Demo analysis · synthetic',
    },
  }));
  const prior = structuredClone(trends[0]);
  prior.id = uuid(); prior.title += ' · Previous episode'; prior.status = 'ENDED'; prior.created_at = at(330); prior.updated_at = at(240);
  if (prior.analysis) prior.analysis.title = prior.title;
  prior.observations = prior.observations.map((o, i) => ({ ...o, at: at(300 - i * 6), status: 'ENDED' }));
  trends.push(prior);
  // Lifecycle v2 demo: the third trend cooled down after a first wave and heated up again, so it keeps its id with wave 2.
  const revived = trends[2] as typeof trends[number] & Pick<Trend, 'wave' | 'waves' | 'share_24h' | 'pre_trend_share' | 'dynamics'>;
  revived.wave = 2;
  revived.share_24h = .034;
  revived.pre_trend_share = .008;
  // Spread numbers as EVALUATE_TRENDS stores them (v0.5 round 3); 8 windows of 6 hours ending now.
  revived.dynamics = { evaluated_at: at(0), window_hours: 6, first_post_at: at(152), first_source: 'news', posts: 186, channels: 41,
    windows: Array.from({ length: 8 }, (_, j) => ({ start: at((8 - j) * 6), posts: [4, 6, 5, 9, 18, 31, 44, 38][j], channels: [3, 4, 4, 6, 10, 15, 19, 17][j], new_channels: [1, 1, 0, 2, 5, 7, 6, 3][j] })),
    outside_seed_share: .62, source_shares: { tiktok: .48, threads: .22, youtube: .18, news: .12 },
    top_channels: [{ channel: 'tiktok:vtv24news', posts: 21 }, { channel: 'news:vnexpress', posts: 14 }, { channel: 'youtube:thanhnien', posts: 9 }], top_channels_share: .24, engagement_change: null };
  revived.waves = [{ wave: 1, started_at: at(150), peak_at: at(132), peak_share: .052 }, { wave: 2, started_at: at(36), peak_at: at(6), peak_share: .041 }];
  revived.observations = revived.observations.map((o, j) => ({ ...o, wave: 2, share_24h: .012 + j * .004 }));
  // Manual review demo: one topic hidden as out of scope, one trend dismissed by a user, one trend confirmed.
  topics[7].hidden = { reason: 'OUT_OF_SCOPE', note: 'Not relevant to the monitored domain.', at: at(3) };
  trends[8].dismissed_by = 'USER';
  trends[8].dismissal = { reason: 'NOT_AN_EVENT', note: '', at: at(2), status_before: 'RISING' };
  trends[0].label = { value: 'CONFIRMED', note: 'Matches news coverage.', at: at(1) };
  const runs = sources.flatMap((source, index) => ['COMPLETED', 'COMPLETED', 'UNKNOWN'].map((state, j) => ({ id: uuid(), command_id: uuid(), scraper_poll_id: j === 2 ? null : uuid(), source, trigger: 'MANUAL' as const, status: state as 'COMPLETED' | 'UNKNOWN', health_status: j === 2 ? null : index === 1 ? 'DEGRADED' as const : 'HEALTHY' as const, config_revision: 1, requested_at: at(j * 12 + index), started_at: at(j * 12 + index), finished_at: at(j * 12 + index - .05), counts: { targets_requested: 3, targets_failed: index === 1 ? 1 : 0, items_published: j === 2 ? 0 : 74 + index * 29 }, error: j === 2 ? { code: 'POLL_UNAVAILABLE', message: 'The outcome could not be confirmed after the scraper restarted.' } : null })));
  return { version: 6, configs, seeds, proposals: demoProposals(topics, at), keywords: sources.filter(s => s !== 'news').flatMap(source => names.slice(0, 5).map((query, index) => ({ id: uuid(), source, query: query.toLocaleLowerCase('vi'), is_active: index !== 4, origin: { type: index === 1 ? 'TOPIC' as const : 'USER' as const, topic_id: index === 1 ? topicIds[1] : null }, created_at: at(120), updated_at: at(1) }))), runs, topics, trends, items, pipelineRuns: demoPipelineRuns(at), updated_at: at(0) };
}

/** Demo search queries per topic, as ANALYZE_TOPICS would propose them for coherent event topics. */
const proposalQueries: Record<number, string[]> = { 0: ['metro số 1 vận hành', 'giờ chạy metro'], 2: ['cà phê muối'], 6: ['chợ phiên cuối tuần'], 7: ['không gian đọc mới mở'] };

/** Synthetic keyword proposals: three pending, one approved and one rejected, all from coherent event topics. */
function demoProposals(topics: DemoState['topics'], at: (hours: number) => string): KeywordProposal[] {
  const runId = uuid(), statuses: ProposalStatus[] = ['PENDING', 'PENDING', 'APPROVED', 'PENDING', 'REJECTED'];
  return Object.entries(proposalQueries).flatMap(([index, queries]) => queries.map(query => ({ index: Number(index), query }))).map(({ index, query }, position) => {
    const status = statuses[position] ?? 'PENDING';
    return { id: uuid(), topic_id: topics[index].id, topic_name: topics[index].analysis?.name ?? topics[index].name, query, status, coherence: 'COHERENT', created_by_run_id: runId,
      created_at: at(6 + position), revision: status === 'PENDING' ? 0 : 1, decided_at: status === 'PENDING' ? null : at(position), keywords: [] };
  });
}

/** Synthetic ANALYZE_TOPICS result: most demo topics are coherent, a few mixed, one flagged incoherent and one not analyzed. */
function demoTopicAnalysis(name: string, index: number, analyzedAt: string): TopicAnalysis | null {
  if (index === 11) return null;
  const coherence: TopicCoherence = index === 8 ? 'INCOHERENT' : index === 3 || index === 10 ? 'MIXED' : 'COHERENT';
  const probabilities = { COHERENT: { COHERENT: .86, MIXED: .11, INCOHERENT: .03 }, MIXED: { COHERENT: .28, MIXED: .57, INCOHERENT: .15 }, INCOHERENT: { COHERENT: .06, MIXED: .24, INCOHERENT: .70 } }[coherence];
  return { name, summary: `Các bài viết minh họa xoay quanh ${name.toLocaleLowerCase('vi')}. Nội dung ghi nhận các mốc cập nhật chính, phản hồi cộng đồng đa nền tảng và những điểm đang thu hút tranh luận trong bản demo.`,
    key_points: [`Tập trung vào diễn biến mới nhất liên quan đến ${name.toLocaleLowerCase('vi')}.`, 'Phản hồi từ báo chí và mạng xã hội cho thấy nhiều góc nhìn trái chiều.', 'Đây là các ý chính minh họa cho bản demo, không phải kết quả của mô hình.'],
    coherence, coherence_probabilities: probabilities, scope: index % 4 === 1 ? 'GENERAL' : 'EVENT', flagged: coherence === 'INCOHERENT', model: 'Demo analysis · synthetic', analyzed_at: analyzedAt };
}
