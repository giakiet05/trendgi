import type { ReactNode } from 'react';
import { Link } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { ArrowRight, CircleAlert, TriangleAlert } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { currentVersion, pipelineApi } from '../../data/pipeline-api';
import { fetchAnalytics } from '../../data/analytics-api';
import { scheduleApi, describeSchedule } from '../../data/schedule-api';
import { fetchOverview, localDay, type DayPosts, type Overview, type OverviewRun } from '../../data/overview-api';
import { useNow } from '../../data/live-events';
import { isActiveRun, pipelineKindNames, sourceNames, sources, type IngestSchedule, type PipelineSummary, type ScraperSummary, type Source, runTriggerNames, type RunTrigger } from '../../data/contracts';
import { Badge, PageHeading, Panel, QueryState, SourceBadge, Time, toneOf, type Tone } from '../../components/ui';
import { palette } from '../../components/charts';
import { ScraperCards, sourceHealth } from '../scrapers/tiles';
import { stepLabel } from '../pipeline/pages';
import { countTopicsByLifecycle, inactiveTopicsLabel } from '../topics/pages';
import { compareTrendsTiered, trendActivity } from '../trends/pages';
import { explainCode } from '../runs/error-codes';
import { useSummaries } from '../scrapers/hooks';
import { date, elapsed, number } from '../../lib/format';
import { useT } from '../../lib/i18n';

const HOUR = 3_600_000;
const OPEN_TRENDS = ['CANDIDATE', 'RISING', 'STABLE', 'FALLING'] as const;

/** One headline figure. */
function Kpi({ label, value, children }: { label: string; value: ReactNode; children?: ReactNode }) {
  const t = useT();
  return <div className="kpi"><span>{t(label)}</span><strong>{value}</strong>{children && <small>{children}</small>}</div>;
}

/** Change of the last 24 hours against the 24 hours before, as a signed percentage. */
function Delta({ now, before }: { now: number; before: number }) {
  const t = useT();
  if (!before) return <>{t(now ? 'no posts the day before' : 'no posts yet')}</>;
  const change = Math.round(((now - before) / before) * 100);
  return <><span className={change >= 0 ? 'up' : 'down'}>{change >= 0 ? '▲' : '▼'} {Math.abs(change)}%</span> {t('vs previous 24 h')}</>;
}

/** Headline numbers: collection, documents, active topics and open trends, and the Kafka backlog. */
function Headline({ overview, pipeline, schedule }: { overview: Overview; pipeline?: PipelineSummary; schedule?: IngestSchedule }) {
  const { mode } = usePreferences(), t = useT();
  const live = useQuery({ queryKey: ['analytics', 'snapshot', null], queryFn: ({ signal }) => fetchAnalytics(signal, null), enabled: mode === 'hybrid' });
  const version = pipeline ? currentVersion(pipeline) : null;
  const documents = pipeline?.documents.find(entry => entry.version === version);
  const trends = live.data?.trends ?? [];
  const topicCounts = live.data ? countTopicsByLifecycle(live.data.topics) : null;
  const open = OPEN_TRENDS.map(status => [status, trends.filter(trend => trend.status === status).length] as const).filter(([, count]) => count > 0);
  const topTrend = trends.filter(trend => (OPEN_TRENDS as readonly string[]).includes(trend.status))
    .sort(compareTrendsTiered)[0];
  return <section className="overview-kpis" aria-label={t('Headline numbers')}>
    <Kpi label="Posts collected · 24 h" value={number(overview.posts.last_24h)}><Delta now={overview.posts.last_24h} before={overview.posts.previous_24h}/></Kpi>
    <Kpi label="Posts collected · 7 days" value={number(overview.posts.last_7d)}>{t('by scraper runs started in the window')}</Kpi>
    <Kpi label={version ? `${t('Documents')} (${version})` : 'Documents'} value={documents ? number(documents.documents) : '—'}>{documents ? t('{short} short · {empty} empty', { short: number(documents.short_text), empty: number(documents.empty_text) }) : t('none built yet')}</Kpi>
    <Kpi label="Active topics" value={topicCounts ? number(topicCounts.ACTIVE) : '—'}>{topicCounts ? t(inactiveTopicsLabel(topicCounts)) : t(mode === 'demo' ? 'live data only' : 'live namespace')}</Kpi>
    <Kpi label="Open trends" value={live.data ? number(open.reduce((sum, [, count]) => sum + count, 0)) : '—'}>
      {open.length ? <span className="kpi-chips">{open.map(([status, count]) => <Badge key={status} value={status}>{`${count} ${t(status.toLowerCase())}`}</Badge>)}</span> : t('none open')}
      {topTrend && <span className="block">{t('Top')}: <Link className="text-link" to={`/admin/trends/${topTrend.id}`}>{topTrend.title}</Link> · {number(trendActivity(topTrend).items)} {t('posts')}</span>}
    </Kpi>
    <Kpi label="Kafka backlog" value={pipeline?.backlog.available ? number(pipeline.backlog.pending) : '—'}>
      {schedule?.enabled && schedule.next_run_at ? <>{t('next ingest')} <Time value={schedule.next_run_at}/></> : t('automatic ingest off')}
      {pipeline && pipeline.backlog.expired > 0 && <> · <span className="down">{t('{count} expired', { count: number(pipeline.backlog.expired) })}</span></>}
    </Kpi>
  </section>;
}

