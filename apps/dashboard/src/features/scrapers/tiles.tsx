import type { ReactNode } from 'react';
import { Link } from 'react-router';
import { RecordCard } from '../../components/records';
import { Badge, SourceBadge, Time, toneOf, type Tone } from '../../components/ui';
import { isActiveRun, sourceNames, type ScraperRun, type ScraperSummary } from '../../data/contracts';
import { elapsed, number } from '../../lib/format';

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
  if (item.is_enabled === false) return { tone: 'neutral', label: 'Disabled' };
  if (item.service_status === 'NOT_READY') return { tone: 'amber', label: 'Service not ready' };
  if (run?.status === 'FAILED') return { tone: 'red', label: 'Last run failed' };
  if (run?.health_status === 'DOWN') return { tone: 'red', label: 'Last run collected nothing' };
  if (run?.status === 'UNKNOWN') return { tone: 'amber', label: 'Last run outcome unknown' };
  if (run?.health_status === 'DEGRADED') return { tone: 'amber', label: 'Last run degraded' };
  return { tone: 'green', label: run ? 'Ready' : 'Ready · no runs yet' };
}

/** One labelled line of a source tile: a coloured dot, the value and a muted detail. */
function TileRow({ label, tone, value, detail }: { label: string; tone?: Tone; value: ReactNode; detail?: ReactNode }) {
  return <><dt>{label}</dt><dd>{tone && <span className={`health-dot ${tone}`} aria-hidden="true"/>}{value}{detail && <small> · {detail}</small>}</dd></>;
}

/**
 * Source tiles (plan v0.6, U3): logo, one verdict, posts of the latest run, then every signal written out
 * (service, configuration, last run, targets, next run) instead of icons that need a tooltip.
 */
export function ScraperCards({ items }: { items: ScraperSummary[] }) {
  return <div className="scraper-cards">{items.map(item => {
    const health = sourceHealth(item), run = item.last_run, active = run ? isActiveRun(run.status) : false;
    const service = { READY: 'Online', NOT_READY: 'Not ready', UNREACHABLE: 'Unreachable' }[item.service_status];
    const config = !item.is_configured ? 'Not configured' : item.is_enabled ? 'Enabled' : 'Disabled';
    const ok = run ? run.counts.targets_requested - run.counts.targets_failed : 0;
    return <RecordCard className={`scraper-card tone-${health.tone}`} key={item.source} to={`/admin/scrapers/${item.source}`}>
      <div className="scraper-card-head">
        <Link className="record-title" to={`/admin/scrapers/${item.source}`}><SourceBadge source={item.source}/></Link>
        <span className={`tile-verdict ${health.tone}`}><span className={`health-dot ${health.tone}`}/>{health.label}</span>
      </div>
      {run ? <div className="tile-figure"><strong>{number(run.counts.items_published)}</strong><span>{active ? 'posts so far' : 'posts in the latest run'}</span></div>
        : <div className="tile-figure tile-empty"><span>No collection run yet</span></div>}
      <dl className="tile-rows">
        <TileRow label="Service" tone={toneOf(item.service_status)} value={service}/>
        <TileRow label="Configuration" tone={!item.is_configured ? 'amber' : item.is_enabled ? 'green' : 'neutral'} value={config} detail={item.revision != null ? `rev ${item.revision}` : undefined}/>
        {run && <TileRow label={active ? 'Current run' : 'Last run'} tone={active ? 'blue' : run.health_status ? toneOf(run.health_status) : toneOf(run.status)}
          value={<Link to={`/admin/scrapers/runs/${run.id}`}>{active ? 'Running' : (run.health_status ?? run.status).replace('_', ' ').toLowerCase()}</Link>}
          detail={<><Time value={run.started_at ?? run.requested_at}/>{run.started_at && <> · {elapsed(run.started_at, run.finished_at)}</>}</>}/>}
        {run && <TileRow label="Targets" value={`${number(ok)} ok`} detail={`${number(run.counts.targets_failed)} failed`}/>}
        <TileRow label="Next run" value={item.next_run_at ? <Time value={item.next_run_at}/> : '—'} detail={item.next_run_at && item.schedule ? `every ${item.schedule.interval_minutes % 60 === 0 ? `${item.schedule.interval_minutes / 60} h` : `${item.schedule.interval_minutes} min`}` : 'schedule off'}/>
      </dl>
    </RecordCard>;
  })}</div>;
}

/** Recent runs as one line each: source, status, posts, duration and when. */
export function RunFeed({ runs }: { runs: ScraperRun[] }) {
  if (!runs.length) return <p className="muted">No scraper run yet.</p>;
  return <ul className="run-feed">{runs.map(run => <li key={run.id}>
    <Link to={`/admin/scrapers/runs/${run.id}`} aria-label={`${sourceNames[run.source]} run ${run.id.slice(-8)}`}>
      <span className="run-feed-main"><SourceBadge source={run.source}/><Badge value={run.status}/></span>
      <span className="run-feed-meta"><strong>{number(run.counts.items_published)}</strong> posts · {run.started_at ? elapsed(run.started_at, run.finished_at) : 'not started'} · <Time value={run.requested_at}/></span>
    </Link>
  </li>)}</ul>;
}
