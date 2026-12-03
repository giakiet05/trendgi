import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router';
import { X } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { RecordRow } from '../../components/records';
import { Badge, BackLink, Button, Empty, Field, PageHeading, Pagination, Panel, QueryState, SourceBadge, Stat } from '../../components/ui';
import { currentVersion, pipelineApi } from '../../data/pipeline-api';
import { sourceNames, sources, type DocumentDetail, type DocumentParts, type ItemDocument, type RawObservation } from '../../data/contracts';
import { date, number, pageNumber, safeLink } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { useFilters } from '../../lib/hooks';

const partNames: Record<string, string> = { title: 'Title', text: 'Text', transcript: 'Transcript', ocr: 'Text in images (OCR)', tags: 'Tags' };
const DOCUMENT_PAGE_SIZE = 20;

/** Filterable list of analysis documents. */
export function DocumentsPage() {
  const t = useT(), { mode } = usePreferences(), filters = useFilters(), api = pipelineApi(mode);
  const runId = filters.params.get('run_id') || undefined;
  const summary = useQuery({ queryKey: ['pipeline', mode, 'summary'], queryFn: ({ signal }) => api.summary(signal) });
  // Default to the current version so superseded documents are not listed twice; a run filter shows that run's own version.
  const versionParam = filters.params.get('version') || (runId ? 'all' : currentVersion(summary.data) || 'all');
  const options = { 'filter[q]': filters.params.get('q') || undefined, 'filter[source]': filters.params.get('source') || undefined, 'filter[flag]': filters.params.get('flag') || undefined,
    'filter[version]': versionParam === 'all' ? undefined : versionParam, 'filter[run_id]': runId, 'page[number]': pageNumber(filters.params.get('page')), 'page[size]': DOCUMENT_PAGE_SIZE };
  const documents = useQuery({ queryKey: ['pipeline', mode, 'documents', options], queryFn: ({ signal }) => api.documents(options, signal) });
  return <>
    <BackLink to="/admin/processing">Processing runs</BackLink>
    <PageHeading title="Analysis documents" description="Cleaned and composed text sent to embedding and clustering. Raw observations stay unchanged."/>
    <Panel>
      <div className="filters">
        <Field label="Search text"><input className="search-field" placeholder={t('Words in the analysis text…')} maxLength={100} value={filters.params.get('q') || ''} onChange={e => filters.set('q', e.target.value)}/></Field>
        <Field label="Source"><select value={filters.params.get('source') || ''} onChange={e => filters.set('source', e.target.value)}><option value="">{t('All sources')}</option>{sources.map(s => <option key={s} value={s}>{sourceNames[s]}</option>)}</select></Field>
        <Field label="Flag"><select value={filters.params.get('flag') || ''} onChange={e => filters.set('flag', e.target.value)}><option value="">{t('Any')}</option><option value="empty_text">{t('Empty text')}</option><option value="short_text">{t('Short text')}</option></select></Field>
        <Field label="Version"><select value={versionParam} onChange={e => filters.set('version', e.target.value)}><option value="all">{t('All versions')}</option>{summary.data?.documents.map(v => <option key={v.version} value={v.version}>{v.version}</option>)}</select></Field>
      </div>
      {runId && <div className="row-actions"><span className="muted">{t('Built by run')} <code>{runId.slice(-8)}</code></span><Button variant="secondary" onClick={() => filters.set('run_id', '')}><X size={14}/>{t('Clear run filter')}</Button></div>}
      <QueryState query={documents}>{documents.data && (documents.data.items.length ? <>
        <div className="table-wrap"><table><thead><tr><th>{t('Analysis text')}</th><th>{t('Source')}</th><th>{t('Characters')}</th><th>{t('Flags')}</th><th>{t('Collected')}</th></tr></thead><tbody>
          {documents.data.items.map(doc => <RecordRow key={doc.id} to={`/admin/processing/documents/${doc.id}`}>
            <td><Link className="record-title clamp-3" to={`/admin/processing/documents/${doc.id}`}>{doc.analysis_text || t('(empty text)')}</Link><small>{doc.text_parts.map(p => t(partNames[p.part])).join(' + ') || t('No usable parts')} · {doc.preprocessing_version}</small></td>
            <td><SourceBadge source={doc.source}/></td>
            <td>{number(doc.char_length)}</td>
            <td><Flags document={doc}/></td>
            <td className="nowrap">{date(doc.collected_at)}</td>
          </RecordRow>)}
        </tbody></table></div>
        <Pagination page={documents.data.page} onPage={value => filters.set('page', String(value))}/>
      </> : <Empty title="No matching documents"/>)}</QueryState>
    </Panel>
  </>;
}

