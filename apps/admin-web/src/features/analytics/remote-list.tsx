import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import { Link } from 'react-router';
import { useAnalyticsList, type AnalyticsListItem } from '../../data/analytics-queries';
import { analyticsExportUrl, useActiveNamespace, useUpdateTopicCategory, trendLabelsCsvUrl, performAction, hideTopicAction, unhideTopicAction } from '../../data/analytics-api';
import { Badge, Button, Empty, ErrorBox, Field, Modal, PageHeading, Pagination, Panel, QueryState, SourceBadge, statusNames } from '../../components/ui';
import { RecordRow } from '../../components/records';
import { SourceMix, Sparkline } from '../../components/charts';
import { useFilters } from '../../lib/hooks';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import type { Source, TopicCategory, HideReason } from '../../data/contracts';
import { AnalyticsFilters, trendSortOptions } from './filters';
import { topicDomains } from './domains';
import { hideReasons, ReasonModal } from './manual-actions';

/** Supported page sizes are restored independently for each list, with session fallback on storage denial. */
export function usePageSize(collection: string) {
  const key = `thesis.dashboard.page-size.${collection}`;
  const [size, setSize] = useState(() => { try { const value = Number(localStorage.getItem(key)); return [10, 25, 50, 100].includes(value) ? value : 25; } catch { return 25; } });
  const [error, setError] = useState<string | null>(null);
  /** Persist a supported preference; failed storage does not prevent using the selected size. */
  function save(value: number) { if (![10, 25, 50, 100].includes(value)) return; setSize(value); try { localStorage.setItem(key, String(value)); } catch { setError('Could not save preferences. Changes still apply for this session.'); } }
  return { size, save, error };
}

/** Resolve a domain code to its existing translated label without loading topic detail. */
function domainLabel(value: string | null) { return topicDomains.find(entry => entry.value === value)?.label ?? 'Unclassified'; }

/** Review a summary row without fetching detail or constructing a fake detail DTO. */
function ListReview({ row }: { row: AnalyticsListItem }) {
  const t = useT(), client = useQueryClient(), category = useUpdateTopicCategory();
  const [editing, setEditing] = useState(false), [hiding, setHiding] = useState(false), [selected, setSelected] = useState<TopicCategory>('EVENT');
  const mutation = useMutation({
    onMutate: () => client.cancelQueries({ queryKey: ['analytics'] }),
    mutationFn: (input: { action: 'hide' | 'unhide'; reason?: string; note?: string }) => performAction('hybrid', input.action === 'hide' ? hideTopicAction(row.id, { reason: input.reason as HideReason, note: input.note }) : unhideTopicAction(row.id)),
    onSuccess: () => { setHiding(false); void client.invalidateQueries({ queryKey: ['analytics'] }); },
  });
  return <div className="badge-row" onClick={event => event.stopPropagation()}>
    {row.hidden ? <Button variant="ghost" aria-label={`Unhide ${row.name}`} busy={mutation.isPending} onClick={() => mutation.mutate({ action: 'unhide' })}>{t('Unhide')}</Button>
      : <><Button variant="ghost" aria-label={`Reclassify ${row.name}`} onClick={() => { setSelected(row.category === 'GENERAL' || row.category === 'NOISE' ? row.category : 'EVENT'); setEditing(true); }}>{t('Reclassify')}</Button><Button variant="ghost" aria-label={`Hide ${row.name}`} onClick={() => setHiding(true)}>{t('Hide')}</Button>{row.reviewed && <small>{t('Edited')}</small>}</>}
    {mutation.error && !hiding && <ErrorBox error={mutation.error}/>}
    {editing && <Modal open onOpenChange={open => { if (!open) setEditing(false); }} title="Reclassify topic" description="Choose a category or return to the LLM classification."><Field label="Category"><select value={selected} onChange={event => setSelected(event.target.value as TopicCategory)}>{['EVENT', 'GENERAL', 'NOISE'].map(value => <option key={value} value={value}>{value}</option>)}</select></Field><ErrorBox error={category.error}/><div className="form-actions"><Button variant="secondary" onClick={() => category.mutate({ topicId: row.id, category: null }, { onSuccess: () => setEditing(false) })}>{t('Use LLM category')}</Button><Button busy={category.isPending} onClick={() => category.mutate({ topicId: row.id, category: selected }, { onSuccess: () => setEditing(false) })}>{t('Save')}</Button></div></Modal>}
    {hiding && <ReasonModal title="Hide topic" description="Hide this topic from the category tabs." reasons={hideReasons} confirmLabel="Hide topic" busy={mutation.isPending} error={mutation.error} onClose={() => setHiding(false)} onConfirm={(reason, note) => mutation.mutate({ action: 'hide', reason, note })}/>}
  </div>;
}

