import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import * as Tabs from '@radix-ui/react-tabs';
import { Link, useParams } from 'react-router';
import { Archive, ExternalLink, Pencil, Plus, Power, RefreshCw, RotateCcw, Trash2 } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { proposalApi } from '../../data/proposal-api';
import { scraperApi } from '../../data/scraper-api';
import { isActiveRun, sources, sourceNames, type Keyword, type KeywordPolicy, type Page, type Seed, type Source } from '../../data/contracts';
import { ApiError } from '../../data/client';
import { Badge, BackLink, Button, Empty, ErrorBox, Field, Modal, Notice, PageHeading, Pagination, Panel, QueryState, SourceBadge, Time } from '../../components/ui';
import { pageNumber } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { isFacebookGroup, seedHref } from '../../lib/validation';
import { useFilters } from '../../lib/hooks';
import { useSummaries } from './hooks';
import { ScraperTable } from './tiles';
import { ConfigForm } from './config-form';
import { RunButton } from './run-button';
import { KeywordForm, SeedForm } from './target-forms';
import { archiveRetentionRemaining, KeywordLifecycle, keywordTtlInfo, stopReasonNames } from './keyword-lifecycle';
import { RunHistory } from './runs';
import { crawlFilters, DisableMatching, SeedCrawlCells } from './seed-crawl';
import { applyToEach, BulkBar, ConfirmDelete, useSelection, type BulkOutcome } from './bulk-actions';

/** Show all configured sources while retaining explicit partial readiness failures. */
export function ScrapersPage() {
  const t = useT(), summaries = useSummaries();
  return <><PageHeading title="Scrapers" description="Configuration, seeds, keywords and runs of each source; the run history of every source is below." action={<Button variant="secondary" onClick={() => {void summaries.refetch();}}><RefreshCw size={15}/>{t('Refresh')}</Button>}/><QueryState query={summaries}>{summaries.data && <Panel><ScraperTable items={summaries.data}/></Panel>}</QueryState><RunHistory/></>;
}

/** Reject invalid sources before constructing source-specific query hooks. */
export function ScraperDetailPage() {
  const { source } = useParams();
  if (!sources.includes(source as Source)) return <Empty title="Invalid source"/>;
  return <SourceDetail key={source} source={source as Source}/>;
}

/** Keep source navigation and resource sub-tabs addressable by URL. */
function SourceDetail({ source }: { source: Source }) {
  const t = useT(), { mode } = usePreferences(), filters = useFilters(), summaries = useSummaries();
  const latestRun = summaries.data?.find(item => item.source === source)?.last_run;
  const queue = summaries.data?.find(item => item.source === source)?.queue;
  const activeRun = latestRun && isActiveRun(latestRun.status) ? latestRun : null;
  const config = useQuery({ queryKey:['scraper',mode,source,'config'], queryFn:({signal}) => scraperApi(mode).config(source,signal) });
  const section = ['config','seeds','keywords','runs'].includes(filters.params.get('section') || '') ? filters.params.get('section')! : 'config';
  return <>
    <BackLink to="/admin/scrapers">All scrapers</BackLink>
    <PageHeading title={sourceNames[source]} description="Changes apply only to commands submitted after saving." action={<RunButton key={`${mode}-${source}`} source={source} queue={queue} disabled={!config.data?.is_enabled || Boolean(activeRun)}/>}/>
    <nav className="source-navigation" aria-label={t('Select scraper')}>{sources.map(s => <Link className={s === source ? 'active' : ''} to={`/admin/scrapers/${s}`} key={s}><SourceBadge source={s}/></Link>)}</nav>
    <ErrorBox error={summaries.error}/>
    {activeRun && <Notice>{t('This source has an active run.')} <Link to={`/admin/scrapers/runs/${activeRun.id}`}>{t('Open active run to pause, resume or cancel')}</Link>.</Notice>}
    <Tabs.Root value={section} onValueChange={value => filters.set('section',value)}>
      <Tabs.List className="resource-tabs" aria-label={t('Scraper resources')}>
        <Tabs.Trigger value="config">{t('Configuration')}</Tabs.Trigger>
        <Tabs.Trigger value="seeds">{t('Seed channels')}</Tabs.Trigger>
        <Tabs.Trigger value="keywords">{t('Keywords')}</Tabs.Trigger>
        <Tabs.Trigger value="runs">{t('Runs')}</Tabs.Trigger>
      </Tabs.List>
      <Tabs.Content value="config">{config.error instanceof ApiError && config.error.code === 'SCRAPER_NOT_FOUND' ? <Panel title="Not configured"><Notice>{t('This source has no config document in MongoDB. An operator must provision a document with the source as _id and run index bootstrap. The dashboard does not create default configurations.')}</Notice><Button variant="secondary" onClick={() => {void config.refetch();}}>{t('Check again')}</Button></Panel> : <QueryState query={config}>{config.data && !summaries.isPending && <ConfigForm key={`${mode}-${source}`} config={config.data}/>}</QueryState>}</Tabs.Content>
      <Tabs.Content value="seeds"><Targets source={source} kind="seeds" key={`${mode}-${source}-seeds`}/></Tabs.Content>
      <Tabs.Content value="keywords">{source === 'news' ? <Panel><Empty title="News does not support keywords" description="Use publisher seeds and RSS feeds to collect News content."/></Panel> : <KeywordsSection source={source} key={`${mode}-${source}-keywords`}/>}</Tabs.Content>
      <Tabs.Content value="runs"><RunHistory source={source}/></Tabs.Content>
    </Tabs.Root>
  </>;
}