/** Flag badges, or a neutral marker when nothing needs attention. */
function Flags({ document }: { document: ItemDocument }) {
  const t = useT();
  if (!document.flags.empty_text && !document.flags.short_text) return <span className="muted">{t('None')}</span>;
  return <>{document.flags.empty_text && <Badge value="EMPTY_TEXT">{t('Empty text')}</Badge>}{document.flags.short_text && <Badge value="SHORT_TEXT">{t('Short text')}</Badge>}</>;
}

/** One document with full provenance back to the raw observations. */
export function DocumentPage() {
  const { id = '' } = useParams(), { mode } = usePreferences();
  const query = useQuery({ queryKey: ['pipeline', mode, 'document', id], queryFn: ({ signal }) => pipelineApi(mode).document(id, signal) });
  return <>
    <BackLink to="/admin/processing/documents">Analysis documents</BackLink>
    <PageHeading title="Analysis document" description="Exactly the text used for embedding, with the raw observation behind each part."/>
    <QueryState query={query}>{query.data && <DocumentDetailView detail={query.data}/>}</QueryState>
  </>;
}

/**
 * List the non-empty cleaned parts of a document in compose order.
 *
 * @param parts Stored parts.
 * @returns One row per part with its text; hashtags are joined by spaces.
 */
export function documentPartRows(parts: DocumentParts): { part: 'title' | 'text' | 'transcript' | 'ocr' | 'tags'; text: string }[] {
  const rows = (['title', 'text', 'transcript', 'ocr'] as const).flatMap(part => parts[part] ? [{ part, text: parts[part]! }] : []);
  return parts.hashtags.length ? [...rows, { part: 'tags' as const, text: parts.hashtags.join(' ') }] : rows;
}

/** Raw value of one part as stored in its observation. */
function rawPart(part: string, observation: RawObservation | undefined): string | null {
  if (!observation) return null;
  if (part === 'title') return observation.title;
  if (part === 'text') return observation.text;
  if (part === 'transcript') return observation.transcript?.text ?? null;
  return observation.tags?.join(' ') ?? null;
}

