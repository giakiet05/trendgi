import { ApiError, queryString, request } from './client';
import type { DataMode, RunLogPage, RunLogQuery } from './contracts';
import { bytes as formatBytes } from '../lib/format';

/** Steps of an archive run (plan v0.8 section 3.14); the first four are backup steps, the last two restore steps. */
export type ArchiveStep = 'MEASURE' | 'BACKUP_MONGO' | 'BACKUP_MEDIA' | 'CLEANUP_MEDIA' | 'RESTORE_MONGO' | 'RESTORE_MEDIA';

/** Backup steps in execution order, as the "Run now" form offers them. */
export const backupSteps: ArchiveStep[] = ['MEASURE', 'BACKUP_MONGO', 'BACKUP_MEDIA', 'CLEANUP_MEDIA'];

/** Human names of the steps. */
export const stepNames: Record<ArchiveStep, string> = {
  MEASURE: 'Measure storage', BACKUP_MONGO: 'Back up MongoDB', BACKUP_MEDIA: 'Back up images', CLEANUP_MEDIA: 'Clean up local images',
  RESTORE_MONGO: 'Restore MongoDB', RESTORE_MEDIA: 'Restore images',
};

/** Editable archive settings. */
export interface ArchiveSettingsInput {
  daily_time: string;
  timezone: string;
  retention_daily: number;
  retention_weekly: number;
  media_hot_days: number;
  cleanup_enabled: boolean;
}

/** Stored settings plus schedule state. */
export interface ArchiveSettings extends ArchiveSettingsInput { paused: boolean; revision: number; updated_at: string; next_run_at: string | null }

/** Progress of one step, copied from the archiver. */
export interface ArchiveStepState { type: ArchiveStep; status: string; started_at?: string; finished_at?: string; error?: string; result?: Record<string, unknown> }

/** One archive or restore run. */
export interface ArchiveRun {
  id: string;
  trigger: 'SCHEDULE' | 'MANUAL' | 'RESTORE';
  scheduled_for?: string;
  steps: ArchiveStep[];
  restore?: { backup?: string; from?: string; to?: string };
  status: 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED';
  step_states: ArchiveStepState[];
  cancel_requested: boolean;
  error: { code: string; message: string } | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

/** One MongoDB backup on the archive remote. */
export interface ArchiveBackup { name: string; database: string; taken_at: string; size_bytes: number }

/** One storage measurement (MEASURE step). */
export interface StorageStats {
  run_id: string;
  at: string;
  mongo: { data_bytes: number; storage_bytes: number; index_bytes: number; collections: { name: string; documents: number; storage_bytes: number; index_bytes: number }[] };
  media: { objects: number; bytes: number };
  remote: { objects: number; bytes: number };
}

/** Body of a restore; `confirm` must be RESTORE. */
export interface RestoreInput { backup?: string; media: boolean; from?: string; to?: string; confirm: string }

/** Storage of the connected Google account (`rclone about`); a field is null when Drive does not report it. */
export interface DriveQuota { total_bytes: number | null; used_bytes: number | null; free_bytes: number | null; trashed_bytes: number | null }

/** What the archiver knows about its remote (ADR-0032). */
export interface DriveStatus {
  /** `drive` for an rclone remote such as gdrive:folder, `local` for a directory, `other` for another rclone type. */
  kind: 'drive' | 'local' | 'other';
  remote: string;
  remote_name: string;
  configured: boolean;
  /** Empty when the remote was configured with `rclone config` instead of the dashboard. */
  email: string;
  connected_at: string | null;
  connected_by: string;
  quota: DriveQuota | null;
  problem: '' | 'TOKEN_INVALID' | 'REMOTE_UNREACHABLE';
  checked_at: string;
}

/** Drive status plus whether this server can run "Connect Google Drive". */
export interface DriveView { status: DriveStatus; connect_enabled: boolean; redirect_uri: string }

/** The text a restore must be confirmed with. */
export const RESTORE_CONFIRMATION = 'RESTORE';

/** ArchiveApi reads and controls archive runs under `/api/v1/admin/archive`. */
export interface ArchiveApi {
  settings(signal?: AbortSignal): Promise<ArchiveSettings>;
  updateSettings(revision: number, input: ArchiveSettingsInput): Promise<ArchiveSettings>;
  setPaused(paused: boolean): Promise<ArchiveSettings>;
  runs(signal?: AbortSignal): Promise<ArchiveRun[]>;
  run(id: string, signal?: AbortSignal): Promise<ArchiveRun>;
  start(steps: ArchiveStep[]): Promise<ArchiveRun>;
  cancel(id: string): Promise<ArchiveRun>;
  backups(signal?: AbortSignal): Promise<ArchiveBackup[]>;
  restore(input: RestoreInput): Promise<ArchiveRun>;
  storage(days: number, signal?: AbortSignal): Promise<StorageStats[]>;
  logs(id: string, query: RunLogQuery, signal?: AbortSignal): Promise<RunLogPage>;
  drive(signal?: AbortSignal): Promise<DriveView>;
  /** Starts the OAuth flow; the browser must then open the returned Google consent URL. */
  connectDrive(): Promise<{ url: string }>;
  disconnectDrive(): Promise<DriveView>;
}

const root = '/api/v1/admin/archive';
const post = (body?: unknown): RequestInit => ({ method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) });

