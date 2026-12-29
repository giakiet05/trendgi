import { ApiError } from '../data/client';
import type { RuntimeValues, Schedule, SeedInput, Source } from '../data/contracts';

export const overrideFields: Record<Source, string[]> = {
  threads: ['seed_item_limit', 'keyword_item_limit', 'seed_timeout_seconds', 'keyword_timeout_seconds', 'poll_timeout_seconds', 'target_delay_seconds'],
  tiktok: ['seed_item_limit', 'keyword_item_limit', 'seed_timeout_seconds', 'keyword_timeout_seconds', 'poll_timeout_seconds', 'target_delay_min_seconds', 'target_delay_max_seconds', 'captcha_reload_rounds'],
  youtube: ['seed_item_limit', 'keyword_item_limit', 'comments_per_target', 'comments_per_post', 'seed_timeout_seconds', 'keyword_timeout_seconds', 'poll_timeout_seconds', 'request_timeout_seconds', 'target_delay_seconds'],
  news: ['request_timeout_seconds', 'worker_count', 'item_limit_per_feed'],
  facebook: ['seed_item_limit', 'keyword_item_limit', 'seed_timeout_seconds', 'keyword_timeout_seconds', 'poll_timeout_seconds', 'target_delay_min_seconds', 'target_delay_max_seconds'],
};
export const fieldLabels: Record<string, string> = {
  seed_item_limit: 'Items per seed', keyword_item_limit: 'Items per keyword', comments_per_target: 'Posts with comments per target (K)', comments_per_post: 'Comments per post (N)', seed_timeout_seconds: 'Seed timeout (seconds)', keyword_timeout_seconds: 'Keyword timeout (seconds)', poll_timeout_seconds: 'Run timeout (seconds)', request_timeout_seconds: 'Request timeout (seconds)', target_delay_seconds: 'Target delay (seconds)', target_delay_min_seconds: 'Minimum delay (seconds)', target_delay_max_seconds: 'Maximum delay (seconds)', captcha_reload_rounds: 'Page reloads after failed captchas', worker_count: 'Worker count', item_limit_per_feed: 'Items per RSS feed',
};
export const collectionOptionFields: Record<Source, string[]> = {
  threads: ['download_images'], tiktok: ['download_images', 'fetch_transcript'],
  youtube: ['download_images', 'fetch_transcript', 'fetch_comments'], news: [], facebook: ['download_images'],
};

/** Return a stable field-level error compatible with real backend errors. */
export function invalid(field: string, message: string): never { throw new ApiError('VALIDATION_FAILED', 'Check the fields below.', [{ field, message }], undefined, 422); }

/** Validate local scheduling input without implying a scheduler is implemented. */
export function validateSchedule(schedule: Schedule): void {
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(schedule.anchor_time)) invalid('schedule.anchor_time', 'Enter a time in HH:mm format.');
  if (!Number.isInteger(schedule.interval_minutes) || schedule.interval_minutes <= 0) invalid('schedule.interval_minutes', 'The interval must be a positive integer.');
  try { if (schedule.timezone === 'Local' || !schedule.timezone.trim()) throw new Error('invalid timezone'); new Intl.DateTimeFormat('vi', { timeZone: schedule.timezone }); }
  catch { invalid('schedule.timezone', 'Enter a valid IANA timezone, such as Asia/Ho_Chi_Minh.'); }
}

/** Omit blank overrides and reject nonfinite, negative, or unsupported values. */
export function parseOverrides(source: Source, values: Record<string, string>): RuntimeValues | null {
  const parsed: RuntimeValues = {};
  for (const [field, raw] of Object.entries(values)) {
    if (!raw.trim()) continue;
    if (collectionOptionFields[source].includes(field)) {
      if (raw !== 'true' && raw !== 'false') invalid(`runtime_overrides.${field}`, 'Choose On, Off, or Default.');
      parsed[field] = raw === 'true';
      continue;
    }
    if (!overrideFields[source].includes(field)) invalid(`runtime_overrides.${field}`, 'This setting is not supported by this source.');
    const value = Number(raw);
    const delay = field.includes('delay');
    const integer = field.endsWith('_limit') || field === 'worker_count' || field === 'item_limit_per_feed' || field === 'comments_per_target' || field === 'comments_per_post';
    if (field === 'captcha_reload_rounds') {
      if (!Number.isInteger(value) || value < 0 || value > 10) invalid(`runtime_overrides.${field}`, 'Enter a whole number from 0 to 10.');
      parsed[field] = value;
      continue;
    }
    if (!Number.isFinite(value) || (delay ? value < 0 : value <= 0) || (integer && !Number.isInteger(value))) invalid(`runtime_overrides.${field}`, integer ? 'Enter a positive integer.' : delay ? 'Enter a non-negative number.' : 'Enter a positive number.');
    parsed[field] = value;
  }
  if (typeof parsed.target_delay_min_seconds === 'number' && typeof parsed.target_delay_max_seconds === 'number' && parsed.target_delay_min_seconds > parsed.target_delay_max_seconds) invalid('runtime_overrides.target_delay_min_seconds', 'The minimum delay cannot exceed the maximum delay.');
  return Object.keys(parsed).length ? parsed : null;
}

/** Validate public HTTPS feed URLs without fetching external content. */
function https(value: string): boolean { try { const u = new URL(value); return u.protocol === 'https:' && !!u.hostname && !u.username && !u.password; } catch { return false; } }

