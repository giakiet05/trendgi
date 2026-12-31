import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { RotateCcw, Save, Send } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { useAuth } from '../../data/auth-api';
import {
  notifyApi,
  type NotificationChannelResult,
  type NotificationSendReport,
  type NotificationSettings,
  type NotificationSettingsInput,
} from '../../data/notify-api';
import { Badge, Button, CheckField, ErrorBox, Facts, Field, Notice, PageHeading, Panel, QueryState } from '../../components/ui';
import { ScheduleCard } from '../../components/schedule-card';
import { date } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Editable form state for channels and event subscriptions (digest schedule edits live on ScheduleCard). */
interface ChannelsEventsDraft {
  email_enabled: boolean;
  email_recipients_text: string;
  telegram_enabled: boolean;
  telegram_chat_ids_text: string;
  on_auto_approve: boolean;
  on_alerts: boolean;
  on_new_trend: boolean;
  on_run_summary: boolean;
  on_high_memory: boolean;
}

/**
 * Split a comma- or newline-separated recipient list into trimmed non-empty entries.
 *
 * @param raw Raw textarea text.
 * @returns Trimmed recipient list.
 */
export function parseRecipientList(raw: string): string[] {
  return raw
    .split(/[\n,]+/)
    .map(item => item.trim())
    .filter(Boolean);
}

/**
 * Project stored notification settings into the Channels & Events form draft.
 *
 * @param settings Stored server settings.
 * @returns Initial draft matching stored settings.
 */
function toDraft(settings: NotificationSettings): ChannelsEventsDraft {
  return {
    email_enabled: settings.email_enabled,
    email_recipients_text: settings.email_recipients.join('\n'),
    telegram_enabled: settings.telegram_enabled,
    telegram_chat_ids_text: settings.telegram_chat_ids.join('\n'),
    on_auto_approve: settings.on_auto_approve,
    on_alerts: settings.on_alerts,
    on_new_trend: settings.on_new_trend,
    on_run_summary: settings.on_run_summary ?? true,
    on_high_memory: settings.on_high_memory ?? true,
  };
}

/**
 * Build the complete PUT payload from stored settings and optional partial overrides.
 *
 * @param settings Current stored settings.
 * @param patch Editable field overrides.
 * @returns Full NotificationSettingsInput payload.
 */
function toInput(settings: NotificationSettings, patch: Partial<NotificationSettingsInput> = {}): NotificationSettingsInput {
  return {
    email_enabled: settings.email_enabled,
    email_recipients: settings.email_recipients,
    telegram_enabled: settings.telegram_enabled,
    telegram_chat_ids: settings.telegram_chat_ids,
    on_auto_approve: settings.on_auto_approve,
    on_alerts: settings.on_alerts,
    on_new_trend: settings.on_new_trend,
    on_run_summary: settings.on_run_summary ?? true,
    on_high_memory: settings.on_high_memory ?? true,
    digest: {
      enabled: settings.digest.enabled,
      anchor_time: settings.digest.anchor_time,
      interval_minutes: settings.digest.interval_minutes,
      timezone: settings.digest.timezone,
    },
    ...patch,
  };
}

/**
 * Map a delivery channel result status to a Badge token styled by the shared status palette.
 *
 * @param status Result status from POST `/test`.
 * @returns Status token for Badge.
 */
function resultBadgeValue(status: NotificationChannelResult['status']): string {
  if (status === 'sent') return 'COMPLETED';
  if (status === 'failed') return 'FAILED';
  return 'SKIPPED';
}

/**
 * Operational notifications settings page (plan v0.9 section 3.16): configure Email (SMTP) and Telegram
 * recipients, choose which operational events notify, schedule the status digest and run a live test send.
 *
 * ADMIN edits and triggers test sends; VIEWER reads settings and delivery telemetry read-only.
 */
