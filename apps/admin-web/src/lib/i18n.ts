import { useSyncExternalStore } from 'react';
import { VI_EXTENDED } from './i18n-vi';
import { VI_PUBLIC_SITE } from './i18n-vi-public-site';
import { VI_DOMAINS } from './i18n-vi-domains';
import { VI_ENGAGEMENT } from './i18n-vi-engagement';

/** Supported Dashboard interface languages (plan v0.9 3.21). */
export type Locale = 'en' | 'vi';

const STORAGE_KEY = 'thesis.dashboard.locale';

/** Core Vietnamese overrides keyed by canonical English UI strings. */
const VI_CORE: Record<string, string> = {
  // Navigation & shell
  'Overview': 'Tổng quan',
  'Analysis': 'Phân tích',
  'Insights': 'Thống kê',
  'Topics': 'Chủ đề',
  'Trends': 'Xu hướng',
  'Items': 'Bài viết',
  'Collection': 'Thu thập',
  'Scrapers': 'Bộ cào dữ liệu',
  'Keyword proposals': 'Đề xuất từ khoá',
  'Processing': 'Xử lý',
  'Runs': 'Lượt chạy',
  'Kafka input': 'Đầu vào Kafka',
  'Documents': 'Tài liệu',
  'Configuration': 'Cấu hình',
  'Backtests': 'Kiểm thử lịch sử',
  'System': 'Hệ thống',
  'Settings': 'Cài đặt',
  'Access': 'Phân quyền',
  'Backup': 'Sao lưu & Khôi phục',
  'Notifications': 'Thông báo',
  'Dev tools': 'Công cụ Dev',
  'Navigation': 'Điều hướng',
  'Operator pages': 'Các trang quản trị',
  'Skip to content': 'Bỏ qua tới nội dung',
  'Open menu': 'Mở menu',
  'Version': 'Phiên bản',
  'Sign in': 'Đăng nhập',
  'Sign out': 'Đăng xuất',
  'Sign-in off': 'Đã tắt đăng nhập',
  'Admin': 'Quản trị',
  'Viewer': 'Người xem',
  'Signed in with Google': 'Đăng nhập bằng Google',
  'Checking sign-in…': 'Đang kiểm tra đăng nhập…',
  'Data': 'Dữ liệu',
  'Live': 'Trực tiếp',
  'Offline': 'Ngoại tuyến',
  'Connecting…': 'Đang kết nối…',
  'Reconnecting…': 'Đang kết nối lại…',
  'Demo data': 'Dữ liệu mẫu',
  'Live API': 'Dữ liệu thật',
  'Switch to dark mode': 'Chuyển sang giao diện tối',
  'Switch to light mode': 'Chuyển sang giao diện sáng',
  'Switch interface language': 'Chuyển ngôn ngữ giao diện',
  'Viewing backtest series': 'Đang xem chuỗi backtest',
  'not live data.': 'không phải dữ liệu trực tiếp.',

  // Common UI
  'Loading data…': 'Đang tải dữ liệu…',
  'Not available': 'Chưa có dữ liệu',
  'Try changing the filters or check again later.': 'Thử đổi bộ lọc hoặc kiểm tra lại sau.',
  'Request failed': 'Yêu cầu thất bại',
  'Configuration changed': 'Cấu hình đã thay đổi',
  'Try again': 'Thử lại',
  'Previous': 'Trước',
  'Next': 'Sau',
  'Close': 'Đóng',
  '{count} records · Page {page}/{total}': '{count} bản ghi · Trang {page}/{total}',

  // Status & badge labels
  'Confirmed': 'Đã xác nhận',
  'False alarm': 'Báo động giả',
  'Hidden': 'Đã ẩn',
  'Rising': 'Đang tăng',
  'Peaked': 'Đạt đỉnh',
  'Falling': 'Hạ nhiệt',
  'Candidate': 'Ứng viên',
  'Ended': 'Đã kết thúc',
  'Dismissed': 'Đã bỏ qua',
  'Archived': 'Đã lưu trữ',
  'Insufficient data': 'Chưa đủ dữ liệu',
  'Low potential': 'Tiềm năng thấp',
  'Stable': 'Ổn định',
  'Potential topic': 'Chủ đề tiềm năng',
  'Pausing': 'Đang tạm dừng',
  'Paused': 'Đã tạm dừng',
  'Resuming': 'Đang tiếp tục',
  'Cancelling': 'Đang huỷ',
  'Cancelled': 'Đã huỷ',
  'Queued': 'Đang chờ',
  'Running': 'Đang chạy',
  'Completed': 'Hoàn tất',
  'Failed': 'Thất bại',
  'Unknown': 'Không rõ',
  'Healthy': 'Ổn định',
  'Degraded': 'Suy giảm',
  'Down': 'Ngừng hoạt động',
  'Ready': 'Sẵn sàng',
  'Not ready': 'Chưa sẵn sàng',
  'Unreachable': 'Không kết nối được',
  'Low': 'Thấp',
  'Medium': 'Trung bình',
  'High': 'Cao',
  'Coherent': 'Đồng nhất',
  'Mixed': 'Hỗn hợp',
  'Incoherent': 'Rời rạc',
  'On story': 'Đúng mạch chuyện',
  'Drifted': 'Lệch mạch',
  'Absorbed': 'Bị nuốt',
  'Should ride': 'Nên bắt trend',
  'Cautious': 'Cẩn trọng',
  'Avoid': 'Nên tránh',
  'Monitor': 'Theo dõi',
  'Watch closely': 'Theo dõi sát',
  'Intervene': 'Cần can thiệp',
  'Event': 'Sự kiện',
  'General': 'Chủ đề chung',
  'Commercial': 'Thương mại',
  'Chit-chat': 'Tán gẫu',
  'Noise': 'Nhiễu',
  'Sufficient data': 'Đủ dữ liệu',
  'Insufficient': 'Chưa đủ',
  'User': 'Người dùng',
  'Topic': 'Chủ đề',
  'Pending': 'Chờ duyệt',
  'Approved': 'Đã duyệt',
  'Rejected': 'Từ chối',
  'Expired': 'Hết hạn',
  'Succeeded': 'Thành công',
  'Skipped': 'Bỏ qua',
  'Active': 'Đang hoạt động',

  // Trends list & detail
  'Open trends': 'Xu hướng đang mở',
  'All statuses': 'Mọi trạng thái',
  'Dismissed by user': 'Người dùng đã bỏ qua',
  'Trend not found': 'Không tìm thấy xu hướng',
  'The trend may have been archived, or it belonged to a demo dataset that was reset.': 'Xu hướng có thể đã được lưu trữ hoặc thuộc tập dữ liệu mẫu đã bị đặt lại.',
  'Last observed {time} (UTC+7)': 'Quan sát gần nhất {time} (UTC+7)',
  'Unusual activity': 'Mức độ bất thường',
  'Posts in the last {hours}h': 'Bài viết trong {hours} giờ qua',
  'Usual for this time: {value}': 'Mức thường lệ cùng khung giờ: {value}',
  'Spread': 'Độ lan toả',
  '{count} channels': '{count} kênh',
  '{count} platforms in the latest window': '{count} nền tảng ở cửa sổ gần nhất',
  'Risk level': 'Mức độ rủi ro',
  'From the analysis': 'Từ kết quả phân tích',
  'Risk undecided': 'Chưa xác định rủi ro',
  'Not analyzed yet': 'Chưa phân tích',
  'Unusual activity across windows': 'Độ bất thường theo từng cửa sổ',
  'How far each window rose above its usual level (z-score); gaps are windows without enough baseline history.': 'Mức tăng vượt ngưỡng bình thường của từng cửa sổ (z-score); khoảng trống là cửa sổ chưa đủ lịch sử nền.',
  'Source distribution': 'Phân bổ nguồn',
  'Posts over the whole episode': 'Bài viết trong toàn đợt xu hướng',
  'Posts in the latest window': 'Bài viết trong cửa sổ gần nhất',
  'Collection covers selected channels and keywords, not whole platforms.': 'Dữ liệu thu thập theo kênh hạt giống và từ khoá đã chọn, không phải toàn bộ nền tảng.',
  'Summary and analysis': 'Tóm tắt và phân tích',
  'The model returned no summary for this trend.': 'Mô hình không trả về tóm tắt cho xu hướng này.',
  'Positive': 'Tích cực',
  'Neutral': 'Trung tính',
  'Negative': 'Tiêu cực',
  'Risk probabilities': 'Xác suất mức rủi ro',
  'Story alignment': 'Độ bám mạch câu chuyện',
  'Key events': 'Diễn biến chính',
  'Entities': 'Thực thể nổi bật',
  'Suggested actions': 'Hành động đề xuất',
  'Marketing': 'Marketing',
  'Social management': 'Quản lý xã hội',
  'Recommended to ride this trend': 'Nên khai thác bắt trend',
  'Proceed with caution': 'Nên cẩn trọng khi tiếp cận',
  'Avoid for brand safety': 'Nên tránh để bảo vệ thương hiệu',
  'Routine monitoring': 'Theo dõi thông thường',
  'Early warning / intervention needed': 'Cần cảnh báo và can thiệp sớm',
  '{pct}% confidence': 'Độ tin cậy {pct}%',
  'No guidance available for this audience.': 'Chưa có hướng dẫn cho nhóm đối tượng này.',
  'Analysis unavailable': 'Chưa có phân tích',
  'Sentiment and risk are not inferred when analysis is unavailable.': 'Không suy diễn cảm xúc và rủi ro khi chưa có kết quả phân tích.',
  'TOPIC WHEN THE TREND OPENED': 'CHỦ ĐỀ LÚC MỞ XU HƯỚNG',
  'now': 'hiện tại',
  'The topic changed after this trend opened, so its current name and summary may describe something else.': 'Chủ đề đã thay đổi sau khi xu hướng mở, nên tên và tóm tắt hiện tại có thể mô tả chuyện khác.',
  'Story timeline': 'Dòng thời gian diễn biến',
  'Waves': 'Các đợt bùng phát',
  'Evidence': 'Bài viết bằng chứng',
  'Posts selected as evidence for this episode.': 'Các bài viết đại diện được chọn làm bằng chứng cho đợt xu hướng này.',
  'Other episodes of this topic': 'Các đợt xu hướng khác của chủ đề này',
  'No other episodes': 'Chưa có đợt nào khác',
  'No trends match': 'Không có xu hướng nào khớp bộ lọc',
  'Try clearing a filter, or wait for the next evaluation run.': 'Thử xoá bộ lọc hoặc chờ lượt đánh giá tiếp theo.',

  // Topics
  'Topic not found': 'Không tìm thấy chủ đề',
  'Keywords': 'Từ khoá',
  'Key points': 'Ý chính',
  'Suggested search queries': 'Từ khoá tìm kiếm đề xuất',
  'Analysis history': 'Lịch sử phân tích',
  'No topics match': 'Không có chủ đề nào khớp bộ lọc',
};

