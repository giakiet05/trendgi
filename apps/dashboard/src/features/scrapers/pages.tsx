import { RecordRow } from '../../components/records';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import * as Tabs from '@radix-ui/react-tabs';
import { Link, useParams } from 'react-router';
import { Pencil, Plus, Power, RefreshCw } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { isActiveRun, sources, sourceNames, type Keyword, type Page, type Seed, type Source } from '../../data/contracts';
import { ApiError } from '../../data/client';
import { Badge, BackLink, Button, Empty, ErrorBox, Field, Modal, Notice, PageHeading, Pagination, Panel, QueryState, SourceBadge, Time } from '../../components/ui';
import { pageNumber } from '../../lib/format';
import { isFacebookGroup } from '../../lib/validation';
import { useFilters } from '../../lib/hooks';
import { useSummaries } from './hooks';
import { ScraperTable } from './tiles';
import { ConfigForm } from './config-form';
import { RunButton } from './run-button';
import { KeywordForm, SeedForm } from './target-forms';
import { KeywordLifecycle } from './keyword-lifecycle';
import { RunHistory } from './runs';

/** Show all configured sources while retaining explicit partial readiness failures. */
export function ScrapersPage() {
  const summaries = useSummaries();
  return <><PageHeading title="Scrapers" description="Configuration, seeds, keywords and runs of each source; the run history of every source is below." action={<Button variant="secondary" onClick={() => {void summaries.refetch();}}><RefreshCw size={15}/>Refresh</Button>}/><QueryState query={summaries}>{summaries.data && <Panel><ScraperTable items={summaries.data}/></Panel>}</QueryState><RunHistory/></>;
}

/** Reject invalid sources before constructing source-specific query hooks. */
export function ScraperDetailPage() {
  const { source } = useParams();
  if (!sources.includes(source as Source)) return <Empty title="Invalid source"/>;
  return <SourceDetail key={source} source={source as Source}/>;
}

/** Keep source navigation and resource sub-tabs addressable by URL. */
function SourceDetail({ source }: { source: Source }) {
  const { mode } = usePreferences(), filters = useFilters(), summaries = useSummaries();
  const latestRun = summaries.data?.find(item => item.source === source)?.last_run;
  const activeRun = latestRun && isActiveRun(latestRun.status) ? latestRun : null;
  const config = useQuery({ queryKey:['scraper',mode,source,'config'], queryFn:({signal}) => scraperApi(mode).config(source,signal) });
  const section = ['config','seeds','keywords','runs'].includes(filters.params.get('section') || '') ? filters.params.get('section')! : 'config';
  return <><BackLink to="/admin/scrapers">All scrapers</BackLink><PageHeading title={sourceNames[source]} description="Changes apply only to commands submitted after saving." action={<RunButton key={`${mode}-${source}`} source={source} disabled={!config.data?.is_enabled || Boolean(activeRun)}/>}/><nav className="source-navigation" aria-label="Select scraper">{sources.map(s => <Link className={s === source ? 'active' : ''} to={`/admin/scrapers/${s}`} key={s}><SourceBadge source={s}/></Link>)}</nav><ErrorBox error={summaries.error}/>{activeRun && <Notice>This source has an active run. <Link to={`/admin/scrapers/runs/${activeRun.id}`}>Open active run to pause, resume or cancel</Link>.</Notice>}<Tabs.Root value={section} onValueChange={value => filters.set('section',value)}><Tabs.List className="resource-tabs" aria-label="Scraper resources"><Tabs.Trigger value="config">Configuration</Tabs.Trigger><Tabs.Trigger value="seeds">Seed channels</Tabs.Trigger><Tabs.Trigger value="keywords">Keywords</Tabs.Trigger><Tabs.Trigger value="runs">Runs</Tabs.Trigger></Tabs.List><Tabs.Content value="config">{config.error instanceof ApiError && config.error.code === 'SCRAPER_NOT_FOUND' ? <Panel title="Not configured"><Notice>This source has no config document in MongoDB. An operator must provision a document with the source as _id and run index bootstrap. The dashboard does not create default configurations.</Notice><Button variant="secondary" onClick={() => {void config.refetch();}}>Check again</Button></Panel> : <QueryState query={config}>{config.data && <ConfigForm key={`${mode}-${source}`} config={config.data}/>}</QueryState>}</Tabs.Content><Tabs.Content value="seeds"><Targets source={source} kind="seeds" key={`${mode}-${source}-seeds`}/></Tabs.Content><Tabs.Content value="keywords">{source === 'news' ? <Panel><Empty title="News does not support keywords" description="Use publisher seeds and RSS feeds to collect News content."/></Panel> : <Targets source={source} kind="keywords" key={`${mode}-${source}-keywords`}/>}</Tabs.Content><Tabs.Content value="runs"><RunHistory source={source}/></Tabs.Content></Tabs.Root></>;
}