/** One part of the system in the health strip. */
function HealthCell({ tone, title, children, to }: { tone: Tone; title: string; children: ReactNode; to: string }) {
  const t = useT();
  return <Link className="health-cell" to={to}><span className="health-title"><span className={`health-dot ${tone}`}/>{t(title)}</span><span className="health-body">{children}</span></Link>;
}

/** Service, configuration and latest run of every scraper, processing and the ingest schedule, one cell each. */
function HealthStrip({ summaries, pipeline, schedule }: { summaries?: ScraperSummary[]; pipeline?: PipelineSummary; schedule?: IngestSchedule }) {
  const t = useT(), last = pipeline?.active_run ?? pipeline?.latest_run;
  return <Panel title="Health" description="Every part in one line: is it up, what did it do last, when does it run next." action={<Link className="text-link" to="/admin/scrapers">{t('Scrapers')} <ArrowRight size={14}/></Link>}>
    <div className="health-strip">
      {(summaries ?? []).map(item => { const health = sourceHealth(item), run = item.last_run;
        return <HealthCell key={item.source} tone={health.tone} title={sourceNames[item.source]} to={`/admin/scrapers/${item.source}`}>
          <span>{t(health.label)}</span>
          <span>{run ? <>{t('Last')} <Time value={run.started_at ?? run.requested_at}/></> : t('No run yet')}{item.next_run_at && <> · {t('next')} <Time value={item.next_run_at}/></>}</span>
        </HealthCell>; })}
      <HealthCell tone={last ? toneOf(last.status) : 'neutral'} title="Processor" to={last ? `/admin/processing/runs/${last.id}` : '/admin/processing'}>
        <span>{last ? `${t(pipelineKindNames[last.kind])} · ${t(last.status.toLowerCase().replaceAll('_', ' '))}` : t('No run yet')}</span>
        <span>{last ? <><Time value={last.requested_at}/>{last.started_at && <> · {elapsed(last.started_at, last.finished_at)}</>}</> : ''}</span>
      </HealthCell>
      <HealthCell tone={schedule ? (schedule.enabled ? 'green' : 'neutral') : 'neutral'} title="Automatic ingest" to="/admin/processing">
        <span>{schedule ? (schedule.enabled ? `${t('On')} · ${describeSchedule(schedule).toLowerCase()}` : t('Off')) : t('Server only')}</span>
        <span>{schedule?.enabled && schedule.next_run_at ? <>{t('Next')} <Time value={schedule.next_run_at}/></> : ''}</span>
      </HealthCell>
    </div>
  </Panel>;
}

