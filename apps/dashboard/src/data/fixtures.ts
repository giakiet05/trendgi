import { v7 as uuid } from 'uuid';
import { sources, type DemoState, type ProcessorConfig, type Source, type TrendStatus } from './contracts';

const names = ['Metro và nhịp sống đô thị', 'Du lịch xanh cuối năm', 'Cà phê Việt và câu chuyện bản địa', 'Thanh toán không tiền mặt', 'Giáo dục kỹ năng số', 'An toàn thông tin cá nhân', 'Chợ phiên của người trẻ', 'Không gian đọc trong thành phố', 'Âm nhạc độc lập', 'Thói quen sống khỏe', 'Giao thông giờ cao điểm', 'Sản phẩm tái chế'];
const trendStates: TrendStatus[] = ['RISING', 'RISING', 'PEAKED', 'FALLING', 'CANDIDATE', 'RISING', 'ENDED', 'ARCHIVED', 'DISMISSED', 'PEAKED', 'FALLING', 'CANDIDATE'];

/** Create relationally consistent synthetic observations, never live source claims. */
export function createDemoState(clock = new Date()): DemoState {
  const now = clock.getTime();
  const at = (hours: number) => new Date(now - hours * 3600000).toISOString();
  const schedule = { is_enabled: false, timezone: 'Asia/Ho_Chi_Minh', anchor_time: '06:00', interval_minutes: 30 };
  const configs = sources.map(source => ({ source, is_enabled: source !== 'youtube', schedule: { ...schedule }, runtime_overrides: null, revision: 1, created_at: at(336), updated_at: at(2) }));
  const seeds = sources.flatMap((source, s) => Array.from({ length: source === 'news' ? 3 : 4 }, (_, i) => ({
    id: uuid(), source, target_key: source === 'youtube' ? `UC${String(i + 1).padStart(22, '0')}` : source === 'news' ? ['vnexpress', 'tuoitre', 'thanhnien'][i] : `channel_demo_${s}_${i + 1}`,
    display_name: source === 'news' ? ['VnExpress', 'Tuổi Trẻ', 'Thanh Niên'][i] : `Community channel ${i + 1}`,
    is_active: i !== 3, channel_config: source === 'news' ? { publisher_id: ['vnexpress.net', 'tuoitre.vn', 'thanhnien.vn'][i], feed_urls: [['https://vnexpress.net/rss/tin-moi-nhat.rss'], ['https://tuoitre.vn/rss/tin-moi-nhat.rss'], ['https://thanhnien.vn/rss/home.rss']][i], default_timezone: 'Asia/Ho_Chi_Minh' } : source === 'youtube' ? { group: 'community' } : null,
    created_at: at(120 + i), updated_at: at(i + 1),
  })));
  const topicIds = names.map(() => uuid());
  const topics = names.map((name, index) => ({ id: topicIds[index], name, created_at: at(200 + index * 3), observations: Array.from({ length: 8 }, (_, j) => ({
    id: uuid(), at: at((7 - j) * 6 + index * .2), status: (index === 4 || index === 11 ? 'INSUFFICIENT_DATA' : index === 8 ? 'LOW_POTENTIAL' : index === 2 || index === 9 ? 'STABLE_TOPIC' : 'POTENTIAL_TOPIC') as DemoState['topics'][number]['observations'][number]['status'],
    enough_data: (index === 4 || index === 11 ? 'UNKNOWN' : 'TRUE') as 'TRUE' | 'UNKNOWN', direction: (index === 4 || index === 11 ? 'UNKNOWN' : index === 3 || index === 10 ? 'FALLING' : index === 2 ? 'STABLE' : 'INCREASING') as 'UNKNOWN' | 'FALLING' | 'STABLE' | 'INCREASING',
    items: 22 + index * 3 + j * (index === 3 ? 1 : 9), authors: index === 4 ? null : 12 + j * 4, platforms: index === 4 ? 1 : 3,
    outside_seed_ratio: index === 4 ? null : .32 + j * .04,
    reasons: index === 4 || index === 11 ? ['Not enough comparable observation windows.', 'Coverage is unknown for one source.'] : ['Activity observed across multiple windows.', 'Discussion includes independent authors.'],
    coverage: index === 4 || index === 11 ? 'Insufficient coverage for cross-source comparison.' : 'Three platforms have completed collection in the observation window.',
  })) }));
  const items = names.flatMap((name, index) => Array.from({ length: 6 }, (_, i) => {
    const source: Source = sources[(index + i) % 4];
    return { id: uuid(), source, title: i % 3 === 0 ? null : `${name}: góc nhìn ${i + 1}`, text: `Nội dung minh họa về ${name.toLocaleLowerCase('vi')}. Một góc nhìn từ cộng đồng với các câu chuyện, trải nghiệm và thảo luận liên quan. Đây là data tổng hợp dành cho bản demo, không phải bài đăng đã được thu thập.`,
      url: source === 'news' ? 'https://vnexpress.net/' : source === 'threads' ? 'https://www.threads.net/' : source === 'tiktok' ? 'https://www.tiktok.com/' : 'https://www.youtube.com/',
      author: source === 'news' ? 'Tòa soạn minh họa' : `Tác giả demo ${i + 1}`, published_at: i === 5 ? null : at(12 - i + index), collected_at: at(5 - i * .5 + index * .1), topic_id: index === 11 && i > 2 ? null : topicIds[index],
      observations: Array.from({ length: 3 }, (_, o) => ({ at: at(4 - o + index * .1), metrics: { views: source === 'news' ? null : (index + 1) * 1400 + i * 600 + o * 350, likes: source === 'news' ? null : 230 + i * 37 + o * 11, comments: source === 'news' ? null : 16 + i * 4 + o * 3, shares: source === 'news' ? null : i === 0 ? 0 : 8 + o * 2 } })),
      discovery: { method: i % 2 ? 'keyword_search' : 'seed_channel', target: i % 2 ? null : 'channel_demo', query: i % 2 ? name.toLocaleLowerCase('vi') : null }, language: 'vi',
    };
  }));
  const trends = names.map((name, index) => ({ id: uuid(), topic_id: topicIds[index], title: name, status: trendStates[index], created_at: at(180 + index * 2), updated_at: at(index * .2),
    observations: Array.from({ length: 8 }, (_, j) => ({ at: at((7 - j) * 6 + index * .2), status: j < 2 ? 'CANDIDATE' as const : trendStates[index], score: index === 4 || index === 11 || j === 1 ? null : Math.min(96, 28 + (11 - index) * 2 + j * (index === 3 ? 1 : 5)), burst: index === 4 || index === 11 ? null : .68, velocity: index === 4 || index === 11 ? null : .73, spread: index === 4 || index === 11 ? null : .61, items: 22 + index * 3 + j * 9, sources: { threads: 10 + j * 3, tiktok: 8 + j * 2, youtube: 4 + j, news: j * 3 }, reasons: index === 4 || index === 11 ? ['Insufficient history and coverage to calculate a score.'] : ['Illustrative demo score, not an algorithm output.'] })),
    evidence_ids: items.filter(item => item.topic_id === topicIds[index]).slice(0, 4).map(item => item.id),
    analysis: index === 4 || index === 11 ? null : { summary: `Thảo luận về ${name.toLocaleLowerCase('vi')} xuất hiện trong nhiều nhóm nội dung. Các quan sát demo minh họa cách hệ thống theo dõi hoạt động và độ lan rộng qua thời gian.`, sentiment: { positive: index === 5 ? .18 : .52, neutral: index === 5 ? .28 : index % 3 === 0 ? .23 : .38, negative: index === 5 ? .54 : index % 3 === 0 ? .25 : .10 }, risk: index === 5 ? 'HIGH' as const : index % 3 === 0 ? 'MEDIUM' as const : 'LOW' as const, recommendations: ['Monitor changes across subsequent observation windows.', 'Read the original evidence before using analytical conclusions.'], generated_at: at(index * .2), model: 'Demo analysis · synthetic' },
  }));
  const prior = structuredClone(trends[0]);
  prior.id = uuid(); prior.title += ' · Previous episode'; prior.status = 'ENDED'; prior.created_at = at(330); prior.updated_at = at(240);
  prior.observations = prior.observations.map((o, i) => ({ ...o, at: at(300 - i * 6), status: 'ENDED' }));
  trends.push(prior);
  const processorConfig: ProcessorConfig = { id: uuid(), name: 'Default pipeline', revision: 1, schedule: { ...schedule }, filter_config: { require_text: true, reject_advertising: true, max_item_age_hours: 48 }, algorithm_config: { embedding_model: 'Uncalibrated · demo', min_cluster_size: 15, scoring_calibrated: false }, updated_at: at(2) };
  const runs = sources.flatMap((source, index) => ['COMPLETED', 'COMPLETED', 'UNKNOWN'].map((state, j) => ({ id: uuid(), command_id: uuid(), scraper_poll_id: j === 2 ? null : uuid(), source, trigger: 'MANUAL' as const, status: state as 'COMPLETED' | 'UNKNOWN', health_status: j === 2 ? null : index === 1 ? 'DEGRADED' as const : 'HEALTHY' as const, config_revision: 1, requested_at: at(j * 12 + index), started_at: at(j * 12 + index), finished_at: at(j * 12 + index - .05), counts: { targets_requested: 3, targets_failed: index === 1 ? 1 : 0, items_published: j === 2 ? 0 : 74 + index * 29 }, error: j === 2 ? { code: 'POLL_UNAVAILABLE', message: 'The outcome could not be confirmed after the scraper restarted.' } : null })));
  const failedId = uuid();
  return { version: 1, configs, seeds, keywords: sources.filter(s => s !== 'news').flatMap(source => names.slice(0, 5).map((query, index) => ({ id: uuid(), source, query: query.toLocaleLowerCase('vi'), is_active: index !== 4, origin: { type: index === 1 ? 'TOPIC' as const : 'USER' as const, topic_id: index === 1 ? topicIds[1] : null }, created_at: at(120), updated_at: at(1) }))), runs, topics, trends, items, processorConfigs: [processorConfig], processingRuns: [{ id: failedId, processor_config_id: processorConfig.id, config_revision: 1, config_snapshot: structuredClone(processorConfig), batch_id: uuid(), status: 'FAILED', trigger: 'MANUAL', current_step: 'EMBED', created_at: at(1), completed_at: at(.8), offsets: sources.map(source => ({ topic: `raw-${source}`, partition: 0, start_offset: 1200, last_offset: 1449 })), step_attempts: ['VALIDATE', 'QUALITY_FILTER', 'PERSIST_ITEMS', 'EMBED'].map((step, i) => ({ id: uuid(), step, attempt_number: 1, status: i === 3 ? 'FAILED' : 'COMPLETED', started_at: at(1 - i * .03), completed_at: at(.98 - i * .03), error: i === 3 ? 'Simulated inference error; this step can be retried in demo mode.' : null })), item_counts: { input: 1000, accepted: 850, rejected: 150 }, output_counts: null, error: 'Inference temporarily unavailable · demo' }], updated_at: at(0) };
}