/** Render the loaded document detail. */
function DocumentDetailView({ detail }: { detail: DocumentDetail }) {
  const t = useT(), { document: doc, item, observations } = detail;
  const byId = new Map(observations.map(o => [o.id, o]));
  const url = item ? safeLink(item.canonical_url) : undefined;
  return <>
    <div className="stats-grid">
      <Stat label="Source" value={<SourceBadge source={doc.source}/>} detail={item ? item.content_type : 'Item not found'}/>
      <Stat label="Characters" value={number(doc.char_length)} note={`${t('Version')} ${doc.preprocessing_version}`}/>
      <Stat label="Flags" value={<Flags document={doc}/>} detail="Flags never remove a document"/>
      <Stat label="Observations" value={number(item?.observation_count ?? observations.length)} detail="Times this item was collected"/>
    </div>
    <div className="two-col wide-left">
      <Panel title="Analysis text" description="Text of the default compose recipe (v3): normalized and composed in the order title, text, transcript, image text, tags. Other recipes compose from the parts below.">
        {doc.analysis_text ? <p className="original-text">{doc.analysis_text}</p> : <Empty title="No usable text" description="The item is stored and flagged; it is not sent to embedding."/>}
      </Panel>
      <Panel title="Build">
        <dl className="definition-list">
          <dt>{t('Document ID')}</dt><dd><code>{doc.id}</code></dd>
          <dt>{t('Built by run')}</dt><dd>{doc.built_by_run_id ? <Link className="text-link" to={`/admin/processing/runs/${doc.built_by_run_id}`}>{doc.built_by_run_id.slice(-8)}</Link> : t('Unknown')}</dd>
          <dt>{t('Built at')}</dt><dd>{date(doc.built_at)}</dd>
          <dt>{t('Main observation')}</dt><dd><code>{doc.observation_id}</code></dd>
          <dt>{t('Published')}</dt><dd>{date(doc.published_at)}</dd>
          <dt>{t('Collected')}</dt><dd>{date(doc.collected_at)}</dd>
        </dl>
      </Panel>
    </div>
    {doc.parts && <Panel title="Content parts" description="Cleaned but uncut parts. A compose recipe chooses which of them a run embeds and how long each may be (ADR-0035).">
      <div className="table-wrap"><table><thead><tr><th>{t('Part')}</th><th>{t('Characters')}</th><th>{t('Cleaned text')}</th></tr></thead><tbody>
        {documentPartRows(doc.parts).map(row => <tr key={row.part}>
          <td>{t(partNames[row.part] ?? row.part)}</td><td className="muted">{number(row.text.length)}</td><td><span className="clamp-3">{row.text}</span></td>
        </tr>)}
      </tbody></table></div>
    </Panel>}
    <Panel title="Text provenance" description="Each part of the analysis text and the raw value it came from. A transcript may come from an older observation when the latest attempt failed.">
      {doc.text_parts.length ? <div className="table-wrap"><table><thead><tr><th>{t('Part')}</th><th>{t('Observation')}</th><th>{t('Raw value')}</th></tr></thead><tbody>
        {doc.text_parts.map(part => { const raw = rawPart(part.part, byId.get(part.observation_id)); return <tr key={part.part}>
          <td>{t(partNames[part.part] ?? part.part)}{part.observation_id !== doc.observation_id && <small>{t('From an older observation')}</small>}{part.truncated && <small>{t('Cut to fit the length budget')}{part.chars ? ` (${t('{count} characters kept', { count: part.chars })})` : ''}</small>}</td>
          <td><code>{part.observation_id.slice(-12)}</code></td>
          <td><span className="clamp-3">{raw ?? t('Observation not in the latest 50')}</span></td>
        </tr>; })}
      </tbody></table></div> : <Empty title="No contributing parts"/>}
    </Panel>
    {item && <Panel title="Content item" description="Stable identity across repeated collections.">
      <dl className="definition-list">
        <dt>{t('External ID')}</dt><dd><code>{item.external_id}</code></dd>
        <dt>{t('Canonical URL')}</dt><dd>{url ? <a className="text-link" href={url} target="_blank" rel="noreferrer">{item.canonical_url}</a> : item.canonical_url}</dd>
        <dt>{t('Author ID')}</dt><dd>{item.author_external_id ?? t('Not observed')}</dd>
        <dt>{t('Published')}</dt><dd>{date(item.published_at)}</dd>
        <dt>{t('First / last seen')}</dt><dd>{date(item.first_seen_at)} · {date(item.last_seen_at)}</dd>
      </dl>
    </Panel>}
    <Panel title="Observation history" description="Raw observations of this item, newest first (up to 50). Metrics stay here; they are not copied into the document.">
      {observations.length ? <div className="table-wrap"><table><thead><tr><th>{t('Collected')}</th><th>{t('Views')}</th><th>{t('Likes')}</th><th>{t('Comments')}</th><th>{t('Shares')}</th><th>{t('Transcript')}</th><th>{t('Discovery')}</th><th>Kafka</th></tr></thead><tbody>
        {observations.map(o => <tr key={o.id}>
          <td className="nowrap">{date(o.collected_at)}{o.id === doc.observation_id && <small>{t('Used for title and text')}</small>}</td>
          <td>{number(o.metrics?.views)}</td><td>{number(o.metrics?.likes)}</td><td>{number(o.metrics?.comments)}</td><td>{number(o.metrics?.shares)}</td>
          <td>{o.transcript ? <Badge value={o.transcript.status === 'SUCCESS' ? 'COMPLETED' : o.transcript.status === 'FAILED' ? 'FAILED' : 'UNKNOWN'}>{o.transcript.status}</Badge> : <span className="muted">{t('Not collected')}</span>}</td>
          <td>{o.discovery.method}<small>{o.discovery.query ?? o.discovery.target ?? o.discovery.scope}</small></td>
          <td><code>{o.kafka.topic}:{o.kafka.partition}:{o.kafka.offset}</code></td>
        </tr>)}
      </tbody></table></div> : <Empty title="No observations found"/>}
    </Panel>
  </>;
}