/** List, edit, and toggle source-owned targets using only supported API filters. */
function Targets({ source, kind }: { source: Source; kind: 'seeds' | 'keywords' }) {
  const { mode } = usePreferences(), filters = useFilters(), client = useQueryClient();
  const [editing,setEditing] = useState<Seed | Keyword | 'new' | null>(null), [notice,setNotice] = useState('');
  const page = pageNumber(filters.params.get('page'));
  const options = { 'filter[is_active]':filters.params.get('active') || undefined, 'filter[origin]':kind === 'keywords' ? filters.params.get('origin') || undefined : undefined, 'page[number]':page, 'page[size]':10, sort:filters.params.get('sort') || (kind === 'seeds' ? 'display_name' : 'query') };
  const query = useQuery({ queryKey:['scraper',mode,source,kind,options], queryFn:async ({signal}):Promise<Page<Seed | Keyword>> => kind === 'seeds' ? scraperApi(mode).seeds(source,options,signal) : scraperApi(mode).keywords(source,options,signal) });
  const toggle = useMutation({ mutationFn:async (item:Seed | Keyword):Promise<Seed | Keyword> => 'target_key' in item ? scraperApi(mode).saveSeed(source,{ target_key:item.target_key,display_name:item.display_name,channel_config:item.channel_config,is_active:!item.is_active },item.id) : scraperApi(mode).saveKeyword(source,{query:item.query,is_active:!item.is_active,expires_at:item.expires_at ?? null},item.id), onSuccess:() => {void client.invalidateQueries({queryKey:['scraper',mode,source,kind]});setNotice('Target status updated.');} });
  return <Panel title={kind === 'seeds' ? 'Seed channels' : 'Keywords'} description={kind === 'seeds' ? 'Active channels are collected in every run.' : 'Active keywords are searched in every run.'} action={<Button onClick={() => setEditing('new')}><Plus size={15}/>{kind === 'seeds' ? 'Add seed' : 'Add keyword'}</Button>}><div className="filters"><Field label="Status"><select value={filters.params.get('active') || ''} onChange={e => filters.set('active',e.target.value)}><option value="">All</option><option value="true">Active</option><option value="false">Inactive</option></select></Field>{kind === 'keywords' && <Field label="Keyword origin"><select value={filters.params.get('origin') || ''} onChange={e => filters.set('origin',e.target.value)}><option value="">All origins</option><option value="USER">User</option><option value="TOPIC">Topic</option></select></Field>}<Field label="Sort by"><select value={options.sort} onChange={e => filters.set('sort',e.target.value)}><option value={kind === 'seeds' ? 'display_name' : 'query'}>Name A–Z</option><option value="-created_at">Recently created</option><option value="-updated_at">Recently updated</option></select></Field></div><ErrorBox error={toggle.error}/>{notice && <Notice success>{notice}</Notice>}<QueryState query={query}>{query.data && <>{query.data.items.length ? <div className="table-wrap"><table><thead><tr><th>{kind === 'seeds' ? 'Seed channel' : 'Keyword'}</th><th>{kind === 'seeds' ? 'Target key' : 'Origin'}</th><th>Status</th><th>Updated</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody>{query.data.items.map(item => { const seed = 'target_key' in item ? item : null, keyword = 'query' in item ? item : null, label = seed?.display_name || keyword?.query || ''; return <RecordRow key={item.id} onOpen={() => setEditing(item)}><td><button type="button" className="record-title record-title-button" onClick={() => setEditing(item)}>{label}</button>{seed && <small>{seed.channel_config?.publisher_id || seed.channel_config?.group || (source === 'facebook' ? isFacebookGroup(seed.target_key) ? 'Group' : 'Page' : 'Profile / channel')}</small>}{keyword?.origin.topic_id && <small className="block">Topic: <Link className="inline-link" to={`/admin/topics/${keyword.origin.topic_id}`}>{keyword.origin.topic_name || 'Unnamed topic'}</Link></small>}</td><td>{seed ? <code>{seed.target_key}</code> : keyword && <Badge value={keyword.origin.type}/>}</td><td><Badge value={item.is_active ? 'READY' : 'INACTIVE'}>{item.is_active ? 'Active' : 'Inactive'}</Badge>{keyword && <KeywordLifecycle keyword={keyword}/>}</td><td className="muted nowrap"><Time value={item.updated_at}/></td><td><div className="row-actions"><Button variant="ghost" className="icon-button" title="Edit" aria-label={`Edit ${label}`} onClick={() => setEditing(item)}><Pencil size={15}/></Button><Button variant="secondary" className={item.is_active ? 'disable-target' : 'enable-target'} disabled={toggle.isPending} aria-label={`${item.is_active ? 'Disable' : 'Enable'} ${label}`} onClick={() => {setNotice('');toggle.mutate(item);}}><Power size={15}/>{item.is_active ? 'Disable' : 'Enable'}</Button></div></td></RecordRow>; })}</tbody></table></div> : <Empty title={kind === 'seeds' ? 'No matching seeds' : 'No matching keywords'} description="Add a target or change the active-status filter."/>}<Pagination page={query.data.page} onPage={value => filters.set('page',String(value))}/></>}</QueryState><Modal open={editing !== null} onOpenChange={open => {if(!open)setEditing(null);}} title={kind === 'seeds' ? editing === 'new' ? 'Add seed channel' : 'Edit seed channel' : editing === 'new' ? 'Add keyword' : 'Edit keyword'} description={`${sourceNames[source]} · ${mode === 'demo' ? 'Changes are stored in this browser’s demo data' : 'Saved through the live backend API'}`}>{editing && (kind === 'seeds' ? <SeedForm source={source} seed={editing === 'new' ? undefined : editing as Seed} done={saved => {setEditing(null);if(saved)setNotice('Seed channel saved.');}}/> : <KeywordForm source={source} keyword={editing === 'new' ? undefined : editing as Keyword} done={saved => {setEditing(null);if(saved)setNotice('Keyword saved.');}}/>)}</Modal></Panel>;
}
