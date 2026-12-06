import { ApiError, request } from './client';
import type { DataMode, IngestSchedule } from './contracts';

/** The editable part of the ingest schedule. */
export type IngestScheduleInput = Pick<IngestSchedule, 'enabled' | 'anchor_time' | 'interval_minutes' | 'timezone'>;

/** ScheduleApi reads and changes the automatic INGEST schedule (v0.6 round 0). */
export interface ScheduleApi {
  get(signal?: AbortSignal): Promise<IngestSchedule>;
  update(expectedRevision: number, next: IngestScheduleInput): Promise<IngestSchedule>;
}

const root = '/api/v1/admin/pipeline/schedule';

const live: ScheduleApi = {
  get: async signal => (await request<IngestSchedule>(root, { signal })).data,
  update: async (expectedRevision, next) => (await request<IngestSchedule>(root, { method: 'PUT', body: JSON.stringify({ expected_revision: expectedRevision, ...next }) })).data,
};

/** Demo mode runs nothing on a schedule; the bar explains this instead of inventing a schedule. */
const unavailable = (): never => { throw new ApiError('DEMO_UNAVAILABLE', 'The ingest schedule lives on the server; switch to live data to view or change it.', [], undefined, 409); };
const demo: ScheduleApi = { get: async () => unavailable(), update: async () => unavailable() };

/** Select the live API; demo mode reports that the schedule needs the server. */
export function scheduleApi(mode: DataMode): ScheduleApi { return mode === 'demo' ? demo : live; }

/**
 * Describe a schedule in one phrase, e.g. "Every 6 h from 01:00".
 *
 * @param schedule Anchor time and interval in minutes.
 * @returns Human description of the daily slots.
 */
export function describeSchedule(schedule: Pick<IngestSchedule, 'anchor_time' | 'interval_minutes'>): string {
  const minutes = schedule.interval_minutes;
  const every = minutes % 60 === 0 ? `${minutes / 60} h` : `${minutes} min`;
  return minutes >= 1440 ? `Daily at ${schedule.anchor_time}` : `Every ${every} from ${schedule.anchor_time}`;
}
