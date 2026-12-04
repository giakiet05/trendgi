import { ApiError, request } from './client';
import type { ConfigRevision, ConfigValue, DataMode, ProcessingConfig } from './contracts';

/** ConfigApi reads and changes the processing configuration owned by the server (v0.5 round 2). */
export interface ConfigApi {
  get(signal?: AbortSignal): Promise<ProcessingConfig>;
  update(expectedRevision: number, changes: Record<string, ConfigValue>, note: string): Promise<ProcessingConfig>;
  history(signal?: AbortSignal): Promise<ConfigRevision[]>;
}

const root = '/api/v1/admin/pipeline/config';

const live: ConfigApi = {
  get: async signal => (await request<ProcessingConfig>(root, { signal })).data,
  update: async (expectedRevision, changes, note) => (await request<ProcessingConfig>(root, { method: 'PUT', body: JSON.stringify({ expected_revision: expectedRevision, changes, note }) })).data,
  history: async signal => (await request<ConfigRevision[]>(`${root}/history`, { signal })).data,
};

/** Demo mode has no server configuration to show; the page explains this instead of inventing values. */
const unavailable = (): never => { throw new ApiError('DEMO_UNAVAILABLE', 'The processing configuration lives on the server; switch to live data to view or change it.', [], undefined, 409); };
const demo: ConfigApi = { get: async () => unavailable(), update: async () => unavailable(), history: async () => unavailable() };

/** Select the live API; demo mode reports that configuration needs the server. */
export function configApi(mode: DataMode): ConfigApi { return mode === 'demo' ? demo : live; }

/**
 * Keep only values that differ from the current ones, converting numeric text to numbers.
 * An untouched empty input for an unavailable stored value stays unset; it never becomes zero.
 *
 * @param current Current values from the server.
 * @param draft Edited values, as typed.
 * @param kinds Field kind per key.
 * @returns Changed keys with typed values, or the first key whose text is not a number.
 */
export function changedValues(current: Record<string, ConfigValue | null>, draft: Record<string, string>, kinds: Record<string, string>): { changes: Record<string, ConfigValue>; invalid: string | null } {
  const changes: Record<string, ConfigValue> = {};
  for (const [key, text] of Object.entries(draft)) {
    const kind = kinds[key];
    if (!kind) continue;
    if (text === '' && current[key] == null) continue;
    if (kind === 'multiselect') {
      const value = selectionValue(text);
      if (!value) return { changes: {}, invalid: key };
      if (JSON.stringify([...value].sort()) !== JSON.stringify(Array.isArray(current[key]) ? [...current[key]].sort() : current[key])) changes[key] = value;
      continue;
    }
    if (kind === 'enum') { if (text !== current[key]) changes[key] = text; continue; }
    const value = Number(text);
    if (text.trim() === '' || !Number.isFinite(value)) return { changes: {}, invalid: key };
    if (value !== current[key]) changes[key] = value;
  }
  return { changes, invalid: null };
}

/**
 * Parse a serialized nonempty selection, rejecting malformed, duplicate or non-string entries.
 * @param text JSON array kept by the shared config input.
 * @returns The selection, or null when invalid.
 */
export function selectionValue(text: string): string[] | null {
  try {
    const value: unknown = JSON.parse(text);
    return Array.isArray(value) && value.length > 0 && value.every(item => typeof item === 'string') && new Set(value).size === value.length ? value : null;
  } catch {
    return null;
  }
}
