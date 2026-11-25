import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import type { Keyword, Seed, Source } from '../../data/contracts';
import { Button, CheckField, ErrorBox, Field } from '../../components/ui';
import { normalizeKeyword, validateSeed } from '../../lib/validation';

/** Split multiline configuration into trimmed, nonempty source values. */
function lines(value: string): string[] { return value.split('\n').map(v => v.trim()).filter(Boolean); }

/** Render only the identity and channel fields supported by the selected source. */
export function SeedForm({ source, seed, done }: { source: Source; seed?: Seed; done: (saved?: boolean) => void }) {
  const { mode } = usePreferences(), client = useQueryClient(), cfg = seed?.channel_config;
  const [key,setKey] = useState(seed?.target_key || ''), [name,setName] = useState(seed?.display_name || ''), [active,setActive] = useState(seed?.is_active ?? true);
  const [group,setGroup] = useState(cfg?.group || ''), [publisher,setPublisher] = useState(cfg?.publisher_id || ''), [index,setIndex] = useState(cfg?.rss_index_url || ''), [feeds,setFeeds] = useState(cfg?.feed_urls?.join('\n') || ''), [timezone,setTimezone] = useState(cfg?.default_timezone || ''), [prefixes,setPrefixes] = useState(cfg?.feed_path_prefixes?.join('\n') || '');
  const save = useMutation({ mutationFn: () => scraperApi(mode).saveSeed(source, validateSeed(source,{ target_key:key,display_name:name,is_active:active,channel_config:source === 'news' ? { publisher_id:publisher,rss_index_url:index.trim() || undefined,feed_urls:lines(feeds),default_timezone:timezone.trim() || undefined,feed_path_prefixes:lines(prefixes) } : source === 'youtube' && group.trim() ? {group:group.trim()} : null }),seed?.id), onSuccess: () => { void client.invalidateQueries({queryKey:['scraper',mode]}); done(true); } });
  return <form onSubmit={event => {event.preventDefault();save.mutate();}}><div className="form-grid"><Field label={source === 'youtube' ? 'YouTube channel ID' : source === 'news' ? 'Publisher key' : source === 'facebook' ? 'Page name' : 'Profile handle'}><input required autoFocus value={key} onChange={e => setKey(e.target.value)} placeholder={source === 'youtube' ? 'UC…' : source === 'news' ? 'vnexpress' : source === 'facebook' ? 'thanhnien' : '@ten_channel'}/></Field><Field label="Display name"><input required value={name} onChange={e => setName(e.target.value)}/></Field>{source === 'youtube' && <Field label="Group (optional)"><input value={group} onChange={e => setGroup(e.target.value)}/></Field>}{source === 'news' && <><Field label="Publisher ID"><input required value={publisher} onChange={e => setPublisher(e.target.value)} placeholder="vnexpress.net"/></Field><Field label="RSS index URL (optional)"><input type="url" value={index} onChange={e => setIndex(e.target.value)} placeholder="https://…"/></Field><Field label="RSS feed URLs" hint="One HTTPS URL per line. Provide feeds or an RSS index."><textarea rows={3} value={feeds} onChange={e => setFeeds(e.target.value)} placeholder="https://vnexpress.net/rss/tin-moi-nhat.rss"/></Field><Field label="Timezone (optional)"><input value={timezone} onChange={e => setTimezone(e.target.value)} placeholder="Asia/Ho_Chi_Minh"/></Field><Field label="Feed path prefixes (optional)" hint="One path per line, starting with /."><textarea rows={2} value={prefixes} onChange={e => setPrefixes(e.target.value)}/></Field></>}</div><CheckField label="Include this seed in collection" value={active} onChange={setActive}/><ErrorBox error={save.error}/><div className="form-actions"><Button variant="secondary" disabled={save.isPending} onClick={() => done(false)}>Cancel</Button><Button type="submit" busy={save.isPending}>{seed ? 'Save seed' : 'Add seed'}</Button></div></form>;
}

/** Preserve keyword provenance while editing normalized search text and activation. */
export function KeywordForm({ source, keyword, done }: { source: Source; keyword?: Keyword; done: (saved?: boolean) => void }) {
  const { mode } = usePreferences(), client = useQueryClient();
  const [query,setQuery] = useState(keyword?.query || ''), [active,setActive] = useState(keyword?.is_active ?? true);
  const save = useMutation({ mutationFn: () => scraperApi(mode).saveKeyword(source,{query:normalizeKeyword(query),is_active:active},keyword?.id), onSuccess: () => {void client.invalidateQueries({queryKey:['scraper',mode]});done(true);} });
  return <form onSubmit={e => {e.preventDefault();save.mutate();}}><Field label="Keyword" hint="Normalized to lowercase with collapsed whitespace before saving; up to 200 characters."><input autoFocus required value={query} onChange={e => setQuery(e.target.value)} placeholder="For example: green travel"/></Field>{keyword?.origin.type === 'TOPIC' && <p className="muted text-sm mt">This keyword originated from a topic. Editing preserves its provenance.</p>}<CheckField label="Enable searches for this keyword" value={active} onChange={setActive}/><ErrorBox error={save.error}/><div className="form-actions"><Button variant="secondary" disabled={save.isPending} onClick={() => done(false)}>Cancel</Button><Button type="submit" busy={save.isPending}>{keyword ? 'Save keyword' : 'Add keyword'}</Button></div></form>;
}
