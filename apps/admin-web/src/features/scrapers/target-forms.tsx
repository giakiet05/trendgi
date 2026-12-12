import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { usePreferences } from '../../app/context';
import { proposalApi } from '../../data/proposal-api';
import { scraperApi } from '../../data/scraper-api';
import type { Keyword, Seed, Source } from '../../data/contracts';
import { Button, CheckField, ErrorBox, Field } from '../../components/ui';
import { normalizeKeyword, validateSeed } from '../../lib/validation';
import { useT } from '../../lib/i18n';

/** Split multiline configuration into trimmed, nonempty source values. */
function lines(value: string): string[] { return value.split('\n').map(v => v.trim()).filter(Boolean); }

/** Format an ISO timestamp into a local `datetime-local` input string (`YYYY-MM-DDTHH:mm`). */
function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

type TtlPreset = 'none' | '24' | '72' | '168' | 'custom';

/** Pick the initial TTL preset for a new or edited keyword. */
function initialPreset(keyword?: Keyword, defaultHours?: number | null): { preset: TtlPreset; custom: string } {
  if (keyword) {
    return keyword.expires_at ? { preset: 'custom', custom: toLocalInput(keyword.expires_at) } : { preset: 'none', custom: '' };
  }
  if (defaultHours == null || defaultHours <= 0) return { preset: 'none', custom: '' };
  if (defaultHours === 24 || defaultHours === 72 || defaultHours === 168) return { preset: String(defaultHours) as TtlPreset, custom: '' };
  return { preset: 'custom', custom: toLocalInput(new Date(Date.now() + defaultHours * 3_600_000).toISOString()) };
}

/** Resolve the chosen TTL preset into an ISO 8601 `expires_at` timestamp (or null for no expiry). */
function resolveExpiresAt(preset: TtlPreset, custom: string): string | null {
  if (preset === 'none') return null;
  if (preset === 'custom') {
    if (!custom) return null;
    const parsed = new Date(custom);
    return Number.isNaN(parsed.getTime()) ? null : parsed.toISOString();
  }
  return new Date(Date.now() + Number(preset) * 3_600_000).toISOString();
}

/** Render only the identity and channel fields supported by the selected source. */
export function SeedForm({ source, seed, done }: { source: Source; seed?: Seed; done: (saved?: boolean) => void }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient(), cfg = seed?.channel_config;
  const [key,setKey] = useState(seed?.target_key || ''), [name,setName] = useState(seed?.display_name || ''), [seedUrl,setSeedUrl] = useState(seed?.url || ''), [active,setActive] = useState(seed?.is_active ?? true);
  const [group,setGroup] = useState(cfg?.group || ''), [publisher,setPublisher] = useState(cfg?.publisher_id || ''), [index,setIndex] = useState(cfg?.rss_index_url || ''), [feeds,setFeeds] = useState(cfg?.feed_urls?.join('\n') || ''), [timezone,setTimezone] = useState(cfg?.default_timezone || ''), [prefixes,setPrefixes] = useState(cfg?.feed_path_prefixes?.join('\n') || '');
  const save = useMutation({ mutationFn: () => scraperApi(mode).saveSeed(source, validateSeed(source,{ target_key:key,display_name:name,url:seedUrl.trim() || undefined,is_active:active,channel_config:source === 'news' ? { publisher_id:publisher,rss_index_url:index.trim() || undefined,feed_urls:lines(feeds),default_timezone:timezone.trim() || undefined,feed_path_prefixes:lines(prefixes) } : source === 'youtube' && group.trim() ? {group:group.trim()} : null }),seed?.id), onSuccess: () => { void client.invalidateQueries({queryKey:['scraper',mode]}); done(true); } });
  return <form onSubmit={event => {event.preventDefault();save.mutate();}}><div className="form-grid"><Field label={source === 'youtube' ? 'YouTube channel ID' : source === 'news' ? 'Publisher key' : source === 'facebook' ? 'Page or Group' : 'Profile handle'} hint={source === 'facebook' ? 'A Page name, groups/<group ID>, or a pasted Page or Group link. Only public Groups are collected.' : undefined}><input required autoFocus value={key} onChange={e => setKey(e.target.value)} placeholder={source === 'youtube' ? 'UC…' : source === 'news' ? 'vnexpress' : source === 'facebook' ? 'thanhnien or groups/1179298712550391' : '@ten_channel'}/></Field><Field label="Display name"><input required value={name} onChange={e => setName(e.target.value)}/></Field><Field label="URL (optional)" hint="Link to open this channel directly. Leave blank to derive from target key."><input type="url" value={seedUrl} onChange={e => setSeedUrl(e.target.value)} placeholder="https://…"/></Field>{source === 'youtube' && <Field label="Group (optional)"><input value={group} onChange={e => setGroup(e.target.value)}/></Field>}{source === 'news' && <><Field label="Publisher ID"><input required value={publisher} onChange={e => setPublisher(e.target.value)} placeholder="vnexpress.net"/></Field><Field label="RSS index URL (optional)"><input type="url" value={index} onChange={e => setIndex(e.target.value)} placeholder="https://…"/></Field><Field label="RSS feed URLs" hint="One HTTPS URL per line. Provide feeds or an RSS index."><textarea rows={3} value={feeds} onChange={e => setFeeds(e.target.value)} placeholder="https://vnexpress.net/rss/tin-moi-nhat.rss"/></Field><Field label="Timezone (optional)"><input value={timezone} onChange={e => setTimezone(e.target.value)} placeholder="Asia/Ho_Chi_Minh"/></Field><Field label="Feed path prefixes (optional)" hint="One path per line, starting with /."><textarea rows={2} value={prefixes} onChange={e => setPrefixes(e.target.value)}/></Field></>}</div><CheckField label="Include this seed in collection" value={active} onChange={setActive}/><ErrorBox error={save.error}/><div className="form-actions"><Button variant="secondary" disabled={save.isPending} onClick={() => done(false)}>{t('Cancel')}</Button><Button type="submit" busy={save.isPending}>{t(seed ? 'Save seed' : 'Add seed')}</Button></div></form>;
}

