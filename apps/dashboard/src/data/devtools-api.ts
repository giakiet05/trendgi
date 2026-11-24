import { v7 as uuid } from 'uuid';
import { ApiError, queryString, request } from './client';
import type { AnalyticsReset, DataMode, PipelineRun, ReclusterPreview } from './contracts';

/** DevToolsApi resets analytics and re-clusters every stored document (v0.6 round 1, dev mode only). */
export interface DevToolsApi {
  reset(includeBacktests: boolean): Promise<AnalyticsReset>;
  preview(evaluatedAt: string | null, signal?: AbortSignal): Promise<ReclusterPreview>;
  recluster(evaluatedAt: string | null): Promise<PipelineRun>;
  resets(signal?: AbortSignal): Promise<AnalyticsReset[]>;
}

const root = '/api/v1/admin/pipeline/dev';

const live: DevToolsApi = {
  reset: async includeBacktests => (await request<AnalyticsReset>(`${root}/reset-analytics`, { method: 'POST', body: JSON.stringify({ include_backtests: includeBacktests, confirm: 'RESET' }) })).data,
  preview: async (evaluatedAt, signal) => (await request<ReclusterPreview>(`${root}/recluster?${queryString({ evaluated_at: evaluatedAt ?? undefined })}`, { signal })).data,
  resets: async signal => (await request<AnalyticsReset[]>(`${root}/resets`, { signal })).data,
  recluster: async evaluatedAt => (await request<PipelineRun>(`${root}/recluster`, { method: 'POST', headers: { 'Idempotency-Key': uuid() }, body: JSON.stringify(evaluatedAt ? { evaluated_at: evaluatedAt } : {}) })).data,
};

/** Demo data has no server to reset or re-cluster. */
const unavailable = (): never => { throw new ApiError('DEMO_UNAVAILABLE', 'Dev tools act on the server; switch to live data to use them.', [], undefined, 409); };
const demo: DevToolsApi = { reset: async () => unavailable(), preview: async () => unavailable(), recluster: async () => unavailable(), resets: async () => [] };

/** Select the live API; demo mode reports that dev tools need the server. */
export function devToolsApi(mode: DataMode): DevToolsApi { return mode === 'demo' ? demo : live; }