/** Separate active/disabled scraper keywords from the Archive tab (with Restore and retention countdown, plan v0.9 3.13). */
function KeywordsSection({ source }: { source: Source }) {
  const t = useT(), { mode } = usePreferences(), filters = useFilters();
  const view = filters.params.get('archived') === 'true' ? 'archive' : 'active';
  const policyQuery = useQuery({ queryKey: ['keyword-policy', mode], queryFn: ({ signal }) => proposalApi(mode).policy(signal) });
  return <Tabs.Root value={view} onValueChange={value => filters.set('archived', value === 'archive' ? 'true' : '')}>
    <Tabs.List className="resource-tabs sub-tabs" aria-label={t('Keyword views')}>
      <Tabs.Trigger value="active">{t('Keywords')}</Tabs.Trigger>
      <Tabs.Trigger value="archive">{t('Archive')}</Tabs.Trigger>
    </Tabs.List>
    <Tabs.Content value="active"><Targets source={source} kind="keywords" policy={policyQuery.data}/></Tabs.Content>
    <Tabs.Content value="archive"><ArchivedKeywords source={source} policy={policyQuery.data}/></Tabs.Content>
  </Tabs.Root>;
}

/** Archived keywords hidden from the active list, with Restore and retention countdown. */
function ArchivedKeywords({ source, policy }: { source: Source; policy?: KeywordPolicy }) {
  const t = useT(), { mode } = usePreferences(), filters = useFilters(), client = useQueryClient();
  const [notice, setNotice] = useState('');
  const page = pageNumber(filters.params.get('page'));
  const options = { 'filter[archived]': 'true', 'filter[origin]': filters.params.get('origin') || undefined, 'page[number]': page, 'page[size]': 10, sort: filters.params.get('sort') || '-updated_at' };
  const query = useQuery({ queryKey: ['scraper', mode, source, 'keywords', 'archive', options], queryFn: ({ signal }) => scraperApi(mode).keywords(source, options, signal) });
  const restore = useMutation({
    mutationFn: (keyword: Keyword) => scraperApi(mode).restoreKeyword(source, keyword.id),
    onSuccess: restored => {
      setNotice(t('Restored “{query}” with a fresh TTL.', { query: restored.query }));
      void client.invalidateQueries({ queryKey: ['scraper', mode, source, 'keywords'] });
    },
  });
  const [deleting, setDeleting] = useState<Keyword | null>(null);
  const remove = useMutation({
    mutationFn: (keyword: Keyword) => scraperApi(mode).deleteKeyword(source, keyword.id),
    onSuccess: (_, keyword) => {
      setDeleting(null);
      setNotice(t('Deleted “{query}”.', { query: keyword.query }));
      void client.invalidateQueries({ queryKey: ['scraper', mode, source, 'keywords'] });
    },
  });
  const retentionDays = policy?.keyword_archive_retention_days ?? 7;
  return <Panel title="Archived keywords" description={retentionDays > 0 ? t('Expired and archived keywords stay here for {days} days before automatic deletion. Restore one to re-enable it with a fresh TTL.', { days: retentionDays }) : 'Expired and archived keywords are kept here indefinitely. Restore one to re-enable it with a fresh TTL.'}>
    <div className="filters">
      <Field label="Keyword origin"><select value={filters.params.get('origin') || ''} onChange={e => filters.set('origin', e.target.value)}><option value="">{t('All origins')}</option><option value="USER">{t('User')}</option><option value="TOPIC">{t('Topic')}</option></select></Field>
    </div>
    <ErrorBox error={restore.error}/>
    {notice && <Notice success>{notice}</Notice>}
    <QueryState query={query}>{query.data && <>
      {query.data.items.length ? <div className="table-wrap"><table className="keywords-table">
        <thead><tr><th>{t('Keyword')}</th><th>{t('Origin')}</th><th>{t('Archived')}</th><th>{t('Retention')}</th><th><span className="sr-only">{t('Actions')}</span></th></tr></thead>
        <tbody>{query.data.items.map(keyword => <tr key={keyword.id}>
          <td>
            <strong className="record-title">{keyword.query}</strong>
            {keyword.origin.topic_id && <small className="block">{t('Topic')}: <Link className="inline-link" to={`/admin/topics/${keyword.origin.topic_id}`}>{keyword.origin.topic_name || t('Unnamed topic')}</Link></small>}
          </td>
          <td><Badge value={keyword.origin.type}/></td>
          <td>
            <Badge value="ARCHIVED"/>
            {keyword.disabled_reason && <small className="block muted">{t(stopReasonNames[keyword.disabled_reason])}</small>}
            <small className="block muted"><Time value={keyword.archived_at ?? keyword.disabled_at}/></small>
          </td>
          <td className="muted nowrap">{archiveRetentionRemaining(keyword.archived_at, retentionDays)}</td>
          <td><div className="row-actions">
            <Button variant="secondary" busy={restore.isPending} aria-label={`Restore ${keyword.query}`} onClick={() => { setNotice(''); restore.mutate(keyword); }}><RotateCcw size={14}/>{t('Restore')}</Button>
            <Button variant="ghost" className="icon-button danger-icon" title={t('Delete')} aria-label={`Delete ${keyword.query}`} onClick={() => { setNotice(''); remove.reset(); setDeleting(keyword); }}><Trash2 size={15}/></Button>
          </div></td>
        </tr>)}</tbody>
      </table></div> : <Empty title="Archive is empty" description="Keywords whose TTL elapsed or that you archived appear here."/>}
      <Pagination page={query.data.page} onPage={value => filters.set('page', String(value))}/>
    </>}</QueryState>
    <ConfirmDelete labels={deleting ? [deleting.query] : []} busy={remove.isPending} error={remove.error}
      onCancel={() => setDeleting(null)} onConfirm={() => { if (deleting) remove.mutate(deleting); }}/>
  </Panel>;
}

