/**
 * Column width helpers for the resizable side columns (ADR-0054).
 *
 * Widths are stored per reader in localStorage under one key. Storage can be missing or blocked
 * (private windows, disabled site data), so every access is guarded and falls back to defaults.
 */

/** Which side column a width belongs to. */
export type ColumnKey = 'sidebar' | 'toc';

/** Saved widths in pixels; a missing key means "use the default width". */
export type ColumnWidths = Partial<Record<ColumnKey, number>>;

/** localStorage key holding the saved widths as JSON. */
export const STORAGE_KEY = 'docs-column-widths';

/** Pixel limits of each column while dragging. Defaults live in src/styles/theme.css. */
export const COLUMN_LIMITS: Record<ColumnKey, { min: number; max: number }> = {
  sidebar: { min: 200, max: 460 },
  toc: { min: 160, max: 380 },
};

/**
 * Keep a width inside its limits and round it to whole pixels.
 *
 * @param px Requested width in pixels.
 * @param min Smallest allowed width.
 * @param max Largest allowed width.
 * @returns The rounded width within [min, max]; `min` when `px` is not a finite number.
 */
export function clampWidth(px: number, min: number, max: number): number {
  if (!Number.isFinite(px)) return min;
  return Math.round(Math.min(max, Math.max(min, px)));
}

/**
 * Parse saved widths, keeping only finite numbers for known columns.
 *
 * @param raw JSON text from storage, or null when nothing is saved.
 * @returns The valid saved widths; empty when the text is missing or malformed.
 */
export function parseWidths(raw: string | null): ColumnWidths {
  if (!raw) return {};
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return {};
  }
  if (typeof data !== 'object' || data === null) return {};
  const result: ColumnWidths = {};
  for (const key of ['sidebar', 'toc'] as const) {
    const value = (data as Record<string, unknown>)[key];
    if (typeof value === 'number' && Number.isFinite(value)) result[key] = value;
  }
  return result;
}

/**
 * Read the saved widths from localStorage.
 *
 * @param storage Storage to read; defaults to `localStorage`.
 * @returns The saved widths, or an empty object when storage is unavailable.
 */
export function loadWidths(storage: Pick<Storage, 'getItem'> | undefined = globalThis.localStorage): ColumnWidths {
  try {
    return parseWidths(storage?.getItem(STORAGE_KEY) ?? null);
  } catch (error) {
    console.warn('docs column widths: could not read saved widths', error);
    return {};
  }
}

/**
 * Save widths to localStorage.
 *
 * @param widths Widths to save; an empty object clears the key.
 * @param storage Storage to write; defaults to `localStorage`.
 * @returns True when the widths were written, false when storage is unavailable.
 */
export function saveWidths(widths: ColumnWidths, storage: Pick<Storage, 'setItem' | 'removeItem'> | undefined = globalThis.localStorage): boolean {
  try {
    if (!storage) return false;
    if (Object.keys(widths).length === 0) storage.removeItem(STORAGE_KEY);
    else storage.setItem(STORAGE_KEY, JSON.stringify(widths));
    return true;
  } catch (error) {
    console.warn('docs column widths: could not save widths', error);
    return false;
  }
}