/** One thing that needs a hand, with what it means and where to look. */
interface Issue { key: string; tone: 'red' | 'amber'; title: string; detail: string; to: string; action: string }

/**
 * Problems of the last 24 hours: failed or unconfirmed runs, degraded collection, unreachable services and
 * events that left Kafka before ingest, each with the plain-language meaning of its error code.
 */
export function issuesOf(overview: Overview, summaries: ScraperSummary[] = [], pipeline?: PipelineSummary, now = Date.now()): Issue[] {
  const issues: Issue[] = [];
  for (const item of summaries) {
    if (item.service_status === 'UNREACHABLE') issues.push({ key: `service-${item.source}`, tone: 'red', title: `${sourceNames[item.source]} service is unreachable`, detail: 'The scraper container does not answer; scheduled runs of this source cannot start.', to: `/admin/scrapers/${item.source}`, action: 'Open source' });
  }
  for (const run of overview.runs) {
    if (now - Date.parse(run.requested_at) > 24 * HOUR) continue;
    const name = run.type === 'scraper' ? `${sourceNames[run.source as Source] ?? run.source} run ${run.id.slice(-8)}` : `${pipelineKindNames[run.kind as keyof typeof pipelineKindNames] ?? run.kind} run ${run.id.slice(-8)}`;
    const to = run.type === 'scraper' ? `/admin/scrapers/runs/${run.id}` : `/admin/processing/runs/${run.id}${run.failed_step ? `?step=${run.failed_step}` : ''}`;
    if (run.status === 'FAILED' || run.status === 'UNKNOWN') {
      const where = run.failed_step ? ` at ${stepLabel(run.failed_step)}` : '';
      issues.push({ key: run.id, tone: run.status === 'FAILED' ? 'red' : 'amber', title: `${name} ${run.status === 'FAILED' ? 'failed' : 'has an unconfirmed outcome'}${where}`,
        detail: [run.error ? `${run.error.code}: ${run.error.message}` : null, explainCode(run.error?.code)].filter(Boolean).join(' — '), to, action: 'Open run' });
    } else if (run.health === 'DOWN' || run.health === 'DEGRADED') {
      issues.push({ key: run.id, tone: run.health === 'DOWN' ? 'red' : 'amber', title: `${name} ${run.health === 'DOWN' ? 'collected nothing' : 'was degraded'}`,
        detail: 'Some targets failed; the run log names each one and why (CAPTCHA, timeouts, unavailable channels).', to, action: 'Open run' });
    }
  }
  if (pipeline && pipeline.backlog.expired > 0) issues.push({ key: 'expired', tone: 'red', title: `${number(pipeline.backlog.expired)} events left Kafka before any ingest`, detail: 'They cannot be recovered. Run ingest more often than the topic retention.', to: '/admin/processing/kafka', action: 'Open Kafka input' });
  return issues;
}

/** The attention list; says so plainly when nothing needs a hand. */
function NeedsAttention({ issues }: { issues: Issue[] }) {
  const t = useT();
  return <Panel title="Needs attention" description="What went wrong in the last 24 hours, and what it means.">
    {issues.length ? <ul className="issues">{issues.map(issue => <li key={issue.key}>
      <span className={`issue-icon ${issue.tone}`}>{issue.tone === 'red' ? <CircleAlert size={16}/> : <TriangleAlert size={16}/>}</span>
      <div><strong>{issue.title}</strong>{issue.detail && <span>{t(issue.detail)}</span>}</div>
      <Link className="text-link" to={issue.to}>{t(issue.action)}</Link>
    </li>)}</ul> : <p className="muted all-good">{t('Nothing failed in the last 24 hours.')}</p>}
  </Panel>;
}