/** List, edit, toggle and archive source-owned targets using only supported API filters. */
function Targets({ source, kind, policy }: { source: Source; kind: 'seeds' | 'keywords'; policy?: KeywordPolicy }) {
  const t = useT(), { mode } = usePreferences(), filters = useFilters(), client = useQueryClient();
  const [editing, setEditing] = useState<Seed | Keyword | 'new' | null>(null), [notice, setNotice] = useState('');
  const page = pageNumber(filters.params.get('page'));
  // News reads feeds and has no per-seed crawl state.
  const tracked = kind === 'seeds' && source !== 'news', summaries = useSummaries();
  const queued = Boolean(summaries.data?.find(item => item.source === source)?.queue);
  const crawl = tracked ? crawlFilters.find(option => option.value === filters.params.get('crawl'))?.value : undefined;
  const options = {
    'filter[crawl]': crawl,
    'filter[is_active]': filters.params.get('active') || undefined,
    'filter[origin]': kind === 'keywords' ? filters.params.get('origin') || undefined : undefined,
    'filter[archived]': kind === 'keywords' ? 'false' : undefined,
    'page[number]': page, 'page[size]': 25,
    sort: filters.params.get('sort') || (kind === 'seeds' ? 'display_name' : 'query'),
  };
  const query = useQuery({ queryKey: ['scraper', mode, source, kind, options], queryFn: async ({ signal }): Promise<Page<Seed | Keyword>> => kind === 'seeds' ? scraperApi(mode).seeds(source, options, signal) : scraperApi(mode).keywords(source, options, signal) });
  /** Save one target with the given activation, keeping its other fields. */
  const setActive = (item: Seed | Keyword, active: boolean): Promise<Seed | Keyword> => 'target_key' in item
    ? scraperApi(mode).saveSeed(source, { target_key: item.target_key, display_name: item.display_name, url: item.url, channel_config: item.channel_config, is_active: active }, item.id)
    : scraperApi(mode).saveKeyword(source, { query: item.query, is_active: active, expires_at: item.expires_at ?? null }, item.id);
  /** Permanently delete one target. */
  const remove = (item: Seed | Keyword): Promise<void> => 'target_key' in item ? scraperApi(mode).deleteSeed(source, item.id) : scraperApi(mode).deleteKeyword(source, item.id);
  const refresh = () => { void client.invalidateQueries({ queryKey: ['scraper', mode, source] }); void client.invalidateQueries({ queryKey: ['scraper', mode, 'topic-keywords'] }); };
  const toggle = useMutation({
    mutationFn: (item: Seed | Keyword) => setActive(item, !item.is_active),
    onSuccess: () => { refresh(); setNotice(t('Target status updated.')); },
  });
  const items = query.data?.items ?? [], selection = useSelection(items.map(item => item.id));
  const [deleting, setDeleting] = useState<(Seed | Keyword)[]>([]);
  const bulk = useMutation({
    mutationFn: ({ action, targets }: { action: 'enable' | 'disable' | 'delete'; targets: (Seed | Keyword)[] }): Promise<BulkOutcome> => action === 'delete'
      ? applyToEach(targets, remove)
      : applyToEach(targets.filter(item => item.is_active !== (action === 'enable')), item => setActive(item, action === 'enable')),
    onSuccess: (outcome, { action }) => {
      refresh();
      if (!outcome.failed) { selection.clear(); setDeleting([]); }
      setNotice(t(action === 'delete' ? 'Deleted {done} targets.' : 'Updated {done} targets.', { done: outcome.done }) + (outcome.failed ? ` ${t('{failed} failed.', { failed: outcome.failed })}` : ''));
    },
  });
  const selectedItems = items.filter(item => selection.selected.has(item.id));
  const labelOf = (item: Seed | Keyword) => 'target_key' in item ? item.display_name || item.target_key : item.query;
  const archive = useMutation({
    mutationFn: (keyword: Keyword) => scraperApi(mode).archiveKeyword(source, keyword.id),
    onSuccess: archived => { void client.invalidateQueries({ queryKey: ['scraper', mode, source, 'keywords'] }); setNotice(t('Archived “{query}”.', { query: archived.query })); },
  });

  return <Panel title={kind === 'seeds' ? 'Seed channels' : 'Keywords'} description={kind === 'seeds' ? queued ? 'Active channels are crawled on their own due time; busy channels more often.' : 'Active channels are collected in every run.' : 'Active keywords are searched in every run. Expired keywords move to the Archive tab.'} action={<Button onClick={() => setEditing('new')}><Plus size={15}/>{t(kind === 'seeds' ? 'Add seed' : 'Add keyword')}</Button>}>
    <div className="filters">
      <Field label="Status"><select value={filters.params.get('active') || ''} onChange={e => filters.set('active', e.target.value)}><option value="">{t('All')}</option><option value="true">{t('Active')}</option><option value="false">{t('Inactive')}</option></select></Field>
      {tracked && <Field label="Crawl result"><select value={crawl ?? ''} onChange={e => filters.set('crawl', e.target.value)}><option value="">{t('All')}</option>{crawlFilters.map(option => <option key={option.value} value={option.value}>{t(option.label)}</option>)}</select></Field>}
      {kind === 'keywords' && <Field label="Keyword origin"><select value={filters.params.get('origin') || ''} onChange={e => filters.set('origin', e.target.value)}><option value="">{t('All origins')}</option><option value="USER">{t('User')}</option><option value="TOPIC">{t('Topic')}</option></select></Field>}
      <Field label="Sort by"><select value={options.sort} onChange={e => filters.set('sort', e.target.value)}><option value={kind === 'seeds' ? 'display_name' : 'query'}>{t('Name A–Z')}</option><option value="-created_at">{t('Recently created')}</option><option value="-updated_at">{t('Recently updated')}</option></select></Field>
    </div>
    <ErrorBox error={toggle.error ?? archive.error ?? (deleting.length ? undefined : bulk.error ?? bulk.data?.error)}/>
    {notice && <Notice success>{notice}</Notice>}
    {crawl && <DisableMatching key={crawl} source={source} filter={crawl} onDone={outcome => { refresh(); setNotice(t('Disabled {done} seeds.', { done: outcome.done }) + (outcome.failed ? ` ${t('{failed} failed.', { failed: outcome.failed })}` : '')); }}/>}
    <BulkBar count={selectedItems.length} busy={bulk.isPending} onClear={selection.clear}
      onAction={action => { setNotice(''); if (action === 'delete') { bulk.reset(); setDeleting(selectedItems); } else bulk.mutate({ action, targets: selectedItems }); }}/>
    <QueryState query={query}>{query.data && <>
      {query.data.items.length ? <div className="table-wrap"><table className={`${kind}-table`}>
        <thead><tr>
          <th className="select-cell"><input type="checkbox" aria-label={t('Select all on this page')} checked={items.length > 0 && selectedItems.length === items.length}
            ref={element => { if (element) element.indeterminate = selectedItems.length > 0 && selectedItems.length < items.length; }}
            onChange={event => selection.setAll(event.target.checked)}/></th>
          <th>{t(kind === 'seeds' ? 'Seed channel' : 'Keyword')}</th>
          <th>{t(kind === 'seeds' ? 'Target key' : 'Origin')}</th>
          <th>{t('Status')}</th>
          {kind === 'keywords' && <><th>{t('TTL')}</th><th>{t('Remaining')}</th></>}
          {tracked ? <><th>{t('Last crawl')}</th>{queued && <th>{t('Next crawl')}</th>}<th>{t('Posts per day')}</th></> : <th>{t('Updated')}</th>}
          <th><span className="sr-only">{t('Actions')}</span></th>
        </tr></thead>
        <tbody>{query.data.items.map(item => {
          const seed = 'target_key' in item ? item : null, keyword = 'query' in item ? item : null, label = seed?.display_name || keyword?.query || '';
          const ttl = keyword ? keywordTtlInfo(keyword, policy) : null;
          // Only the Edit button opens the editor: a click on the row is for reading and selecting (Kiệt's request).
          return <tr key={item.id} className={selection.selected.has(item.id) ? 'selected' : undefined}>
            <td className="select-cell"><input type="checkbox" aria-label={`${t('Select')} ${label}`} checked={selection.selected.has(item.id)} onChange={event => selection.toggle(item.id, event.target.checked)}/></td>
            <td>
              {seed && seedHref(source, seed) ? (
                <a className="record-title inline-link" href={seedHref(source, seed)!} target="_blank" rel="noopener noreferrer" title={seedHref(source, seed)!}>
                  {label} <ExternalLink size={13} style={{ display: 'inline', verticalAlign: '-2px' }}/>
                </a>
              ) : (
                <strong className="record-title">{label}</strong>
              )}
              {seed && <small className="block">{seed.channel_config?.publisher_id || seed.channel_config?.group || t(source === 'facebook' ? isFacebookGroup(seed.target_key) ? 'Group' : 'Page' : 'Profile / channel')}</small>}
              {keyword?.origin.topic_id && <small className="block">{t('Topic')}: <Link className="inline-link" to={`/admin/topics/${keyword.origin.topic_id}`}>{keyword.origin.topic_name || t('Unnamed topic')}</Link></small>}
            </td>
            <td>{seed ? <code>{seed.target_key}</code> : keyword && <Badge value={keyword.origin.type}/>}</td>
            <td><Badge value={item.is_active ? 'READY' : 'INACTIVE'}>{t(item.is_active ? 'Active' : 'Inactive')}</Badge>{keyword && <KeywordLifecycle keyword={keyword}/>}</td>
            {ttl && <>
              <td className="muted nowrap">{ttl.ttl}</td>
              <td className="muted nowrap" title={ttl.expiresAt ?? undefined}>{ttl.remaining}</td>
            </>}
            {tracked && seed ? <SeedCrawlCells seed={seed} queued={queued}/> : <td className="muted nowrap"><Time value={item.updated_at}/></td>}
            <td><div className="row-actions">
              <Button variant="ghost" className="icon-button" title={t('Edit')} aria-label={`Edit ${label}`} onClick={() => setEditing(item)}><Pencil size={15}/></Button>
              <Button variant="secondary" className={item.is_active ? 'disable-target' : 'enable-target'} disabled={toggle.isPending} aria-label={`${item.is_active ? 'Disable' : 'Enable'} ${label}`} onClick={() => { setNotice(''); toggle.mutate(item); }}><Power size={15}/>{t(item.is_active ? 'Disable' : 'Enable')}</Button>
              {keyword && <Button variant="ghost" className="icon-button" title={t('Archive')} aria-label={`Archive ${label}`} disabled={archive.isPending} onClick={() => { setNotice(''); archive.mutate(keyword); }}><Archive size={15}/></Button>}
              <Button variant="ghost" className="icon-button danger-icon" title={t('Delete')} aria-label={`Delete ${label}`} disabled={bulk.isPending} onClick={() => { setNotice(''); bulk.reset(); setDeleting([item]); }}><Trash2 size={15}/></Button>
            </div></td>
          </tr>;
        })}</tbody>
      </table></div> : <Empty title={kind === 'seeds' ? 'No matching seeds' : 'No matching keywords'} description="Add a target or change the active-status filter."/>}
      <Pagination page={query.data.page} onPage={value => filters.set('page', String(value))}/>
    </>}</QueryState>
    <ConfirmDelete labels={deleting.map(labelOf)} busy={bulk.isPending} error={bulk.error ?? bulk.data?.error}
      onCancel={() => setDeleting([])} onConfirm={() => bulk.mutate({ action: 'delete', targets: deleting })}/>
    <Modal open={editing !== null} onOpenChange={open => { if (!open) setEditing(null); }} title={kind === 'seeds' ? editing === 'new' ? 'Add seed channel' : 'Edit seed channel' : editing === 'new' ? 'Add keyword' : 'Edit keyword'} description={`${sourceNames[source]} · ${t(mode === 'demo' ? 'Changes are stored in this browser’s demo data' : 'Saved through the live backend API')}`}>
      {editing && (kind === 'seeds' ? <SeedForm source={source} seed={editing === 'new' ? undefined : editing as Seed} done={saved => { setEditing(null); if (saved) setNotice(t('Seed channel saved.')); }}/> : <KeywordForm source={source} keyword={editing === 'new' ? undefined : editing as Keyword} done={saved => { setEditing(null); if (saved) setNotice(t('Keyword saved.')); }}/>)}
    </Modal>
  </Panel>;
}
