/** URL helpers of the public site (ADR-0046 section 11). Keep paths in sync with src/pages. */

/** Length of the topic id in URLs, matching `publication.ShortIDLength` on the server. */
export const shortIdLength = 8;

/** Path of a topic page: `/chu-de/<slug>-<shortId>`. */
export function topicPath(topic: { slug: string; short_id: string }): string {
  return `/chu-de/${topic.slug}-${topic.short_id}`;
}

/**
 * Split the last path segment of a topic URL into slug and short id.
 * @param segment For example "gia-vang-nhan-aaaa1111".
 * @returns The parts, or null when the segment does not end with a valid short id.
 */
export function parseTopicSegment(segment: string): { slug: string; shortId: string } | null {
  const match = /^(?:(.*)-)?([0-9a-f]{8})$/.exec(segment);
  if (!match) return null;
  return { slug: match[1] ?? '', shortId: match[2] };
}

/** Path of a day page: `/ngay/dd-mm-yyyy`. */
export function dayPath(isoDate: string): string {
  const [year, month, day] = isoDate.split('-');
  return `/ngay/${day}-${month}-${year}`;
}

/**
 * Parse a day page segment.
 * @param segment "dd-mm-yyyy".
 * @returns "yyyy-mm-dd" for the API, or null when the date is invalid.
 */
export function parseDaySegment(segment: string): string | null {
  const match = /^(\d{2})-(\d{2})-(\d{4})$/.exec(segment);
  if (!match) return null;
  const [, day, month, year] = match;
  const date = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day)));
  if (date.getUTCFullYear() !== Number(year) || date.getUTCMonth() !== Number(month) - 1 || date.getUTCDate() !== Number(day)) return null;
  return `${year}-${month}-${day}`;
}

/**
 * Parse a positive page number from a query value.
 * @returns The page, or 1 when missing or invalid.
 */
export function parsePage(value: string | null): number {
  const page = Number(value);
  return Number.isSafeInteger(page) && page >= 1 && page <= 10_000 ? page : 1;
}

/**
 * Parse an archive month from a query value.
 * @param value "yyyy-mm".
 * @returns The month, or null when missing or invalid.
 */
export function parseMonth(value: string | null): string | null {
  return value !== null && /^\d{4}-(0[1-9]|1[0-2])$/.test(value) ? value : null;
}
