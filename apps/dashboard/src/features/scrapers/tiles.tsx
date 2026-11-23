import type { ReactNode } from 'react';
import { Link } from 'react-router';
import { HeartPulse, Server, Settings2 } from 'lucide-react';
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

/** Small icon whose color carries one signal; the label is the tooltip and the accessible name. */
function Signal({ icon, tone, label }: { icon: ReactNode; tone: Tone; label: string }) {
  return <span className={`signal ${tone}`} title={label} aria-label={label} role="img">{icon}</span>;
}

/** Source tiles: logo, one verdict, posts of the latest run and three signal icons (service, configuration, collection). */
export function ScraperCards({ items }: { items: ScraperSummary[] }) {
  return <div className="scraper-cards">{items.map(item => {
    const health = sourceHealth(item), run = item.last_run;
    const config = !item.is_configured ? 'Not configured' : item.is_enabled ? 'Enabled' : 'Disabled';
    return <RecordCard className={`scraper-card tone-${health.tone}`} key={item.source} to={`/admin/scrapers/${item.source}`}>
      <div className="scraper-card-head">
        <Link className="record-title" to={`/admin/scrapers/${item.source}`}><SourceBadge source={item.source}/></Link>
        <span className="tile-signals">
          <Signal icon={<Server size={14}/>} tone={toneOf(item.service_status)} label={`Service: ${item.service_status.replace('_', ' ').toLowerCase()}`}/>
          <Signal icon={<Settings2 size={14}/>} tone={!item.is_configured ? 'amber' : item.is_enabled ? 'green' : 'neutral'} label={`Configuration: ${config.toLowerCase()}`}/>
          <Signal icon={<HeartPulse size={14}/>} tone={run?.health_status ? toneOf(run.health_status) : 'neutral'} label={`Collection health: ${run?.health_status?.toLowerCase() ?? 'no run yet'}`}/>
        </span>
      </div>
      <div className="scraper-service">
        {run ? <div className="tile-figure"><strong>{number(run.counts.items_published)}</strong><span>posts in the latest run</span></div> : <div className="tile-figure tile-empty"><span>No collection run yet</span></div>}
        <div className={`tile-verdict ${health.tone}`}><span className={`health-dot ${health.tone}`}/>{health.label}</div>
      </div>
      {run && <div className="scraper-card-footer">
        <Link className="tile-run" to={`/admin/scrapers/runs/${run.id}`}><Badge value={run.status}/><Time value={run.finished_at ?? run.started_at ?? run.requested_at}/></Link>
      </div>}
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
