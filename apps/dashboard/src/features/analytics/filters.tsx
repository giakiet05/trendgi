import { Search, SlidersHorizontal } from 'lucide-react';
import { sources, sourceNames } from '../../data/contracts';
import { Button, Field, statusNames } from '../../components/ui';

/** Bind analytical list controls to URL state, retaining shareable navigation. */
export function AnalyticsFilters({ params, set, clear, statuses, risk = false, topics, sort = true, search = true }: {
  params: URLSearchParams; set: (key: string, value: string) => void; clear: () => void; statuses?: string[]; risk?: boolean; topics?: { id: string; name: string }[]; sort?: boolean; search?: boolean;
}) {
  return <div className="filters">{search && <label className="search-field"><Search size={17}/><input aria-label="Search" placeholder="Search demo data…" value={params.get('q') || ''} onChange={event => set('q', event.target.value)}/></label>}
    <Field label="Source"><select value={params.get('source') || ''} onChange={event => set('source', event.target.value)}><option value="">All sources</option>{sources.map(source => <option value={source} key={source}>{sourceNames[source]}</option>)}</select></Field>
    {statuses && <Field label="Status"><select value={params.get('status') || ''} onChange={event => set('status', event.target.value)}><option value="">All statuses</option>{statuses.map(status => <option key={status} value={status}>{statusNames[status]}</option>)}</select></Field>}
    {risk && <Field label="Risk"><select value={params.get('risk') || ''} onChange={event => set('risk', event.target.value)}><option value="">All levels</option>{['LOW','MEDIUM','HIGH'].map(value => <option key={value} value={value}>{statusNames[value]}</option>)}<option value="NONE">Not analyzed</option></select></Field>}
    {topics && <Field label="Topic"><select value={params.get('topic') || ''} onChange={event => set('topic', event.target.value)}><option value="">All topics</option><option value="unassigned">Unassigned</option>{topics.map(topic => <option key={topic.id} value={topic.id}>{topic.name}</option>)}</select></Field>}
    <Field label="From date"><input type="date" aria-label="From date" value={params.get('from') || ''} onChange={event => set('from', event.target.value)}/></Field>
    <Field label="To date"><input type="date" aria-label="To date" value={params.get('to') || ''} min={params.get('from') || undefined} onChange={event => set('to', event.target.value)}/></Field>
    {sort && <Field label="Sort by"><select value={params.get('sort') || 'updated'} onChange={event => set('sort', event.target.value)}><option value="updated">Recently updated</option><option value="score">Highest score</option><option value="name">Name A–Z</option></select></Field>}
    {params.size > 0 && <Button variant="ghost" onClick={clear}><SlidersHorizontal size={15}/> Clear filters</Button>}
  </div>;
}