/** Stacked bars of posts collected per local day for the last 14 days, by source. */
function PostsPerDay({ series, now }: { series: DayPosts[]; now: number }) {
  const t = useT();
  const days = Array.from({ length: 14 }, (_, index) => localDay(now - (13 - index) * 24 * HOUR));
  const totals = days.map(day => sources.reduce((sum, source) => sum + (series.find(entry => entry.day === day && entry.source === source)?.posts ?? 0), 0));
  const max = Math.max(1, ...totals);
  return <Panel title="Posts collected per day" description="Last 14 days by source (UTC+7), counted from scraper runs.">
    <div className="chart-legend">{sources.map(source => <span key={source}><i style={{ background: palette[source] }}/>{sourceNames[source]}</span>)}</div>
    <div className="day-bars" role="img" aria-label={days.map((day, index) => `${day}: ${totals[index]} posts`).join(', ')}>
      {days.map((day, index) => <div key={day} className="day-bar" title={`${day}: ${number(totals[index])} ${t('posts')}`}>
        <div className="day-stack" style={{ height: `${(totals[index] / max) * 100}%` }}>
          {sources.map(source => { const posts = series.find(entry => entry.day === day && entry.source === source)?.posts ?? 0;
            return posts ? <span key={source} style={{ flexGrow: posts, background: palette[source] }}/> : null; })}
        </div>
      </div>)}
    </div>
    <div className="day-axis">{days.map((day, index) => <span key={day}>{index === days.length - 1 ? t('today') : index % 2 === 0 ? day.slice(8) + '/' + day.slice(5, 7) : ''}</span>)}</div>
  </Panel>;
}

/** Colour class of a run bar. */
function barTone(run: OverviewRun): string {
  if (isActiveRun(run.status as never)) return 'running';
  if (run.status === 'COMPLETED') return run.health === 'DOWN' || run.health === 'DEGRADED' ? 'warn' : 'ok';
  if (run.status === 'CANCELLED') return 'stop';
  return 'fail';
}

/** One lane per scraper and one for processing; each run is a bar placed by its start and end within 24 hours. */
function Timeline({ runs, now }: { runs: OverviewRun[]; now: number }) {
  const t = useT();
  const from = now - 24 * HOUR;
  const lanes: [string, OverviewRun[]][] = [...sources.map(source => [sourceNames[source], runs.filter(run => run.type === 'scraper' && run.source === source)] as [string, OverviewRun[]]),
    [t('Processing'), runs.filter(run => run.type === 'pipeline')]];
  const place = (run: OverviewRun) => {
    const start = Math.max(from, Date.parse(run.started_at ?? run.requested_at)), end = run.finished_at ? Date.parse(run.finished_at) : now;
    return { left: `${((start - from) / (24 * HOUR)) * 100}%`, width: `max(4px, ${(Math.max(0, end - start) / (24 * HOUR)) * 100}%)` };
  };
  return <Panel title="Runs in the last 24 hours" description="Each bar is one run, coloured by its outcome; select a bar to open it." action={<Link className="text-link" to="/admin/processing">{t('All runs')} <ArrowRight size={14}/></Link>}>
    <div className="timeline">
      {lanes.map(([label, laneRuns]) => <div key={label} className="timeline-lane">
        <span>{label}</span>
        <div className="timeline-track">{laneRuns.filter(run => (run.finished_at ? Date.parse(run.finished_at) : now) >= from).map(run =>
          <Link key={run.id} className={`timeline-bar ${barTone(run)}`} style={place(run)} to={run.type === 'scraper' ? `/admin/scrapers/runs/${run.id}` : `/admin/processing/runs/${run.id}`}
            title={`${label} · ${run.status.toLowerCase()} · ${date(run.started_at ?? run.requested_at)}`}/>)}</div>
      </div>)}
      <div className="timeline-axis"><span>{t('24 h ago')}</span><span>18 h</span><span>12 h</span><span>6 h</span><span>{t('now')}</span></div>
    </div>
  </Panel>;
}

