/**
 * Sidebar of the documentation site (ADR-0054): five sections in reading order.
 *
 * Each page is listed once with its slug (no locale prefix), its Vietnamese label and its English label.
 * `scripts/check-pages.mjs` verifies that every slug here has a Vietnamese page and that no page is missing
 * from the sidebar.
 */

/** @typedef {{ slug: string, vi: string, en: string }} PageEntry */
/** @typedef {{ vi: string, en: string, pages: PageEntry[] }} SectionEntry */

/** @type {SectionEntry[]} */
export const SECTIONS = [
  {
    vi: 'Bắt đầu', en: 'Start here', pages: [
      { slug: 'start/intro', vi: 'TrendGi là gì', en: 'What is TrendGi' },
      { slug: 'start/core-concepts', vi: 'Khái niệm trong 5 phút', en: 'Core concepts in 5 minutes' },
      { slug: 'start/reading-paths', vi: 'Bạn nên đọc phần nào', en: 'Where to start reading' },
    ],
  },
  {
    vi: 'Khái niệm hệ thống', en: 'System concepts', pages: [
      { slug: 'system/entity-map', vi: 'Bản đồ thực thể', en: 'Entity map' },
      { slug: 'system/items', vi: 'Bài: item, observation, document', en: 'Posts: items, observations, documents' },
      { slug: 'system/runs', vi: 'Lượt chạy và nhóm', en: 'Runs and clusters' },
      { slug: 'system/topics', vi: 'Chủ đề', en: 'Topics' },
      { slug: 'system/trends', vi: 'Trend, đợt bùng và câu chuyện', en: 'Trends, waves and stories' },
      { slug: 'system/collection', vi: 'Từ khoá, kênh seed và lượt cào', en: 'Keywords, seed channels and scrape runs' },
      { slug: 'system/manual-actions', vi: 'Thao tác của người', en: 'Human actions' },
    ],
  },
  {
    vi: 'Hướng dẫn người dùng', en: 'User guide', pages: [
      { slug: 'user/tour', vi: 'Đăng nhập và làm quen', en: 'Signing in and a quick tour' },
      { slug: 'user/insights', vi: 'Trang Thống kê', en: 'Insights page' },
      { slug: 'user/trends', vi: 'Danh sách trend', en: 'Trend list' },
      { slug: 'user/trend-detail', vi: 'Đọc một trend', en: 'Reading a trend' },
      { slug: 'user/topics', vi: 'Chủ đề', en: 'Topics' },
      { slug: 'user/items', vi: 'Bài viết', en: 'Source posts' },
      { slug: 'user/marking', vi: 'Ẩn, loại và chấm nhãn', en: 'Hiding, dismissing and labelling' },
      { slug: 'user/public-site', vi: 'Đọc trang công khai Trend Gì', en: 'Reading the Trend Gì public site' },
      { slug: 'user/faq', vi: 'Câu hỏi thường gặp', en: 'FAQ' },
    ],
  },
  {
    vi: 'Hướng dẫn quản trị', en: 'Admin guide', pages: [
      { slug: 'admin/install', vi: 'Cài đặt và chạy local', en: 'Install and run locally' },
      { slug: 'admin/overview', vi: 'Trang tổng quan admin', en: 'Admin overview' },
      { slug: 'admin/scrapers', vi: 'Bộ cào dữ liệu', en: 'Scrapers' },
      { slug: 'admin/targets', vi: 'Từ khoá và kênh seed', en: 'Keywords and seed channels' },
      { slug: 'admin/keyword-proposals', vi: 'Đề xuất từ khoá', en: 'Keyword proposals' },
      { slug: 'admin/processing', vi: 'Xử lý dữ liệu', en: 'Processing pipeline' },
      { slug: 'admin/kafka', vi: 'Đầu vào Kafka và đặt lại offset', en: 'Kafka input and offset reset' },
      { slug: 'admin/documents', vi: 'Bài đã làm sạch', en: 'Documents' },
      { slug: 'admin/processing-config', vi: 'Cấu hình xử lý', en: 'Processing configuration' },
      { slug: 'admin/backtests', vi: 'Kiểm thử lịch sử', en: 'Backtests' },
      { slug: 'admin/cluster-map', vi: 'Bản đồ cụm', en: 'Cluster map' },
      { slug: 'admin/analytics', vi: 'Phân tích và thao tác tay', en: 'Analytics and manual actions' },
      { slug: 'admin/public-site', vi: 'Quản lý trang công khai', en: 'Managing the public site' },
      { slug: 'admin/access', vi: 'Phân quyền', en: 'Access control' },
      { slug: 'admin/backup', vi: 'Sao lưu và khôi phục', en: 'Backup and restore' },
      { slug: 'admin/notifications', vi: 'Thông báo', en: 'Notifications' },
      { slug: 'admin/dev-tools', vi: 'Công cụ Dev', en: 'Dev tools' },
    ],
  },
  {
    vi: 'Cách hệ thống hoạt động', en: 'How it works', pages: [
      { slug: 'concepts/architecture', vi: 'Kiến trúc tổng thể', en: 'Architecture' },
      { slug: 'concepts/pipeline-run', vi: 'Một lượt chạy', en: 'A pipeline run' },
      { slug: 'concepts/ingestion', vi: 'Thu thập và làm sạch', en: 'Collection and cleaning' },
      { slug: 'concepts/selection', vi: 'Chọn bài và giới hạn nguồn', en: 'Selection and source cap' },
      { slug: 'concepts/embedding', vi: 'Vector và lọc lạc đề', en: 'Embeddings and off-query filter' },
      { slug: 'concepts/clustering', vi: 'Gom nhóm', en: 'Clustering' },
      { slug: 'concepts/topic-matching', vi: 'Nối chủ đề', en: 'Topic matching' },
      { slug: 'concepts/llm-analysis', vi: 'LLM phân tích', en: 'LLM analysis' },
      { slug: 'concepts/detection', vi: 'Phát hiện trend', en: 'Trend detection' },
      { slug: 'concepts/lifecycle', vi: 'Vòng đời trend', en: 'Trend lifecycle' },
      { slug: 'concepts/trend-endings', vi: 'Trend kết thúc thế nào', en: 'How trends end' },
      { slug: 'concepts/evaluation', vi: 'Đo chất lượng', en: 'Measuring quality' },
    ],
  },
  {
    vi: 'Tham chiếu', en: 'Reference', pages: [
      { slug: 'reference/processing-config', vi: 'Tham số cấu hình xử lý', en: 'Processing configuration parameters' },
      { slug: 'reference/scraper-config', vi: 'Cấu hình scraper', en: 'Scraper configuration' },
      { slug: 'reference/env', vi: 'Biến môi trường', en: 'Environment variables' },
      { slug: 'reference/codes', vi: 'Bảng mã trạng thái và lý do', en: 'Status and reason codes' },
      { slug: 'reference/run-errors', vi: 'Mã lỗi lượt chạy', en: 'Run error codes' },
      { slug: 'reference/api', vi: 'API', en: 'API' },
      { slug: 'reference/data-model', vi: 'Mô hình dữ liệu MongoDB', en: 'MongoDB data model' },
      { slug: 'reference/glossary', vi: 'Thuật ngữ', en: 'Glossary' },
      { slug: 'reference/adr', vi: 'Danh mục ADR', en: 'ADR index' },
      { slug: 'reference/changelog', vi: 'Lịch sử phiên bản', en: 'Changelog' },
    ],
  },
];

/**
 * Build the Starlight sidebar config from SECTIONS.
 *
 * @returns {import('@astrojs/starlight/types').StarlightUserConfig['sidebar']} Sidebar groups with translated labels.
 */
export function buildSidebar() {
  return SECTIONS.map((section) => ({
    label: section.vi,
    translations: { en: section.en },
    items: section.pages.map((page) => ({ label: page.vi, translations: { en: page.en }, slug: page.slug })),
  }));
}
