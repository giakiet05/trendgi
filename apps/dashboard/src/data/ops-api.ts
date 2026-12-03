import { request } from './client';
import type { BacktestSeries, ConfigValue, OffsetReset } from './contracts';

const root = '/api/v1/admin/pipeline';

/** Body of an offset reset: a time (when events entered Kafka) or a position. */
export interface ResetRequest { target: OffsetReset['target']; at?: string | null; reason?: string }

/** Read one success envelope's data. */
async function resource<T>(path: string, init?: RequestInit): Promise<T> { return (await request<T>(path, init)).data; }

/** Kafka read-point resets and backtest series; both exist only against the live backend. */
export const opsApi = {
  /** Where each partition would start reading after a reset; nothing is stored. */
  previewReset: (body: ResetRequest) => resource<OffsetReset>(`${root}/offset-resets/preview`, { method: 'POST', body: JSON.stringify(body) }),
  /** Store a reset; the next ingest run reads from it. */
  createReset: (body: ResetRequest) => resource<OffsetReset>(`${root}/offset-resets`, { method: 'POST', body: JSON.stringify(body) }),
  /** Most recent resets, newest first. */
  resets: (signal?: AbortSignal) => resource<OffsetReset[]>(`${root}/offset-resets`, { signal }),
  /** Most recent backtest series, newest first (dev mode). */
  backtests: (signal?: AbortSignal) => resource<BacktestSeries[]>(`${root}/backtests`, { signal }),
  /** Create a backtest series (dev mode). */
  createBacktest: (body: { name: string; from: string; to: string; step_hours: number; parameters?: Record<string, ConfigValue> }) => resource<BacktestSeries>(`${root}/backtests`, { method: 'POST', body: JSON.stringify(body) }),
  /** Pause, resume or cancel a backtest series (dev mode). */
  controlBacktest: (id: string, action: 'pause' | 'resume' | 'cancel' | 'retry') => resource<BacktestSeries>(`${root}/backtests/${encodeURIComponent(id)}/${action}`, { method: 'POST' }),
};
