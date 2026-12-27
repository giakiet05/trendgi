import type { ReactNode } from 'react';
import { Link } from 'react-router';
import { RecordCard, RecordRow } from '../../components/records';
import { Badge, Facts, SourceBadge, Time, toneOf, type Tone } from '../../components/ui';
import { isActiveRun, sourceNames, type ScraperRun, type ScraperSummary } from '../../data/contracts';
import { elapsed, number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { queueLabel, queueTones } from './queue-card';

/** One-line verdict of a source: the most important problem wins, otherwise it is ready. */
export interface SourceHealth { tone: Tone; label: string }

/**
 * Summarize readiness, configuration and the latest run into a single state.
 * Order matters: a missing or unreachable service hides everything else, then an active run, then the latest outcome.
 */
export function sourceHealth(item: ScraperSummary): SourceHealth {
  const run = item.last_run;
  if (!item.is_configured) return { tone: 'amber', label: 'Not configured' };
  if (item.service_status === 'UNREACHABLE') return { tone: 'red', label: 'Service unreachable' };
  if (run && isActiveRun(run.status)) return { tone: 'blue', label: 'Collecting now' };
  if (item.queue?.state === 'STOPPED') return { tone: 'red', label: 'Crawling stopped' };
  if (item.is_enabled === false) return { tone: 'neutral', label: 'Disabled' };
  if (item.service_status === 'NOT_READY') return { tone: 'amber', label: 'Service not ready' };
  if (run?.status === 'FAILED') return { tone: 'red', label: 'Last run failed' };
  if (run?.health_status === 'DOWN') return { tone: 'red', label: 'Last run collected nothing' };
  if (run?.status === 'UNKNOWN') return { tone: 'amber', label: 'Last run outcome unknown' };
  if (run?.health_status === 'DEGRADED') return { tone: 'amber', label: 'Last run degraded' };
  return { tone: 'green', label: run ? 'Ready' : 'Ready: no runs yet' };
}

/** Readable service readiness of a source. */
const serviceLabels: Record<ScraperSummary['service_status'], string> = { READY: 'Online', NOT_READY: 'Not ready', UNREACHABLE: 'Unreachable' };

/** Readable configuration state of a source: not configured, enabled or disabled. */
function configLabel(item: ScraperSummary): string { return !item.is_configured ? 'Not configured' : item.is_enabled ? 'Enabled' : 'Disabled'; }

/** Failed targets, plus the ones a stopped run never reached when there are any. */
function failedLabel(t: ReturnType<typeof useT>, counts: ScraperRun['counts']): ReactNode {
  const failed = t('{count} failed', { count: number(counts.targets_failed) });
  return <Facts items={[failed, counts.targets_not_attempted && t('{count} not run', { count: number(counts.targets_not_attempted) })]}/>;
}

/** Targets of the latest run: succeeded ones, or only the total while the outcome is not known. */
function targetsLabel(t: ReturnType<typeof useT>, run: ScraperRun): string {
  const { targets_requested: requested, targets_failed: failed, targets_not_attempted: skipped = 0 } = run.counts;
  return isActiveRun(run.status) || run.status === 'UNKNOWN' ? t('{count} in total', { count: number(requested) }) : `${number(requested - failed - skipped)} ok`;
}

/** What the source does next: the queue state of a queued source, otherwise its next slot and interval. */
function NextRun({ item }: { item: ScraperSummary }) {
  const t = useT();
  if (item.queue) return <>{item.queue.state === 'IDLE' && item.next_run_at ? <Time value={item.next_run_at}/> : queueLabel(t, item.queue)}
    <small className="block muted">{t('{count} due now', { count: number(item.queue.seeds.due + item.queue.keywords.due) })}</small></>;
  return <>{item.next_run_at ? <Time value={item.next_run_at}/> : '—'}
    <small className="block muted">{item.next_run_at && item.schedule ? t('every {interval}', { interval: intervalText(item.schedule.interval_minutes) }) : t('schedule off')}</small></>;
}

/** Short interval text, e.g. "6 h" or "90 min". */
function intervalText(minutes: number): string { return minutes % 60 === 0 ? `${minutes / 60} h` : `${minutes} min`; }

/**
 * Sources as one row each (plan v0.9 section 3.8): verdict, service, configuration, last run, posts of the
 * last run, targets and next run. A row opens the source like a tile does; narrow screens scroll the table.
 *
 * @param items Summaries of every source.
 */
export function ScraperTable({ items }: { items: ScraperSummary[] }) {
  const t = useT();
  return <div className="table-wrap"><table className="scraper-table">
    <thead><tr><th>{t('Source')}</th><th>{t('Service')}</th><th>{t('Configuration')}</th><th>{t('Last run')}</th><th className="numeric">{t('Posts')}</th><th>{t('Targets')}</th><th>{t('Next run')}</th></tr></thead>
    <tbody>{items.map(item => {
      const health = sourceHealth(item), run = item.last_run, active = run ? isActiveRun(run.status) : false;
      return <RecordRow key={item.source} to={`/admin/scrapers/${item.source}`}>
        <td><Link className="record-title" to={`/admin/scrapers/${item.source}`} aria-label={sourceNames[item.source]}><SourceBadge source={item.source}/></Link>
          <small className={`tile-verdict ${health.tone}`}><span className={`health-dot ${health.tone}`}/>{t(health.label)}</small></td>
        <td className="nowrap"><span className={`health-dot ${toneOf(item.service_status)}`} aria-hidden="true"/>{t(serviceLabels[item.service_status])}</td>
        <td className="nowrap"><span className={`health-dot ${!item.is_configured ? 'amber' : item.is_enabled ? 'green' : 'neutral'}`} aria-hidden="true"/>{t(configLabel(item))}
          {item.revision != null && <small className="block muted">rev {item.revision}</small>}</td>
        <td className="nowrap">{run ? <>
          <span className={`health-dot ${active ? 'blue' : run.health_status ? toneOf(run.health_status) : toneOf(run.status)}`} aria-hidden="true"/>
          <Link className="inline-link" to={`/admin/scrapers/runs/${run.id}`}>{t(active ? 'Running' : (run.health_status ?? run.status).replace('_', ' ').toLowerCase())}</Link>
          <small className="block muted"><Facts items={[<Time value={run.started_at ?? run.requested_at}/>, run.started_at && elapsed(run.started_at, run.finished_at)]}/></small>
        </> : <span className="muted">{t('No run yet')}</span>}</td>
        <td className="numeric">{run ? <><strong>{number(run.counts.items_published)}</strong>{active && <small className="block muted">{t('so far')}</small>}</> : '—'}</td>
        <td className="nowrap">{run ? <>{targetsLabel(t, run)}<small className="block muted">{failedLabel(t, run.counts)}</small></> : '—'}</td>
        <td className="nowrap"><NextRun item={item}/></td>
      </RecordRow>;
    })}</tbody>
  </table></div>;
}

/** One labelled line of a source tile: a coloured dot, the value and a muted detail. */
function TileRow({ label, tone, value, detail }: { label: string; tone?: Tone; value: ReactNode; detail?: ReactNode }) {
  const t = useT();
  return <><dt>{t(label)}</dt><dd>{tone && <span className={`health-dot ${tone}`} aria-hidden="true"/>}<Facts items={[typeof value === 'string' ? t(value) : value, detail && <small>{typeof detail === 'string' ? t(detail) : detail}</small>]}/></dd></>;
}

/**
 * Source tiles (plan v0.6, U3): logo, one verdict, posts of the latest run, then every signal written out
 * (service, configuration, last run, targets, next run) instead of icons that need a tooltip.
 */
export function ScraperCards({ items }: { items: ScraperSummary[] }) {
  const t = useT();
  return <div className="scraper-cards">{items.map(item => {
    const health = sourceHealth(item), run = item.last_run, active = run ? isActiveRun(run.status) : false;
    const service = serviceLabels[item.service_status], config = configLabel(item);
    return <RecordCard className={`scraper-card tone-${health.tone}`} key={item.source} to={`/admin/scrapers/${item.source}`}>
      <div className="scraper-card-head">
        <Link className="record-title" to={`/admin/scrapers/${item.source}`}><SourceBadge source={item.source}/></Link>
        <span className={`tile-verdict ${health.tone}`}><span className={`health-dot ${health.tone}`}/>{t(health.label)}</span>
      </div>
      {run ? <div className="tile-figure"><strong>{number(run.counts.items_published)}</strong><span>{t(active ? 'posts so far' : 'posts in the latest run')}</span></div>
        : <div className="tile-figure tile-empty"><span>{t('No collection run yet')}</span></div>}
      <dl className="tile-rows">
        <TileRow label="Service" tone={toneOf(item.service_status)} value={service}/>
        <TileRow label="Configuration" tone={!item.is_configured ? 'amber' : item.is_enabled ? 'green' : 'neutral'} value={config} detail={item.revision != null ? `rev ${item.revision}` : undefined}/>
        {run && <TileRow label={active ? 'Current run' : 'Last run'} tone={active ? 'blue' : run.health_status ? toneOf(run.health_status) : toneOf(run.status)}
          value={<Link to={`/admin/scrapers/runs/${run.id}`}>{t(active ? 'Running' : (run.health_status ?? run.status).replace('_', ' ').toLowerCase())}</Link>}
          detail={<Facts items={[<Time value={run.started_at ?? run.requested_at}/>, run.started_at && elapsed(run.started_at, run.finished_at)]}/>}/>}
        {run && <TileRow label="Targets" value={targetsLabel(t, run)} detail={failedLabel(t, run.counts)}/>}
        {item.queue ? <TileRow label="Next run" tone={queueTones[item.queue.state]} value={item.queue.state === 'IDLE' && item.next_run_at ? <Time value={item.next_run_at}/> : queueLabel(t, item.queue)}
          detail={t('{count} due now', { count: number(item.queue.seeds.due + item.queue.keywords.due) })}/>
          : <TileRow label="Next run" value={item.next_run_at ? <Time value={item.next_run_at}/> : '—'} detail={item.next_run_at && item.schedule ? t('every {interval}', { interval: intervalText(item.schedule.interval_minutes) }) : 'schedule off'}/>}
      </dl>
    </RecordCard>;
  })}</div>;
}

/** Recent runs as one line each: source, status, posts, duration and when. */
export function RunFeed({ runs }: { runs: ScraperRun[] }) {
  const t = useT();
  if (!runs.length) return <p className="muted">{t('No scraper run yet.')}</p>;
  return <ul className="run-feed">{runs.map(run => <li key={run.id}>
    <Link to={`/admin/scrapers/runs/${run.id}`} aria-label={`${sourceNames[run.source]} run ${run.id.slice(-8)}`}>
      <span className="run-feed-main"><SourceBadge source={run.source}/><Badge value={run.status}/></span>
      <span className="run-feed-meta"><Facts items={[<><strong>{number(run.counts.items_published)}</strong> {t('posts')}</>, run.started_at ? elapsed(run.started_at, run.finished_at) : t('not started'), <Time value={run.requested_at}/>]}/></span>
    </Link>
  </li>)}</ul>;
}
