import { useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronRight, Gauge, Hash, Hourglass, RotateCcw, Save, ShieldAlert, Users } from 'lucide-react';
import { usePreferences } from '../../app/context';
import type { QueueSetting, Source } from '../../data/contracts';
import { ApiError } from '../../data/client';
import { scraperApi } from '../../data/scraper-api';
import { Button, ErrorBox, Field, Notice, Panel } from '../../components/ui';
import { useT } from '../../lib/i18n';

type Translate = ReturnType<typeof useT>;

/** Groups in display order; only the first is open at the start because it holds the numbers changed most. */
const groups: { id: QueueSetting['group']; title: string; icon: ReactNode }[] = [
  { id: 'BATCH', title: 'Batches and daily limit', icon: <Gauge size={15}/> },
  { id: 'KEYWORDS', title: 'Keyword pace', icon: <Hash size={15}/> },
  { id: 'SEEDS', title: 'Seed pace', icon: <Users size={15}/> },
  { id: 'FAILURES', title: 'Rest after errors and blocks', icon: <ShieldAlert size={15}/> },
  { id: 'PACE', title: 'Slowing down when blocked', icon: <Hourglass size={15}/> },
];

/** Label and, where the label is not enough, explanation of each setting; an unknown key is shown as is. */
const texts: Record<string, { label: string; help?: string }> = {
  batch_size: { label: 'Targets per batch' },
  batch_wait_minutes: { label: 'Wait for a batch to fill up' },
  keywords_per_batch: { label: 'Keywords per batch', help: '0 stops keyword searches.' },
  targets_per_day: { label: 'Targets per day', help: 'Seeds and keywords together, manual runs included. 0 means no limit.' },
  keyword_interval_hours: { label: 'Search a keyword every' },
  searches_per_day: { label: 'Searches per day', help: 'YouTube allows 100 a day by default.' },
  videos_per_search: { label: 'New videos expected per search', help: 'A keyword is searched more often when it finds more than this.' },
  search_window_days: { label: 'How far back a search looks', help: 'Only used to estimate the pace; keep it equal to the scraper setting.' },
  keyword_new_hours: { label: 'A new keyword stays hot for' },
  keyword_hot_hours: { label: 'A keyword stays hot after a hit for' },
  visible_share: { label: 'Visit again after this share of visible posts is replaced', help: 'Facebook shows only the 6 to 9 newest posts without a sign-in.' },
  visible_min_interval_hours: { label: 'Shortest time between two visits' },
  visible_max_interval_hours: { label: 'Longest time between two visits' },
  busy_interval_hours: { label: 'Crawl very busy targets every' },
  active_interval_hours: { label: 'Crawl busy targets every' },
  normal_interval_hours: { label: 'Crawl normal targets every' },
  slow_interval_hours: { label: 'Crawl quiet targets every' },
  slowest_interval_hours: { label: 'Crawl silent targets every' },
  busy_posts_per_day: { label: 'Very busy from this many posts a day' },
  active_posts_per_day: { label: 'Busy from this many posts a day' },
  quiet_after_days: { label: 'Quiet after no post for' },
  silent_after_days: { label: 'Silent after no post for' },
  dormant_after_days: { label: 'Suggest turning a seed off after no post for' },
  rate_weight: { label: 'Weight of the latest crawl in the posting rate', help: 'Higher reacts faster, lower is steadier.' },
  seed_spread_hours: { label: 'Spread the first crawl of new seeds over' },
  error_pause_minutes: { label: 'First rest after a failed batch', help: 'Doubles with every further failure.' },
  blocked_pause_minutes: { label: 'First rest after a block', help: 'Doubles with every further block.' },
  max_pause_minutes: { label: 'Longest rest' },
  max_blocked_runs: { label: 'Stop after this many blocks in a row', help: '0 never stops the source; it only rests longer.' },
  failed_retry_minutes: { label: 'First retry of a failed seed after' },
  lost_retry_minutes: { label: 'First retry after a batch without an answer' },
  cancel_delay_minutes: { label: 'Wait after a cancelled batch' },
  pace_block_factor: { label: 'Stretch the gap between batches after a block by' },
  pace_max: { label: 'Longest stretch of the gap' },
  pace_recovery: { label: 'Stretch kept after a clean batch', help: '0.9 returns to the normal pace slowly.' },
  delay_start_seconds: { label: 'Starting rest between targets' },
  delay_min_seconds: { label: 'Shortest rest between targets' },
  delay_max_seconds: { label: 'Longest rest between targets' },
  delay_block_factor: { label: 'Lengthen the rest after a block by' },
  delay_recovery: { label: 'Rest kept after a clean batch', help: '0.95 shortens it by 5% each time.' },
  delay_spread: { label: 'Random variation of each rest', help: '0.3 means 30% shorter or longer.' },
};

const units: Partial<Record<QueueSetting['unit'], string>> = { SECONDS: 'seconds', MINUTES: 'minutes', HOURS: 'hours', DAYS: 'days' };

/** Default and limits of a setting, after its explanation. */
function settingHint(t: Translate, setting: QueueSetting): string {
  const help = texts[setting.key]?.help;
  return `${help ? `${t(help)} ` : ''}${t('Default {value}, from {min} to {max}.', { value: setting.default, min: setting.min, max: setting.max })}`;
}