/** Scraper and processing runs together, newest first. */
function RecentRuns({ runs }: { runs: OverviewRun[] }) {
  const t = useT();
  return <Panel title="Recent runs" description="Scraper and processing runs together, newest first.">
    <div className="table-wrap"><table><thead><tr><th>{t('What')}</th><th>{t('Run')}</th><th>{t('Status')}</th><th className="numeric">{t('Output')}</th><th className="numeric">{t('Duration')}</th><th>{t('When')}</th></tr></thead><tbody>
      {runs.slice(0, 8).map(run => <tr key={run.id}>
        <td>{run.type === 'scraper' && run.source ? <SourceBadge source={run.source}/> : <strong>{t('Processing')}</strong>}<small className="block muted">{run.type === 'pipeline' ? `${t(pipelineKindNames[run.kind as keyof typeof pipelineKindNames] ?? run.kind)} · ` : ''}{t(run.type === 'scraper' ? runTriggerNames[run.trigger as RunTrigger] ?? run.trigger : run.trigger.toLowerCase())}</small></td>
        <td><Link className="record-title mono" to={run.type === 'scraper' ? `/admin/scrapers/runs/${run.id}` : `/admin/processing/runs/${run.id}`}>{run.id.slice(-8)}</Link></td>
        <td><Badge value={run.status}/></td>
        <td className="numeric">{run.type === 'scraper' ? `${number(run.posts ?? 0)} ${t('posts')}` : run.failed_step ? t(stepLabel(run.failed_step)) : '—'}</td>
        <td className="numeric muted">{run.started_at ? elapsed(run.started_at, run.finished_at) : '—'}</td>
        <td className="muted nowrap"><Time value={run.requested_at}/></td>
      </tr>)}
    </tbody></table></div>
  </Panel>;
}

/**
 * Operations overview (plan v0.6 round 3, mockup approved 24/11): headline numbers, health of every part,
 * what needs attention, posts per day, the runs of the last 24 hours, the source tiles and recent runs.
 * Everything updates from server events; nothing polls.
 */
export function AdminOverview() {
  const { mode } = usePreferences(), summaries = useSummaries(), t = useT();
  const overview = useQuery({ queryKey: ['overview', mode], queryFn: ({ signal }) => fetchOverview(mode, signal) });
  const pipeline = useQuery({ queryKey: ['pipeline', mode, 'summary'], queryFn: ({ signal }) => pipelineApi(mode).summary(signal) });
  const schedule = useQuery({ queryKey: ['pipeline', mode, 'schedule'], queryFn: ({ signal }) => scheduleApi(mode).get(signal), enabled: mode !== 'demo' });
  const running = Boolean(overview.data?.runs.some(run => isActiveRun(run.status as never)));
  const now = useNow(running);
  return <>
    <PageHeading title="Overview" description="Is the system healthy, what came in today, and what needs a hand."/>
    <QueryState query={overview}>{overview.data && <>
      <Headline overview={overview.data} pipeline={pipeline.data} schedule={schedule.data}/>
      <HealthStrip summaries={summaries.data} pipeline={pipeline.data} schedule={schedule.data}/>
      <div className="two-col">
        <NeedsAttention issues={issuesOf(overview.data, summaries.data, pipeline.data, now)}/>
        <PostsPerDay series={overview.data.posts_per_day} now={now}/>
      </div>
      <Timeline runs={overview.data.runs} now={now}/>
      <Panel title="Sources" description="Every signal written out; select a source to configure it." action={<Link className="text-link" to="/admin/scrapers">{t('Manage sources')} <ArrowRight size={14}/></Link>}>
        <QueryState query={summaries}>{summaries.data && <ScraperCards items={summaries.data}/>}</QueryState>
      </Panel>
      <RecentRuns runs={overview.data.runs}/>
    </>}</QueryState>
  </>;
}
