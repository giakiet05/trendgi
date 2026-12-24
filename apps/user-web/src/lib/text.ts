/** Vietnamese labels and formatting for the public site. Times are shown in Vietnam time (UTC+7, no DST). */

/** Vietnamese names of trend statuses; NONE marks runs in which a topic was not trending. */
export const statusLabels: Readonly<Record<string, string>> = { EMERGING: 'Mới nổi', RISING: 'Đang lên', FALLING: 'Hạ nhiệt', ENDED: 'Đã kết thúc', NONE: 'Chưa thành xu hướng' };

/** CSS tone of a status badge. */
export const statusTones: Readonly<Record<string, string>> = { EMERGING: 'blue', RISING: 'green', FALLING: 'amber', ENDED: 'neutral', NONE: 'neutral' };

/** Dominant sentiment as a sentence fragment (plan v0.9.1 section 3.16: a model judgement, never a share). */
export const sentimentLabels: Readonly<Record<string, string>> = {
  POSITIVE: 'Tích cực', NEUTRAL: 'Trung lập', NEGATIVE: 'Tiêu cực',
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

/** How long a closed trend is still called "just ended". */
const justEndedMs = 3 * 24 * 60 * 60 * 1000;

/**
 * Badge of a topic: its open trend, or how long ago the last one ended.
 * @param topic Trend state and end time as the API returns them.
 * @param now Current time in milliseconds.
 */
export function trendBadge(topic: { trend: { status: string } | null; ended_at?: string | null }, now = Date.now()): { text: string; tone: string } {
  const status = topic.trend?.status ?? 'ENDED';
  const recent = !topic.trend && topic.ended_at && now - Date.parse(topic.ended_at) <= justEndedMs;
  return { text: recent ? 'Vừa kết thúc' : statusLabels[status] ?? status, tone: statusTones[status] ?? 'neutral' };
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
