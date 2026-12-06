import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { ArrowRight, Boxes, Database, FileText } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { Badge, Empty, Notice, PageHeading, Panel, QueryState, SourceBadge } from '../../components/ui';
import { palette } from '../../components/charts';
import { OffsetResetPanel } from './offset-reset';
import { pipelineApi } from '../../data/pipeline-api';
import { sources, type KafkaBacklog, type PipelineSummary } from '../../data/contracts';
import { number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/**
 * Kafka input of the pipeline (plan v0.7 section 3.5, P1): stored data counts, the backlog waiting for the
 * next ingest run and the read point. Moved off the Runs page so the run list shows without scrolling.
 */
export function KafkaInputPage() {
  const t = useT(), { mode } = usePreferences();
  const summary = useQuery({ queryKey: ['pipeline', mode, 'summary'], queryFn: ({ signal }) => pipelineApi(mode).summary(signal) });
  const active = summary.data?.active_run;
  return <>
    <PageHeading title="Kafka input" description="Raw events waiting in Kafka, where the next ingest run starts reading, and what is already stored."/>
    <QueryState query={summary}>{summary.data && <>
      {active?.kind === 'INGEST' && <Notice>{t('Ingest run')} <Link className="text-link" to={`/admin/processing/runs/${active.id}`}>{active.id.slice(-8)}</Link> {t('is reading Kafka; the read point cannot be reset until it ends.')}</Notice>}
      <DataFlow data={summary.data}/>
      <BacklogPanel backlog={summary.data.backlog}/>
      <OffsetResetPanel disabled={active?.kind === 'INGEST'}/>
    </>}</QueryState>
  </>;
}

/** Stored data from raw observations to analysis documents of the latest preprocessing version. */
function DataFlow({ data }: { data: PipelineSummary }) {
  const t = useT(), latest = data.documents.at(-1);
  return <ol className="data-flow" aria-label={t('Stored data, from raw events to analysis documents')}>
    <li><Database size={18}/><strong>{number(data.observations)}</strong><span>{t('raw observations')}</span><small>{t('one per accepted Kafka event')}</small></li>
    <li aria-hidden="true" className="flow-arrow"><ArrowRight size={18}/></li>
    <li><Boxes size={18}/><strong>{number(data.items)}</strong><span>{t('content items')}</span><small>{t('unique source + external ID')}</small></li>
    <li aria-hidden="true" className="flow-arrow"><ArrowRight size={18}/></li>
    <li><FileText size={18}/><strong>{latest ? number(latest.documents) : '0'}</strong><span>{t('analysis documents')}{latest ? ` (${latest.version})` : ''}</span><small>{latest ? t('{empty} empty · {short} short, kept and flagged', { empty: number(latest.empty_text), short: number(latest.short_text) }) : t('no documents built yet')}</small></li>
  </ol>;
}

/** Kafka events waiting for the next ingest run; replaces consumer-group lag, which this pipeline does not use. */
function BacklogPanel({ backlog }: { backlog: KafkaBacklog }) {
  const t = useT(), max = Math.max(1, ...backlog.partitions.map(p => p.pending));
  return <Panel title="Kafka backlog" description="Events waiting for the next ingest run, per source.">
    {!backlog.available ? <Notice>{t('Backlog unavailable: the Processor worker could not read Kafka watermarks.')}</Notice> : <>
      {backlog.expired > 0 && <Notice>{t('{count} events left Kafka retention before any run ingested them. They cannot be recovered; run ingest more often than the topic retention.', { count: number(backlog.expired) })}</Notice>}
      <div className="detail-pair"><span>{t('Pending events')}</span><strong>{number(backlog.pending)}</strong></div>
      {backlog.partitions.length > 0 && <ul className="backlog-bars">{backlog.partitions.map(p => { const source = sources.find(s => p.topic === `raw-${s}`); return <li key={`${p.topic}-${p.partition}`}>
        {source ? <SourceBadge source={source}/> : <code>{p.topic}</code>}
        <div className="bar-track"><span style={{ width: `${(p.pending / max) * 100}%`, background: source ? palette[source] : 'var(--primary)' }}/></div>
        <strong className="numeric">{number(p.pending)}</strong>
        {p.expired > 0 && <Badge value="FAILED">{t('{count} expired', { count: number(p.expired) })}</Badge>}
      </li>; })}</ul>}
      {backlog.partitions.length ? <details className="tech-details"><summary>{t('Kafka offsets')}</summary><p className="muted text-sm">{t('Kafka watermarks compared with the end offsets of the last completed ingest run; the pipeline stores offsets per run instead of using a consumer group.')}</p><div className="table-wrap"><table><thead><tr><th>{t('Topic')}</th><th>{t('Partition')}</th><th>{t('Next offset')}</th><th>{t('Latest offset')}</th><th>{t('Pending')}</th><th>{t('Expired')}</th></tr></thead><tbody>
        {backlog.partitions.map(p => <tr key={`${p.topic}-${p.partition}`}><td><code>{p.topic}</code></td><td>{p.partition}</td><td>{number(p.next)}</td><td>{number(p.high)}</td><td>{number(p.pending)}</td><td>{p.expired ? <Badge value="FAILED">{number(p.expired)}</Badge> : '0'}</td></tr>)}
      </tbody></table></div></details> : <Empty title="No raw topics found" description="Kafka reported no partitions for the raw topics."/>}
    </>}
  </Panel>;
}

/**
 * One-line backlog summary for the Runs page, since starting an ingest run still needs the backlog size.
 * @param backlog Backlog from the pipeline summary.
 * @returns Text for the line, e.g. "120 events waiting in Kafka".
 */
export function backlogSummary(backlog: KafkaBacklog): string {
  if (!backlog.available) return 'Kafka backlog unavailable';
  const waiting = `${number(backlog.pending)} event${backlog.pending === 1 ? '' : 's'} waiting in Kafka`;
  return backlog.expired > 0 ? `${waiting} · ${number(backlog.expired)} expired before ingest` : waiting;
}