/** Refused values in the words of this form, or null when the error is not about its fields. */
function refusedValues(t: Translate, error: unknown): string[] | null {
  if (!(error instanceof ApiError) || error.code !== 'VALIDATION_FAILED' || !error.details?.length) return null;
  const name = (key: string) => `“${t(texts[key]?.label ?? key)}”`;
  return error.details.map(({ field, message }) => {
    const label = name(field.replace(/^values\./, '')), limit = /^must not exceed (\w+)$/.exec(message), range = /^must lie between (\w+) and (\w+)$/.exec(message);
    if (limit) return t('{field} must not be larger than {other}.', { field: label, other: name(limit[1]) });
    if (range) return t('{field} must lie between {low} and {high}.', { field: label, low: name(range[1]), high: name(range[2]) });
    return `${label}: ${message}`;
  });
}

/**
 * Every number the crawl queue uses for one source (ADR-0057). A blank field uses the default. Only edited
 * fields are kept as a draft, so a save after someone else's change keeps their other values.
 *
 * @param source Source crawled by the queue.
 */
export function QueueSettingsForm({ source }: { source: Source }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient(), key = ['scraper', mode, 'queue-settings', source];
  const [draft, setDraft] = useState<Record<string, string>>({}), [notice, setNotice] = useState('');
  const query = useQuery({ queryKey: key, queryFn: ({ signal }) => scraperApi(mode).queueSettings(source, signal) });
  const settings = query.data?.settings ?? [];
  /** Text of a field: the edit, else the saved change, else blank for the default. */
  const text = (setting: QueueSetting) => draft[setting.key] ?? (setting.value === setting.default ? '' : String(setting.value));
  /** Number a field stands for; blank is the default. */
  const wanted = (setting: QueueSetting) => text(setting).trim() === '' ? setting.default : Number(text(setting));
  const dirty = settings.some(setting => wanted(setting) !== setting.value);
  const save = useMutation({
    mutationFn: () => scraperApi(mode).saveQueueSettings(source, query.data!.revision, Object.fromEntries(settings.filter(setting => wanted(setting) !== setting.default).map(setting => [setting.key, wanted(setting)]))),
    onSuccess: next => { client.setQueryData(key, next); setDraft({}); setNotice(t('Saved. The queue uses the new numbers within a minute.')); void client.invalidateQueries({ queryKey: ['scraper', mode] }); },
    // The draft stays; the fresh revision lets the next save go through.
    onError: () => { setNotice(''); void query.refetch(); },
  });
  const refused = refusedValues(t, save.error);
  return <form aria-label={t('Queue settings')} onSubmit={event => { event.preventDefault(); if (!dirty || save.isPending) return; setNotice(''); save.mutate(); }}>
    <Panel title="Queue settings" description="Numbers continuous crawling works with. Leave blank to use the default. Applies from the next batch, without a restart.">
      <ErrorBox error={query.error} retry={() => { void query.refetch(); }}/>
      {query.isPending && <p className="muted">{t('Loading data…')}</p>}
      {groups.map(group => {
        const fields = settings.filter(setting => setting.group === group.id), changed = fields.filter(setting => wanted(setting) !== setting.default).length;
        return fields.length > 0 && <details key={group.id} className="field-group queue-settings-group" open={group.id === 'BATCH' || undefined}>
          <summary className="section-label with-icon"><ChevronRight size={14} className="chevron"/>{group.icon}{t(group.title)}{changed > 0 && <span className="muted">({t('{count} changed', { count: changed })})</span>}</summary>
          <div className="form-grid">{fields.map(setting => {
            const label = t(texts[setting.key]?.label ?? setting.key), unit = units[setting.unit];
            return <Field key={setting.key} label={unit ? `${label} (${t(unit)})` : label} hint={settingHint(t, setting)}>
              <input type="number" min={setting.min} max={setting.max} step={setting.unit === 'COUNT' ? 1 : 'any'} placeholder={String(setting.default)} value={text(setting)}
                onChange={event => { setNotice(''); setDraft({ ...draft, [setting.key]: event.target.value }); }}/>
            </Field>;
          })}</div>
        </details>;
      })}
      {refused ? <div className="notice error" role="alert"><ShieldAlert size={18}/><div><strong>{t('Not saved')}</strong>{refused.map(line => <p key={line}>{line}</p>)}</div></div> : <ErrorBox error={save.error}/>}
      {notice && <Notice success>{notice}</Notice>}
      <div className="form-actions">
        <Button variant="ghost" disabled={save.isPending || settings.every(setting => wanted(setting) === setting.default)} onClick={() => { setNotice(''); setDraft(Object.fromEntries(settings.map(setting => [setting.key, '']))); }}>{t('Use all defaults')}</Button>
        <Button variant="secondary" disabled={!dirty || save.isPending} onClick={() => { setDraft({}); save.reset(); }}><RotateCcw size={15}/>{t('Reset changes')}</Button>
        <Button type="submit" disabled={!dirty} busy={save.isPending}><Save size={15}/>{t('Save queue settings')}</Button>
      </div>
    </Panel>
  </form>;
}
