import { useState } from 'react';
import { Search, SlidersHorizontal } from 'lucide-react';
import { sources, sourceNames } from '../../data/contracts';
import { SearchInput } from '../../components/search-input';
import { Button, Field, statusNames } from '../../components/ui';
import { useT } from '../../lib/i18n';
import { topicDomains, UNCLASSIFIED_DOMAIN } from './domains';

/** Sort choices of a list: `[value, label]`, the first one being the default. */
export type SortOptions = readonly (readonly [string, string])[];

export const trendSortOptions: SortOptions = [['', 'Highest score'], ['posts', 'Most posts in 24h'], ['growth', 'Fastest growing'], ['started', 'Recently opened'], ['updated', 'Recently updated'], ['name', 'Name A–Z']];

export const topicSortOptions: SortOptions = [['size', 'Most posts'], ['recent', 'Recently seen'], ['name', 'Name A–Z']];

/** Sentiment filter choices (`sentiment` param); NONE keeps trends without an analysis. */
export const sentimentOptions: SortOptions = [['POSITIVE', 'Positive'], ['NEUTRAL', 'Neutral'], ['NEGATIVE', 'Negative'], ['NONE', 'Not analyzed']];

/**
 * Bind analytical list controls to URL state, retaining shareable navigation.
 * @param statusOptions Status filter choices as `[value, label]`; the first one (value `''`) is the default. Omitted hides the filter.
 * @param topics Topics offered in the topic filter; omitted hides the filter.
 * @param sortOptions Sort choices; omitted hides the sort control.
 * @param dates Whether the from/to date filters are shown.
 * @param labels Whether the trend label filter (`label` param: CONFIRMED, FALSE_ALARM, NONE) is shown.
 * @param activity Whether the topic lifecycle filter (`activity` param: ACTIVE by default, DORMANT, ARCHIVED, ALL) is shown.
 * @param domain Whether the domain filter (`domain` param: a domain code or UNCLASSIFIED, plan v0.9.1 3.13) is shown.
 */
export function AnalyticsFilters({ params, set, clear, statusOptions, risk = false, sentiment = false, topics, sortOptions, search = true, dates = true, labels = false, activity = false, domain = false }: {
  params: URLSearchParams; set: (key: string, value: string) => void; clear: () => void; statusOptions?: SortOptions; risk?: boolean; sentiment?: boolean;
  topics?: { id: string; name: string }[]; sortOptions?: SortOptions; search?: boolean; dates?: boolean; labels?: boolean; activity?: boolean; domain?: boolean;
}) {
  // A new search box per clearing also drops text that was typed but not searched yet.
  const t = useT(), [cleared, setCleared] = useState(0);
  return <div className="filters">
    {search && <label className="search-field"><Search size={16}/><SearchInput key={cleared} aria-label={t('Search')} placeholder={t('Search…')} value={params.get('q') || ''} onCommit={text => set('q', text)}/></label>}
    <Field label="Source"><select value={params.get('source') || ''} onChange={event => set('source', event.target.value)}><option value="">{t('All sources')}</option>{sources.map(source => <option value={source} key={source}>{sourceNames[source]}</option>)}</select></Field>
    {activity && <Field label="Activity"><select value={params.get('activity') || 'ACTIVE'} onChange={event => set('activity', event.target.value === 'ACTIVE' ? '' : event.target.value)}><option value="ACTIVE">{t('Active')}</option><option value="DORMANT">{t('Dormant')}</option><option value="ARCHIVED">{t('Archived')}</option><option value="ALL">{t('All topics')}</option></select></Field>}
    {domain && <Field label="Domain"><select value={params.get('domain') || ''} onChange={event => set('domain', event.target.value)}><option value="">{t('All domains')}</option>{topicDomains.map(entry => <option key={entry.value} value={entry.value}>{t(entry.label)}</option>)}<option value={UNCLASSIFIED_DOMAIN}>{t('Unclassified')}</option></select></Field>}
    {statusOptions && <Field label="Status"><select value={params.get('status') || ''} onChange={event => set('status', event.target.value)}>{statusOptions.map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}</select></Field>}
    {risk && <Field label="Media risk"><select value={params.get('risk') || ''} onChange={event => set('risk', event.target.value)}><option value="">{t('All levels')}</option>{['LOW', 'MEDIUM', 'HIGH'].map(value => <option key={value} value={value}>{t(statusNames[value])}</option>)}<option value="NONE">{t('Not analyzed')}</option></select></Field>}
    {sentiment && <Field label="Sentiment"><select value={params.get('sentiment') || ''} onChange={event => set('sentiment', event.target.value)}><option value="">{t('All sentiments')}</option>{sentimentOptions.map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}</select></Field>}
    {labels && <Field label="Label"><select value={params.get('label') || ''} onChange={event => set('label', event.target.value)}><option value="">{t('All labels')}</option><option value="CONFIRMED">{t('Confirmed')}</option><option value="FALSE_ALARM">{t('False alarm')}</option><option value="NONE">{t('Not labelled')}</option></select></Field>}
    {topics && <Field label="Topic"><select value={params.get('topic') || ''} onChange={event => set('topic', event.target.value)}><option value="">{t('All topics')}</option><option value="unassigned">{t('Unassigned')}</option>{topics.map(topic => <option key={topic.id} value={topic.id}>{topic.name}</option>)}</select></Field>}
    {dates && <Field label="From date"><input type="date" aria-label={t('From date')} value={params.get('from') || ''} onChange={event => set('from', event.target.value)}/></Field>}
    {dates && <Field label="To date"><input type="date" aria-label={t('To date')} value={params.get('to') || ''} min={params.get('from') || undefined} onChange={event => set('to', event.target.value)}/></Field>}
    {sortOptions && <Field label="Sort by"><select value={params.get('sort') || sortOptions[0][0]} onChange={event => set('sort', event.target.value)}>{sortOptions.map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}</select></Field>}
    {params.size > 0 && <Button variant="ghost" onClick={() => { setCleared(count => count + 1); clear(); }}><SlidersHorizontal size={15}/> {t('Clear filters')}</Button>}
  </div>;
}