/** Render only the summary fields required by the current page of topic or trend rows. */
export function AnalyticsRows({ collection, rows, offset = 0 }: { collection: 'topics' | 'trends'; rows: AnalyticsListItem[]; offset?: number }) {
  const t = useT(), topics = collection === 'topics';
  if (!rows.length) return <Empty title={topics ? 'No matching topics' : 'No matching trends'}/>;
  return <div className="table-wrap"><table><thead><tr>{!topics && <th>#</th>}<th>{t(topics ? 'Topic' : 'Trend')}</th><th>{t('Domain')}</th><th>{t(topics ? 'Quality' : 'Status')}</th>{topics ? <th>{t('Trend')}</th> : <th>{t('Engagement')}</th>}{!topics && <th className="numeric">{t('Posts (24h)')}</th>}<th className="numeric">{t(topics ? 'Posts' : 'Total posts')}</th><th>{t('Sources')}</th><th>{t(topics ? 'Daily posts' : 'Updated')}</th>{topics && <th>{t('Review')}</th>}</tr></thead><tbody>{rows.map((row, index) => <RecordRow key={row.id} to={`/admin/${collection}/${row.id}`}>
    {!topics && <td className="rank-cell">{offset + index + 1}</td>}
    <td className="topic-cell"><Link className="record-title" to={`/admin/${collection}/${row.id}`}>{row.name}</Link>{topics && <div className="keyword-chips">{row.keywords?.map(keyword => <span className="chip" key={keyword.term}>{keyword.term}</span>)}</div>}</td>
    <td><span className="chip">{t(domainLabel(row.domain))}</span></td>
    <td><div className="badge-row"><Badge value={topics ? row.hidden ? 'HIDDEN' : row.quality ?? undefined : row.status}/>{row.hidden && <small title={row.hidden.note}>{t(row.hidden.reason)}</small>}{topics && row.flagged && <small>{t(row.noise_reason ?? 'Noise')}</small>}{!topics && <>{(row.wave ?? 1) > 1 && <small>{t('Wave {n}', { n: row.wave ?? 1 })}</small>}{row.on_story && <Badge value={row.on_story}/>}{row.label && <span title={row.label.note}><Badge value={row.label.value}/></span>}</>}</div></td>
    {topics ? <td>{row.open_trend_id ? <Link to={`/admin/trends/${row.open_trend_id}`}><Badge value={row.status}/></Link> : '—'}</td> : <td className="numeric">{number(row.engagement?.interactions_total ?? null)}{row.engagement?.views_total != null && <small>{number(row.engagement.views_total)} {t('Views')}</small>}</td>}
    {!topics && <td className="numeric"><strong>{row.items_24h == null ? '—' : number(row.items_24h)}</strong></td>}
    <td className="numeric">{number(row.size)}</td><td>{topics ? <SourceMix counts={row.sources}/> : <div className="source-stack">{Object.entries(row.sources).filter(([, count]) => (count ?? 0) > 0).map(([source]) => <SourceBadge key={source} source={source as Source}/>)}</div>}</td>
    <td>{topics ? <Sparkline values={row.sparkline ?? []} width={116}/> : date(row.updated_at)}</td>{topics && <td><ListReview row={row}/></td>}
  </RecordRow>)}</tbody></table></div>;
}

