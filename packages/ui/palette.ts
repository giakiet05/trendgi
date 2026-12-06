/** Collection sources shown in the dashboard and on the public site. */
export type SourceKey = 'threads' | 'tiktok' | 'youtube' | 'news' | 'facebook';

/** Every source in display order. */
export const sourceKeys: readonly SourceKey[] = ['threads', 'tiktok', 'youtube', 'news', 'facebook'];

/**
 * One stable color per source, shared by every chart so a source reads the same everywhere.
 * Keep in sync with the --source-* custom properties in tokens.css.
 */
export const sourcePalette: Readonly<Record<SourceKey, string>> = {
  threads: '#6366f1',
  tiktok: '#0891b2',
  youtube: '#dc2626',
  news: '#d97706',
  facebook: '#2563eb',
};

/** Vietnamese source labels for the public site; "news" reads as press outlets. */
export const sourceLabelsVi: Readonly<Record<SourceKey, string>> = {
  threads: 'Threads',
  tiktok: 'TikTok',
  youtube: 'YouTube',
  news: 'Báo chí',
  facebook: 'Facebook',
};

/**
 * Narrow an arbitrary string to a known source.
 * @param value Raw source value, for example from a query string.
 * @returns The source key, or null when the value is not a known source.
 */
export function asSourceKey(value: string | null | undefined): SourceKey | null {
  return value != null && (sourceKeys as readonly string[]).includes(value) ? value as SourceKey : null;
}