/** Normalize source identity and validate source-specific seed forms. */
/**
 * Turn a pasted Facebook Page or Group link into the seed key the backend stores.
 * @param raw Text typed by the admin: a Page name, `groups/<id>`, or a facebook.com link to either.
 * @returns Lowercase Page name or `groups/<id>`; anything else is returned trimmed for validation to reject.
 */
export function facebookTargetKey(raw: string): string {
  let key = raw.trim().replace(/^@/, '');
  const link = /^(?:https?:\/\/)?(?:(?:www|m|web)\.)?facebook\.com\/(.*)$/i.exec(key);
  if (link) {
    const parts = link[1].split(/[?#]/)[0].split('/').filter(Boolean);
    // A Group link may continue with /posts/<id> or /about; only the Group itself is a seed.
    key = parts[0]?.toLowerCase() === 'groups' && parts[1] ? `groups/${parts[1]}` : parts.length === 1 ? parts[0] : key;
  }
  return key.toLowerCase();
}

/** True when a Facebook seed key is a public Group rather than a Page. */
export function isFacebookGroup(targetKey: string): boolean {return targetKey.startsWith('groups/');}

/**
 * Resolve the external webpage URL of a seed channel: use the stored optional `url` when present,
 * otherwise derive the canonical platform URL from `(source, target_key, channel_config)`.
 * @param source Scraper platform.
 * @param seed Seed fields needed to build the link.
 * @returns An HTTP/HTTPS URL, or null when none can be derived.
 */
export function seedHref(source: Source, seed: Pick<SeedInput, 'target_key' | 'url' | 'channel_config'>): string | null {
  const custom = seed.url?.trim();
  if (custom) return custom;
  const key = seed.target_key.trim();
  if (!key) return null;
  if (source === 'threads') return `https://www.threads.com/@${key}`;
  if (source === 'tiktok') return `https://www.tiktok.com/@${key}`;
  if (source === 'facebook') return `https://www.facebook.com/${key}`;
  if (source === 'youtube') return `https://www.youtube.com/channel/${key}`;
  if (source === 'news') {
    if (seed.channel_config?.publisher_id) return `https://${seed.channel_config.publisher_id}`;
    return seed.channel_config?.rss_index_url || null;
  }
  return null;
}

/** Validate an optional HTTP or HTTPS seed profile URL without fetching external content. */
function httpOrHttps(value: string): boolean { try { const u = new URL(value); return (u.protocol === 'https:' || u.protocol === 'http:') && !!u.hostname && !u.username && !u.password; } catch { return false; } }

export function validateSeed(source: Source, value: SeedInput): SeedInput {
  const input = structuredClone(value);
  input.target_key = input.target_key.trim(); input.display_name = input.display_name.trim();
  const trimmedUrl = input.url?.trim() || '';
  if (trimmedUrl && !httpOrHttps(trimmedUrl)) invalid('url', 'Enter a valid HTTP or HTTPS URL without credentials.');
  input.url = trimmedUrl || undefined;
  if (!input.target_key) invalid('target_key', 'Enter a target identifier.');
  if (!input.display_name) invalid('display_name', 'Enter a display name.');
  if (source === 'threads' || source === 'tiktok') {
    input.target_key = input.target_key.replace(/^@/, '').toLowerCase();
    if (!/^[a-z0-9._]+$/.test(input.target_key)) invalid('target_key', 'A handle can only contain letters, digits, periods, and underscores.');
    input.channel_config = null;
  } else if (source === 'facebook') {
    input.target_key = facebookTargetKey(input.target_key);
    if (!/^(?:[a-z0-9.]{2,100}|groups\/[a-z0-9._-]{2,100})$/.test(input.target_key)) invalid('target_key', 'Enter a Page name (letters, digits, periods) or a public Group as groups/<group ID>.');
    input.channel_config = null;
  } else if (source === 'youtube') {
    if (!/^UC[a-zA-Z0-9_-]{22}$/.test(input.target_key)) invalid('target_key', 'A channel ID starts with UC followed by 22 characters.');
  } else {
    input.target_key = input.target_key.toLowerCase();
    const config = input.channel_config;
    if (!config?.publisher_id?.trim()) invalid('channel_config.publisher_id', 'Enter a publisher ID.');
    config.publisher_id = config.publisher_id.trim();
    if (!config.rss_index_url && !config.feed_urls?.length) invalid('channel_config', 'Provide an RSS index or at least one feed URL.');
    for (const url of [config.rss_index_url, ...(config.feed_urls || [])]) if (url && !https(url)) invalid('channel_config.feed_urls', 'RSS URLs must use HTTPS and contain no credentials.');
    if (new Set(config.feed_urls).size !== (config.feed_urls || []).length) invalid('channel_config.feed_urls', 'Duplicate feed URLs are not allowed.');
    if (config.feed_path_prefixes?.some(prefix => !prefix.startsWith('/'))) invalid('channel_config.feed_path_prefixes', 'Path prefixes must start with /.');
    if (config.default_timezone) validateSchedule({ is_enabled: false, timezone: config.default_timezone, anchor_time: '06:00', interval_minutes: 1 });
  }
  return input;
}

/** Normalize manual queries to the backend's lowercase, whitespace-collapsed form. */
export function normalizeKeyword(value: string): string {
  const query = value.trim().replace(/\s+/gu, ' ').toLowerCase();
  if (Array.from(query).length < 1 || Array.from(query).length > 200) invalid('query', 'Keywords must contain 1–200 characters.');
  return query;
}
