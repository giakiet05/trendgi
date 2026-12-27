/** Vietnamese labels and formatting for the public site. Times are shown in Vietnam time (UTC+7, no DST). */

/** Vietnamese names of trend statuses; NONE marks runs in which a topic was not trending. */
export const statusLabels: Readonly<Record<string, string>> = { EMERGING: 'Mới nổi', RISING: 'Đang lên', FALLING: 'Hạ nhiệt', ENDED: 'Đã kết thúc', NONE: 'Chưa thành xu hướng' };

/** CSS tone of a status badge. */
export const statusTones: Readonly<Record<string, string>> = { EMERGING: 'blue', RISING: 'green', FALLING: 'amber', ENDED: 'neutral', NONE: 'neutral' };

/** SVG paths of the status icons (Lucide), the same ones the admin console shows. */
export const statusIcons: Readonly<Record<string, readonly string[]>> = {
  EMERGING: ['M14 9.536V7a4 4 0 0 1 4-4h1.5a.5.5 0 0 1 .5.5V5a4 4 0 0 1-4 4 4 4 0 0 0-4 4c0 2 1 3 1 5a5 5 0 0 1-1 3', 'M4 9a5 5 0 0 1 8 4 5 5 0 0 1-8-4', 'M5 21h14'],
  // Steeper than Lucide's trending arrows, which look like a flat line at badge size. Same shape as the admin web.
  RISING: ['M15 4h7v7', 'M22 4l-8 11-5-5-7 10'],
  FALLING: ['M15 20h7v-7', 'M22 20l-8-11-5 5L2 4'],
  ENDED: ['M20 6 9 17l-5-5'],
};

/** Dominant sentiment as a sentence fragment (plan v0.9.1 section 3.16: a model judgement, never a share). */
export const sentimentLabels: Readonly<Record<string, string>> = {
  POSITIVE: 'Tích cực', NEUTRAL: 'Trung lập', NEGATIVE: 'Tiêu cực',
};

/** CSS tone of a sentiment, shown as colored text. */
export const sentimentTones: Readonly<Record<string, string>> = { POSITIVE: 'green', NEUTRAL: 'neutral', NEGATIVE: 'red' };

/** Media risk levels with what each one means; without it "risk" does not say risk of what. */
export const riskLevels: Readonly<Record<string, { label: string; tone: string; meaning: string }>> = {
  LOW: { label: 'Thấp', tone: 'green', meaning: 'Chuyện thường ngày, ít khả năng gây tranh cãi' },
  MEDIUM: { label: 'Trung bình', tone: 'amber', meaning: 'Có tranh cãi, khiếu nại, chính sách hoặc biến động thị trường' },
  HIGH: { label: 'Cao', tone: 'red', meaning: 'Khủng hoảng, bê bối, an toàn công cộng hoặc phản ứng dữ dội' },
};

/** Domains of plan v0.9.1 section 3.13: code, Vietnamese name, URL slug. */
export const domains: readonly { code: string; name: string; slug: string }[] = [
  { code: 'NEWS', name: 'Thời sự', slug: 'thoi-su' },
  { code: 'DRAMA', name: 'Drama', slug: 'drama' },
  { code: 'ECONOMY', name: 'Kinh tế – Tài chính', slug: 'kinh-te-tai-chinh' },
  { code: 'TECH', name: 'Công nghệ', slug: 'cong-nghe' },
  { code: 'ENTERTAINMENT', name: 'Giải trí', slug: 'giai-tri' },
  { code: 'SPORTS', name: 'Thể thao', slug: 'the-thao' },
  { code: 'LIFESTYLE', name: 'Đời sống – Sức khỏe', slug: 'doi-song-suc-khoe' },
];

/** OTHER ("Khác", plan v0.9.1 section 3.13) names scattered topics: a card label, never a chip or a domain page. */
const otherDomain = { code: 'OTHER', name: 'Khác' } as const;

/** Vietnamese name of a domain code, or null when unknown. */
export function domainName(code: string | null | undefined): string | null {
  if (code === otherDomain.code) return otherDomain.name;
  return domains.find(domain => domain.code === code)?.name ?? null;
}

/** Offset of Vietnam time from UTC in milliseconds. */
const vietnamOffset = 7 * 60 * 60 * 1000;

