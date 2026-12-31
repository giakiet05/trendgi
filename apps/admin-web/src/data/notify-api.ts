import { ApiError, request } from './client';
import type { DataMode } from './contracts';

/** Editable digest schedule settings, matching `internal/notify.DigestSchedule`. */
export interface NotificationDigestInput {
  enabled: boolean;
  anchor_time: string;
  interval_minutes: number;
  timezone: string;
}

/** Stored digest schedule with the server-computed next run time. */
export interface NotificationDigestView extends NotificationDigestInput {
  next_run_at: string | null;
}

/** Editable notification settings submitted to `PUT /api/v1/admin/notifications/settings`. */
export interface NotificationSettingsInput {
  email_enabled: boolean;
  email_recipients: string[];
  telegram_enabled: boolean;
  telegram_chat_ids: string[];
  on_auto_approve: boolean;
  on_alerts: boolean;
  on_new_trend: boolean;
  on_run_summary: boolean;
  on_high_memory: boolean;
  digest: NotificationDigestInput;
}

/** Stored notification settings plus environment credential readiness and delivery telemetry. */
export interface NotificationSettings extends NotificationSettingsInput {
  email_configured: boolean;
  telegram_configured: boolean;
  memory_alerts_configured?: boolean;
  memory_alert_threshold_percent?: number;
  digest: NotificationDigestView;
  last_digest_slot: string | null;
  last_sent_at: string | null;
  last_error: string | null;
  last_error_at: string | null;
  revision: number;
  updated_at: string;
}

/** Per-channel outcome returned by `POST /api/v1/admin/notifications/test`. */
export interface NotificationChannelResult {
  channel: 'email' | 'telegram';
  status: 'sent' | 'skipped' | 'failed';
  recipients: number;
  error?: string;
}

/** Outcome of sending a test notification across enabled channels. */
export interface NotificationSendReport {
  sent_at: string;
  results: NotificationChannelResult[];
}

/** Notification API contract under `/api/v1/admin/notifications` (plan v0.9 section 3.16). */
export interface NotifyApi {
  settings(signal?: AbortSignal): Promise<NotificationSettings>;
  updateSettings(revision: number, input: NotificationSettingsInput): Promise<NotificationSettings>;
  sendTest(): Promise<NotificationSendReport>;
  sendDigest(): Promise<NotificationSendReport>;
}

const root = '/api/v1/admin/notifications';

const live: NotifyApi = {
  settings: async signal => (await request<NotificationSettings>(`${root}/settings`, { signal })).data,
  updateSettings: async (revision, input) => (await request<NotificationSettings>(`${root}/settings`, {
    method: 'PUT',
    body: JSON.stringify({ expected_revision: revision, ...input }),
  })).data,
  sendTest: async () => (await request<NotificationSendReport>(`${root}/test`, { method: 'POST' })).data,
  sendDigest: async () => (await request<NotificationSendReport>(`${root}/digest`, { method: 'POST' })).data,
};

const unavailable = (): never => {
  throw new ApiError('DEMO_UNAVAILABLE', 'Notifications run on the server; switch to live data to configure them.', [], undefined, 409);
};

const demo: NotifyApi = {
  settings: async () => unavailable(),
  updateSettings: async () => unavailable(),
  sendTest: async () => unavailable(),
  sendDigest: async () => unavailable(),
};

/**
 * Select the live or demo notification API implementation.
 *
 * @param mode Active dashboard data mode.
 * @returns NotifyApi bound to live server routes or demo stub.
 */
export function notifyApi(mode: DataMode): NotifyApi {
  return mode === 'demo' ? demo : live;
}