/**
 * Create or edit a scraper keyword with optional TTL (presets or custom expiry timestamp) for USER keywords.
 * Defaults for new keywords follow `keyword_policy.user_keyword_default_ttl_hours` (plan v0.9 3.13).
 */
export function KeywordForm({ source, keyword, done }: { source: Source; keyword?: Keyword; done: (saved?: boolean) => void }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient();
  const policyQuery = useQuery({ queryKey: ['keyword-policy', mode], queryFn: ({ signal }) => proposalApi(mode).policy(signal) });
  const init = initialPreset(keyword, policyQuery.data?.user_keyword_default_ttl_hours);
  const [query, setQuery] = useState(keyword?.query || '');
  const [active, setActive] = useState(keyword?.is_active ?? true);
  const [preset, setPreset] = useState<TtlPreset>(init.preset);
  const [customExpiry, setCustomExpiry] = useState(init.custom);
  const [touchedTtl, setTouchedTtl] = useState(false);

  const effectivePreset: TtlPreset = !keyword && !touchedTtl && policyQuery.data ? initialPreset(undefined, policyQuery.data.user_keyword_default_ttl_hours).preset : preset;
  const effectiveCustom: string = !keyword && !touchedTtl && policyQuery.data ? initialPreset(undefined, policyQuery.data.user_keyword_default_ttl_hours).custom : customExpiry;

  const isTopic = keyword?.origin.type === 'TOPIC';
  const save = useMutation({
    mutationFn: () => scraperApi(mode).saveKeyword(
      source,
      {
        query: normalizeKeyword(query),
        is_active: active,
        expires_at: isTopic ? (keyword?.expires_at ?? null) : resolveExpiresAt(effectivePreset, effectiveCustom),
      },
      keyword?.id,
    ),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['scraper', mode] }); done(true); },
  });

  return <form onSubmit={e => { e.preventDefault(); save.mutate(); }}>
    <Field label="Keyword" hint="Normalized to lowercase with collapsed whitespace before saving; up to 200 characters.">
      <input autoFocus required value={query} onChange={e => setQuery(e.target.value)} placeholder={t('For example: green travel')}/>
    </Field>
    {isTopic ? <p className="muted text-sm mt">{t('This keyword originated from a topic. Editing preserves its provenance; its TTL follows the expiry policy.')}</p> : <>
      <Field label="Expiry (TTL)" hint="Optional end of life for this keyword. Expired keywords move to Archive and can be restored.">
        <select aria-label={t('Expiry (TTL)')} value={effectivePreset} onChange={e => { setTouchedTtl(true); setPreset(e.target.value as TtlPreset); }}>
          <option value="none">{t('No expiry')}</option>
          <option value="24">{t('24 hours')}</option>
          <option value="72">{t('3 days')}</option>
          <option value="168">{t('7 days')}</option>
          <option value="custom">{t('Custom date & time')}</option>
        </select>
      </Field>
      {effectivePreset === 'custom' && <Field label="Expires at">
        <input type="datetime-local" aria-label={t('Expires at')} required value={effectiveCustom} onChange={e => { setTouchedTtl(true); setCustomExpiry(e.target.value); }}/>
      </Field>}
    </>}
    <CheckField label="Enable searches for this keyword" value={active} onChange={setActive}/>
    <ErrorBox error={save.error}/>
    <div className="form-actions">
      <Button variant="secondary" disabled={save.isPending} onClick={() => done(false)}>{t('Cancel')}</Button>
      <Button type="submit" busy={save.isPending}>{t(keyword ? 'Save keyword' : 'Add keyword')}</Button>
    </div>
  </form>;
}