/** Calendar parts of an instant in Vietnam time. */
export function vietnamParts(iso: string): { year: number; month: number; day: number; hour: number; minute: number; weekday: number } {
  const shifted = new Date(new Date(iso).getTime() + vietnamOffset);
  return { year: shifted.getUTCFullYear(), month: shifted.getUTCMonth() + 1, day: shifted.getUTCDate(), hour: shifted.getUTCHours(),
    minute: shifted.getUTCMinutes(), weekday: shifted.getUTCDay() };
}

const pad = (value: number) => String(value).padStart(2, '0');

/** "05/12/2026" in Vietnam time. */
export function formatDate(iso: string): string {
  const p = vietnamParts(iso);
  return `${pad(p.day)}/${pad(p.month)}/${p.year}`;
}

/** "14:00, 05/12/2026" in Vietnam time. */
export function formatDateTime(iso: string): string {
  const p = vietnamParts(iso);
  return `${pad(p.hour)}:${pad(p.minute)}, ${pad(p.day)}/${pad(p.month)}/${p.year}`;
}

/** "05/12 14:00" in Vietnam time, for compact timelines. */
export function formatShort(iso: string): string {
  const p = vietnamParts(iso);
  return `${pad(p.day)}/${pad(p.month)} ${pad(p.hour)}:${pad(p.minute)}`;
}

const weekdays = ['Chủ Nhật', 'Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy'];

/** "Thứ Bảy, 05/12/2026" in Vietnam time. */
export function formatLongDate(iso: string): string {
  return `${weekdays[vietnamParts(iso).weekday]}, ${formatDate(iso)}`;
}

/** Vietnamese thousands separators: 1240 → "1.240". */
export function formatNumber(value: number): string {
  return Math.round(value).toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
}

/** Compact counts: 1200000 → "1,2 triệu", 4300 → "4.300". */
export function formatCompact(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1).replace('.', ',').replace(',0', '')} triệu`;
  return formatNumber(value);
}

/** Trend score with one decimal: 96.25 → "96,3". */
export function formatScore(value: number): string {
  return value.toFixed(1).replace('.', ',');
}

/** How long a closed trend is still called "just ended". */
const justEndedMs = 3 * 24 * 60 * 60 * 1000;

/**
 * Badge of a topic: its open trend, or how long ago the last one ended.
 * @param topic Trend state and end time as the API returns them.
 * @param now Current time in milliseconds.
 */
export function trendBadge(topic: { trend: { status: string } | null; ended_at?: string | null }, now = Date.now()): { status: string; text: string; tone: string } {
  const status = topic.trend?.status ?? 'ENDED';
  const recent = !topic.trend && topic.ended_at && now - Date.parse(topic.ended_at) <= justEndedMs;
  return { status, text: recent ? 'Vừa kết thúc' : statusLabels[status] ?? status, tone: statusTones[status] ?? 'neutral' };
}

/** Developments of a day shown before "Xem thêm" when none of them is a major one. */
const minorShown = 2;

/**
 * Split the developments of one day into those shown at once and those behind "Xem thêm".
 * @param items Developments of the day.
 * @returns The major ones, or the first two when the day has none, and the rest.
 */
export function splitDayEvents<T extends { major: boolean }>(items: readonly T[]): { shown: T[]; more: T[] } {
  const major = items.filter(item => item.major);
  if (major.length === 0) return { shown: items.slice(0, minorShown), more: items.slice(minorShown) };
  return { shown: major, more: items.filter(item => !item.major) };
}

/**
 * Rank movement since the previous evaluation.
 * @returns Text and tone: "▲ 2" up, "▼ 1" down, "Mới" new, "=" unchanged; null when the topic is not ranked.
 */
export function rankMovement(rank: number | null, previous: number | null): { text: string; tone: 'up' | 'down' | 'new' | 'same' } | null {
  if (rank === null) return null;
  if (previous === null) return { text: 'Mới', tone: 'new' };
  const delta = previous - rank;
  if (delta > 0) return { text: `▲ ${delta}`, tone: 'up' };
  if (delta < 0) return { text: `▼ ${-delta}`, tone: 'down' };
  return { text: '=', tone: 'same' };
}

/**
 * Shorten text at a word boundary for meta descriptions.
 * @param limit Maximum characters including the ellipsis.
 */
export function clip(text: string, limit: number): string {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (clean.length <= limit) return clean;
  const cut = clean.slice(0, limit - 1);
  const space = cut.lastIndexOf(' ');
  return `${(space > limit * 0.6 ? cut.slice(0, space) : cut).replace(/[,.;:\s]+$/, '')}…`;
}