/** Combined Vietnamese dictionary: core curated labels override extended page translations. */
const VI: Record<string, string> = { ...VI_EXTENDED, ...VI_PUBLIC_SITE, ...VI_DOMAINS, ...VI_ENGAGEMENT, ...VI_CORE };

let currentLocale: Locale = readStoredLocale();
const listeners = new Set<() => void>();

/** Read persisted locale from localStorage, defaulting to English. */
function readStoredLocale(): Locale {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'vi' ? 'vi' : 'en';
  } catch {
    return 'en';
  }
}

/** Update the active UI locale, persist it, and notify all subscribers. */
export function setLocale(next: Locale): void {
  if (next === currentLocale) return;
  currentLocale = next;
  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // Session-only fallback when storage is blocked.
  }
  if (typeof document !== 'undefined') {
    document.documentElement.lang = next;
  }
  listeners.forEach(fn => fn());
}

/** Return the current locale synchronously. */
export function getLocale(): Locale {
  return currentLocale;
}

/** Subscribe to locale changes (compatible with `useSyncExternalStore`). */
function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** Translate an English UI string into the active locale with optional `{var}` interpolation. */
export function translate(locale: Locale, text: string, vars?: Record<string, string | number>): string {
  const base = locale === 'vi' ? (VI[text] ?? text) : text;
  if (!vars) return base;
  return base.replace(/\{(\w+)\}/g, (_, key: string) => (key in vars ? String(vars[key]) : `{${key}}`));
}

/** React hook returning the active locale (`en` or `vi`). */
export function useLocale(): Locale {
  return useSyncExternalStore(subscribe, getLocale, () => 'en');
}

/** React hook returning a bound translator function `t(text, vars?)`. */
export function useT(): (text: string, vars?: Record<string, string | number>) => string {
  const locale = useLocale();
  return (text: string, vars?: Record<string, string | number>) => translate(locale, text, vars);
}