const live: ArchiveApi = {
  settings: async signal => (await request<ArchiveSettings>(`${root}/settings`, { signal })).data,
  updateSettings: async (revision, input) => (await request<ArchiveSettings>(`${root}/settings`, { method: 'PUT', body: JSON.stringify({ expected_revision: revision, ...input }) })).data,
  setPaused: async paused => (await request<ArchiveSettings>(`${root}/schedule/${paused ? 'pause' : 'resume'}`, post())).data,
  runs: async signal => (await request<ArchiveRun[]>(`${root}/runs?limit=30`, { signal })).data,
  run: async (id, signal) => (await request<ArchiveRun>(`${root}/runs/${encodeURIComponent(id)}`, { signal })).data,
  start: async steps => (await request<ArchiveRun>(`${root}/runs`, post({ steps }))).data,
  cancel: async id => (await request<ArchiveRun>(`${root}/runs/${encodeURIComponent(id)}/cancel`, post())).data,
  backups: async signal => (await request<ArchiveBackup[]>(`${root}/backups`, { signal })).data,
  restore: async input => (await request<ArchiveRun>(`${root}/restore`, post(input))).data,
  storage: async (days, signal) => (await request<{ items: StorageStats[] }>(`${root}/storage?days=${days}`, { signal })).data.items,
  logs: async (id, query, signal) => (await request<RunLogPage>(`${root}/runs/${encodeURIComponent(id)}/logs?${queryString({ after: query.after, step: query.step, level: query.level, limit: query.limit })}`, { signal })).data,
  drive: async signal => (await request<DriveView>(`${root}/drive`, { signal })).data,
  connectDrive: async () => (await request<{ url: string }>(`${root}/drive/connect`, post())).data,
  disconnectDrive: async () => (await request<DriveView>(`${root}/drive`, { method: 'DELETE' })).data,
};

/** Demo data has no archive: every call says the page needs the server. */
const unavailable = (): never => { throw new ApiError('DEMO_UNAVAILABLE', 'Archive runs on the server; switch to live data to use it.', [], undefined, 409); };
const demo: ArchiveApi = {
  settings: async () => unavailable(), updateSettings: async () => unavailable(), setPaused: async () => unavailable(), runs: async () => [],
  run: async () => unavailable(), start: async () => unavailable(), cancel: async () => unavailable(), backups: async () => [],
  restore: async () => unavailable(), storage: async () => [], logs: async () => ({ items: [], next: '' }),
  drive: async () => unavailable(), connectDrive: async () => unavailable(), disconnectDrive: async () => unavailable(),
};

/** Select the live API; demo mode has nothing to archive. */
export function archiveApi(mode: DataMode): ArchiveApi { return mode === 'demo' ? demo : live; }

/**
 * Short text of one progress log line: rclone transfer stats or mongodump/mongorestore percent.
 *
 * @param fields Fields of a log line whose message is `progress`.
 * @returns A one-line summary, or an empty string for unknown fields.
 */
export function progressText(fields: Record<string, unknown> | undefined): string {
  if (!fields) return '';
  const value = (key: string) => typeof fields[key] === 'number' ? fields[key] as number : null;
  if (typeof fields.percent === 'string') return `${fields.percent}% · ${String(fields.amount ?? '')} · ${String(fields.namespace ?? '')}`;
  const total = value('total_bytes'), done = value('bytes');
  if (total === null || done === null) return '';
  const parts = [`${formatBytes(done)} / ${formatBytes(total)}${total > 0 ? ` (${Math.floor(done * 100 / total)}%)` : ''}`];
  const files = value('transfers'), totalFiles = value('total_transfers');
  if (files !== null && totalFiles !== null && totalFiles > 1) parts.push(`${files} / ${totalFiles} files`);
  const speed = value('speed_bytes');
  if (speed) parts.push(`${formatBytes(speed)}/s`);
  const eta = value('eta_seconds');
  if (eta !== null) parts.push(`about ${eta >= 3600 ? `${Math.round(eta / 360) / 10} h` : eta >= 60 ? `${Math.round(eta / 60)} min` : `${eta} s`} left`);
  return parts.join(' · ');
}

/** Whether a run can still change. */
export function activeRun(run: ArchiveRun): boolean { return run.status === 'QUEUED' || run.status === 'RUNNING'; }