export function NotificationsPage() {
  const t = useT();
  const { mode } = usePreferences();
  const { isAdmin } = useAuth();
  const client = useQueryClient();
  const queryKey = ['notifications', mode, 'settings'];

  const query = useQuery({
    queryKey,
    enabled: mode !== 'demo',
    queryFn: ({ signal }) => notifyApi(mode).settings(signal),
  });

  const [edits, setEdits] = useState<ChannelsEventsDraft | null>(null);
  const [savedNotice, setSavedNotice] = useState(false);
  const [testReport, setTestReport] = useState<NotificationSendReport | null>(null);

  const save = useMutation({
    mutationFn: ({ revision, input }: { revision: number; input: NotificationSettingsInput }) =>
      notifyApi(mode).updateSettings(revision, input),
    onSuccess: saved => {
      client.setQueryData(queryKey, saved);
    },
    onError: () => {
      void client.invalidateQueries({ queryKey });
    },
  });

  const sendTest = useMutation({
    mutationFn: () => notifyApi(mode).sendTest(),
    onSuccess: report => {
      setTestReport(report);
      void client.invalidateQueries({ queryKey });
    },
  });

  const sendDigest = useMutation({
    mutationFn: () => notifyApi(mode).sendDigest(),
    onSuccess: report => {
      setTestReport(report);
      void client.invalidateQueries({ queryKey });
    },
  });

  if (mode === 'demo') {
    return <>
      <PageHeading title="Notifications" description="Email (SMTP) and Telegram notifications for operational alerts, auto-approved keywords and scheduled digests."/>
      <Notice>{t('Notifications run on the server only; switch to live data in System → Settings.')}</Notice>
    </>;
  }

  const data = query.data;
  const stored = data ? toDraft(data) : null;
  const draft = edits ?? stored;
  const dirty = Boolean(
    edits && stored && (
      edits.email_enabled !== stored.email_enabled ||
      edits.email_recipients_text !== stored.email_recipients_text ||
      edits.telegram_enabled !== stored.telegram_enabled ||
      edits.telegram_chat_ids_text !== stored.telegram_chat_ids_text ||
      edits.on_auto_approve !== stored.on_auto_approve ||
      edits.on_alerts !== stored.on_alerts ||
      edits.on_new_trend !== stored.on_new_trend ||
      edits.on_run_summary !== stored.on_run_summary ||
      edits.on_high_memory !== stored.on_high_memory
    ),
  );

  const change = (patch: Partial<ChannelsEventsDraft>) => {
    setSavedNotice(false);
    if (draft) setEdits({ ...draft, ...patch });
  };

  /** Persist channel toggles, recipients and event flags while keeping the stored digest schedule. */
  async function saveChannelsAndEvents() {
    if (!data || !draft) return;
    try {
      await save.mutateAsync({
        revision: data.revision,
        input: toInput(data, {
          email_enabled: draft.email_enabled,
          email_recipients: parseRecipientList(draft.email_recipients_text),
          telegram_enabled: draft.telegram_enabled,
          telegram_chat_ids: parseRecipientList(draft.telegram_chat_ids_text),
          on_auto_approve: draft.on_auto_approve,
          on_alerts: draft.on_alerts,
          on_new_trend: draft.on_new_trend,
          on_run_summary: draft.on_run_summary,
          on_high_memory: draft.on_high_memory,
        }),
      });
      setEdits(null);
      setSavedNotice(true);
    } catch {
      /* Mutation error is rendered by ErrorBox; keep the draft so the user can correct and retry. */
    }
  }

  return <>
    <PageHeading
      title="Notifications"
      description="Deliver auto-approve summaries, operational failure alerts and scheduled status digests over Email (SMTP) and Telegram. Credentials stay in server environment variables."
      action={isAdmin && data && (
        <div className="row-actions">
          <Button
            variant="secondary"
            busy={sendDigest.isPending}
            disabled={save.isPending || sendTest.isPending}
            onClick={() => { setTestReport(null); sendDigest.mutate(); }}
          >
            <Send size={15}/>{t('Send digest now')}
          </Button>
          <Button
            variant="secondary"
            busy={sendTest.isPending}
            disabled={save.isPending || sendDigest.isPending}
            onClick={() => { setTestReport(null); sendTest.mutate(); }}
          >
            <Send size={15}/>{t('Send test')}
          </Button>
        </div>
      )}
    />

    {!isAdmin && <Notice>{t('Read-only: only an ADMIN can change notification settings or send test notifications.')}</Notice>}

    <QueryState query={query}>{data && draft && <>
      <Panel
        title="Channels"
        description="Enable Email or Telegram delivery and list the recipients. A channel only sends when its server credentials are configured."
      >
        <div className="form-grid">
          <div>
            <div className="detail-pair">
              <strong>Email (SMTP)</strong>
              <Badge value={data.email_configured ? 'ACTIVE' : 'DEGRADED'}>
                {t(data.email_configured ? 'Configured' : 'Not configured')}
              </Badge>
            </div>
            {!data.email_configured && (
              <p className="muted">{t('Set')} <code>SMTP_HOST</code>, <code>SMTP_PORT</code>, <code>SMTP_USER</code>, <code>SMTP_PASSWORD</code> {t('and')} <code>SMTP_FROM</code> {t('in server environment variables.')}</p>
            )}
            <CheckField
              label="Enable email notifications"
              value={draft.email_enabled}
              disabled={!isAdmin || save.isPending}
              onChange={value => change({ email_enabled: value })}
            />
            <Field label="Email recipients" hint="One email address per line (or comma-separated).">
              <textarea
                rows={3}
                aria-label={t('Email recipients')}
                placeholder="ops@example.com"
                value={draft.email_recipients_text}
                disabled={!isAdmin || save.isPending}
                onChange={event => change({ email_recipients_text: event.target.value })}
              />
            </Field>
          </div>

          <div>
            <div className="detail-pair">
              <strong>Telegram</strong>
              <Badge value={data.telegram_configured ? 'ACTIVE' : 'DEGRADED'}>
                {t(data.telegram_configured ? 'Configured' : 'Not configured')}
              </Badge>
            </div>
            {!data.telegram_configured && (
              <p className="muted">{t('Set')} <code>TELEGRAM_BOT_TOKEN</code> {t('in server environment variables.')}</p>
            )}
            <CheckField
              label="Enable Telegram notifications"
              value={draft.telegram_enabled}
              disabled={!isAdmin || save.isPending}
              onChange={value => change({ telegram_enabled: value })}
            />
            <Field label="Telegram chat IDs" hint="Numeric chat/group IDs (e.g. -1001234567890) or @channel handles, one per line.">
              <textarea
                rows={3}
                aria-label={t('Telegram chat IDs')}
                placeholder="-1001234567890"
                value={draft.telegram_chat_ids_text}
                disabled={!isAdmin || save.isPending}
                onChange={event => change({ telegram_chat_ids_text: event.target.value })}
              />
            </Field>
          </div>
        </div>
      </Panel>

      <Panel
        title="Events"
        description="Choose which system events emit notifications on the enabled channels above."
      >
        <CheckField
          label="LLM auto-approved keywords — one grouped summary per run with scores, reasons and topic links"
          value={draft.on_auto_approve}
          disabled={!isAdmin || save.isPending}
          onChange={value => change({ on_auto_approve: value })}
        />
        <CheckField
          label="Operational alerts — immediate notice on failed pipeline, scraper (including auth expired) or backup runs (60m per-source cooldown)"
          value={draft.on_alerts}
          disabled={!isAdmin || save.isPending}
          onChange={value => change({ on_alerts: value })}
        />
        <CheckField
          label="New trends — alert when a topic opens a trend"
          value={draft.on_new_trend}
          disabled={!isAdmin || save.isPending}
          onChange={value => change({ on_new_trend: value })}
        />
        <CheckField
          label="Pipeline run summary — send one compact report after each live run (tokens, topic failures, warnings, peak RAM)"
          value={draft.on_run_summary}
          disabled={!isAdmin || save.isPending}
          onChange={value => change({ on_run_summary: value })}
        />
        <CheckField
          label="Container memory alert — warn when a container exceeds the RAM threshold (requires PROMETHEUS_URL)"
          value={draft.on_high_memory}
          disabled={!isAdmin || save.isPending}
          onChange={value => change({ on_high_memory: value })}
        />
        {data.memory_alerts_configured === false && (
          <p className="muted">{t('Set')} <code>PROMETHEUS_URL</code> {t('in server environment variables to enable container RAM alerts.')}</p>
        )}

        {savedNotice && <Notice success>{t('Notification settings saved.')}</Notice>}
        <ErrorBox error={save.error}/>
        {dirty && isAdmin && (
          <div className="form-actions">
            <Button variant="secondary" disabled={save.isPending} onClick={() => setEdits(null)}>
              <RotateCcw size={15}/>{t('Cancel')}
            </Button>
            <Button busy={save.isPending} onClick={() => { void saveChannelsAndEvents(); }}>
              <Save size={15}/>{t('Save settings')}
            </Button>
          </div>
        )}
      </Panel>

      <ScheduleCard
        title="Status digest"
        description="Periodic summary of the latest processing run, active topics, open/top trends, active/archived keywords, pending proposals and scraper health."
        schedule={data.digest}
        switchLabel="Status digest on"
        offText="Disabled."
        readOnly={!isAdmin}
        busy={save.isPending}
        error={save.error}
        onToggle={enabled => {
          setSavedNotice(false);
          save.mutate({ revision: data.revision, input: toInput(data, { digest: { ...data.digest, enabled } }) });
        }}
        onSave={edit => {
          setSavedNotice(false);
          return save.mutateAsync({
            revision: data.revision,
            input: toInput(data, {
              digest: {
                enabled: data.digest.enabled,
                anchor_time: edit.anchor_time,
                interval_minutes: edit.interval_minutes,
                timezone: data.digest.timezone,
              },
            }),
          });
        }}
      />

      <Panel title="Delivery status" description="Most recent delivery outcome across all channels.">
        <div className="detail-pair"><span>{t('Last sent')}</span><span>{data.last_sent_at ? date(data.last_sent_at) : t('Never')}</span></div>
        <div className="detail-pair"><span>{t('Last digest slot')}</span><span>{data.last_digest_slot ? date(data.last_digest_slot) : t('None yet')}</span></div>
        <div className="detail-pair"><span>{t('Last error')}</span><span>{data.last_error ? `${data.last_error}${data.last_error_at ? ` (${date(data.last_error_at)})` : ''}` : t('None')}</span></div>

        <ErrorBox error={sendTest.error ?? sendDigest.error}/>
        {testReport && (
          <div className="stack-list" role="status" aria-label={t('Test notification results')}>
            {testReport.results.map(item => (
              <div className="detail-pair" key={item.channel}>
                <span>{item.channel === 'email' ? 'Email (SMTP)' : 'Telegram'}</span>
                <span>
                  <Facts items={[<Badge value={resultBadgeValue(item.status)}>{t(item.status)}</Badge>,
                    item.recipients > 0 && t(item.recipients === 1 ? '{count} recipient' : '{count} recipients', { count: item.recipients }), item.error]}/>
                </span>
              </div>
            ))}
          </div>
        )}
      </Panel>
    </>}</QueryState>
  </>;
}