/** Browse a DB-paginated analytics list; no detail request is issued on list navigation. */
export function RemoteAnalyticsList({ collection }: { collection: 'topics' | 'trends' }) {
  const t = useT(), filters = useFilters(), preference = usePageSize(collection), topics = collection === 'topics', namespace = useActiveNamespace();
  const params = new URLSearchParams(filters.params);
  if (topics && !params.get('activity')) params.set('activity', 'ACTIVE');
  const validTabs = ['EVENT', 'GENERAL', 'NOISE', 'UNANALYZED', 'HIDDEN'];
  const tab = validTabs.includes(params.get('tab') ?? '') ? params.get('tab')! : 'EVENT';
  if (topics) params.set('tab', tab);
  const query = useAnalyticsList(collection, params, preference.size), data = query.data;
  const tabNames: Record<string, string> = { EVENT: 'Events', GENERAL: 'General', NOISE: 'Noise', UNANALYZED: 'Unanalyzed', HIDDEN: 'Hidden' };
  const statusOptions: [string, string][] = topics ? [['', 'All topics'], ...['CANDIDATE', 'RISING', 'STABLE', 'FALLING'].map(value => [value, statusNames[value]] as [string, string]), ['NONE', 'Not trending']] : [['', 'Open trends'], ['ALL', 'All statuses'], ...['CANDIDATE', 'RISING', 'STABLE', 'FALLING', 'ENDED', 'DISMISSED', 'ARCHIVED'].map(value => [value, statusNames[value]] as [string, string]), ['USER_DISMISSED', 'Dismissed by user']];
  const exportActions = <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
    <a className="button ghost" href={analyticsExportUrl(collection, params, 'csv', namespace)} download><Download size={14}/>{t('Export CSV')}</a>
    <a className="button ghost" href={analyticsExportUrl(collection, params, 'json', namespace)} download><Download size={14}/>{t('Export JSON')}</a>
    {!topics && <a className="button secondary" href={trendLabelsCsvUrl} download><Download size={14}/>{t('Export labels')}</a>}
  </div>;
  return <><PageHeading title={topics ? 'Topics' : 'Trends'} description={topics ? 'Semantic clusters grouped into Events, General subjects, and Noise.' : 'Which topics are drawing attention right now, and at which stage.'} action={exportActions}/><Panel>
    {topics && <div className="topic-tabs" role="tablist" aria-label={t('Topic categories')}>{validTabs.filter(value => value !== 'UNANALYZED' || (data?.counts.UNANALYZED ?? 0) > 0 || tab === value).map(value => <button key={value} type="button" role="tab" aria-selected={tab === value} className={`topic-tab ${tab === value ? 'active' : ''}`} onClick={() => filters.set('tab', value === 'EVENT' ? '' : value)}><span>{t(tabNames[value])}</span><span className="tab-count">{number(data?.counts[value] ?? 0)}</span></button>)}</div>}
    <AnalyticsFilters {...filters} statusOptions={statusOptions} sortOptions={topics ? [['size', 'Most posts'], ['recent', 'Recently evaluated'], ['name', 'Name A–Z']] : trendSortOptions} activity={topics} dates={!topics} risk={!topics} sentiment={!topics} labels={!topics} domain/>
    <Field label="Records per page"><select aria-label={t('Records per page')} value={preference.size} onChange={event => { preference.save(Number(event.target.value)); filters.set('page', '1'); }}>{[10, 25, 50, 100].map(size => <option key={size} value={size}>{size}</option>)}</select></Field>
    {preference.error && <p role="alert">{t(preference.error)}</p>}
    <QueryState query={query}>{data && <><AnalyticsRows collection={collection} rows={data.items} offset={(data.page.number - 1) * data.page.size}/><Pagination page={data.page} onPage={page => filters.set('page', String(page))}/></>}</QueryState>
  </Panel></>;
}
