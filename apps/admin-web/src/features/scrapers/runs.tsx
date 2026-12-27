import { RunControls } from './run-controls';
import { RecordRow } from '../../components/records';
import { Link, useParams } from 'react-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, CircleAlert, Copy, Image, ImageOff, RefreshCw, Target, Upload } from 'lucide-react';
import { Fragment, useState, type ReactNode } from 'react';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { runLogsApi } from '../../data/run-logs-api';
import { RunLogPanel, targetProgress, useRunLog } from '../runs/run-log';
import { fallbackPollInterval, useLiveState, useNow } from '../../data/live-events';
import { explainCode } from '../runs/error-codes';
import { isActiveRun, sourceNames, sources, runScopeNames, runTriggerNames, type DataMode, type RunDay, type RunTrigger, type ScraperRun, type Source } from '../../data/contracts';
import { Badge, BackLink, Button, Empty, Facts, Field, Notice, PageHeading, Pagination, Panel, QueryState, SourceBadge, Time, statusNames } from '../../components/ui';
import { date, day, elapsed, number, pageNumber } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { useFilters } from '../../lib/hooks';
import { fieldLabels } from '../../lib/validation';

/** Scope label of a run; News only has seeds. */
function scopeLabel(run: ScraperRun): string { return run.source === 'news' ? 'Seeds only' : runScopeNames[run.target_scope || 'ALL']; }

/** Format active execution duration: freeze at `paused_at` while PAUSED and exclude accumulated pause time. */
export function runElapsed(run: ScraperRun, now = Date.now()): string {
  if (!run.started_at) return '—';
  const end = run.status === 'PAUSED' ? (run.paused_at ?? run.finished_at ?? run.started_at) : run.finished_at;
  return elapsed(run.started_at, end, now, run.paused_duration_ms ?? 0);
}

/** Execution history: source and outcome first, identifiers as secondary text. */
export function RunTable({ runs }: { runs: ScraperRun[] }) {
  const t = useT();
  if (!runs.length) return <Empty title="No matching scraper runs" description="No run matches the filters, or no run has been started yet."/>;
  return <div className="table-wrap"><table><thead><tr><th>{t('Run')}</th><th>{t('Status')}</th><th>{t('Health')}</th><th className="numeric">{t('Posts')}</th><th>{t('Duration')}</th><th>{t('Requested')}</th></tr></thead><tbody>
    {runs.map(run => <RecordRow key={run.id} to={`/admin/scrapers/runs/${run.id}`}>
      <td><Link className="record-title run-title" to={`/admin/scrapers/runs/${run.id}`}><SourceBadge source={run.source}/></Link><small><Facts items={[t(scopeLabel(run)), t(runTriggerNames[run.trigger]), <code>{run.id.slice(-8)}</code>]}/></small></td>
      <td><Badge value={run.status}/></td>
      <td>{run.health_status ? <Badge value={run.health_status}/> : <span className="muted">—</span>}</td>
      <td className="numeric strong">{number(run.counts.items_published)}</td>
      <td className="muted nowrap">{runElapsed(run)}</td>
      <td className="muted nowrap"><Time value={run.requested_at}/></td>
    </RecordRow>)}
  </tbody></table></div>;
}

/** Runs per page inside an opened day. */
const DAY_RUNS = 10;

/** Runs behind one day row, loaded when the row is opened. */
function DayRuns({ sum, filter }: { sum: RunDay; filter: Record<string, string | undefined> }) {
  const { mode } = usePreferences(), [page, setPage] = useState(1);
  const options = { ...filter, 'filter[source]': sum.source, 'filter[day]': sum.day, 'page[number]': page, 'page[size]': DAY_RUNS, sort: '-requested_at' };
  const query = useQuery({ queryKey: ['scraper', mode, 'runs', options], queryFn: ({ signal }) => scraperApi(mode).runs(options, signal) });
  return <QueryState query={query}>{query.data && <><RunTable runs={query.data.items}/><Pagination page={query.data.page} onPage={setPage}/></>}</QueryState>;
}

/** Run outcomes of a day as short facts, leaving out the ones that did not happen. */
function dayOutcomes(t: ReturnType<typeof useT>, sum: RunDay): string[] {
  const parts: [string, number][] = [['{count} running', sum.active], ['{count} completed', sum.completed], ['{count} failed', sum.failed], ['{count} cancelled', sum.cancelled], ['{count} unconfirmed', sum.unknown]];
  return parts.filter(([, count]) => count > 0).map(([label, count]) => t(label, { count: number(count) }));
}

/** What started the runs of a day; empty when they all started the same way. */
function dayTriggers(t: ReturnType<typeof useT>, sum: RunDay): string[] {
  const parts = ([['MANUAL', sum.manual], ['SCHEDULED', sum.scheduled], ['QUEUE', sum.queued]] as [RunTrigger, number][]).filter(([, count]) => count > 0);
  return parts.length > 1 ? parts.map(([trigger, count]) => `${number(count)} ${t(runTriggerNames[trigger]).toLowerCase()}`) : [];
}

/**
 * Run history summed by day and source, because a queued source makes dozens of small runs a day. A row
 * opens to its runs.
 *
 * @param days Day sums, newest first.
 * @param filter Status and trigger filters, applied to the opened runs too.
 */
export function RunDayTable({ days, filter }: { days: RunDay[]; filter: Record<string, string | undefined> }) {
  const t = useT(), [open, setOpen] = useState<Set<string>>(new Set());
  if (!days.length) return <Empty title="No matching scraper runs" description="No run matches the filters, or no run has been started yet."/>;
  const toggle = (id: string) => setOpen(previous => { const next = new Set(previous); if (!next.delete(id)) next.add(id); return next; });
  return <div className="table-wrap"><table className="run-days"><thead><tr><th>{t('Day')}</th><th>{t('Source')}</th><th>{t('Runs')}</th><th className="numeric">{t('Posts')}</th><th className="numeric">{t('Targets')}</th><th>{t('Crawl time')}</th></tr></thead><tbody>
    {days.map(sum => {
      const id = `${sum.day}:${sum.source}`, expanded = open.has(id);
      return <Fragment key={id}>
        <tr className={expanded ? 'selected' : undefined}>
          <td><button type="button" className="day-toggle" aria-expanded={expanded} aria-label={`${sourceNames[sum.source]} ${day(sum.day)}`} onClick={() => toggle(id)}>{expanded ? <ChevronDown size={15}/> : <ChevronRight size={15}/>}<strong>{day(sum.day)}</strong></button></td>
          <td><SourceBadge source={sum.source}/></td>
          <td><strong>{number(sum.runs)}</strong><small className="block"><Facts items={dayOutcomes(t, sum)}/></small>{dayTriggers(t, sum).length > 0 && <small className="block"><Facts items={dayTriggers(t, sum)}/></small>}</td>
          <td className="numeric strong">{number(sum.items_published)}</td>
          <td className="numeric">{number(sum.targets_requested)}<small className="block"><Facts items={[sum.targets_failed > 0 && t('{count} failed', { count: number(sum.targets_failed) }), sum.targets_not_attempted > 0 && t('{count} not run', { count: number(sum.targets_not_attempted) })]}/></small></td>
          <td className="muted nowrap">{sum.duration_ms > 0 ? elapsed(new Date(0).toISOString(), new Date(sum.duration_ms).toISOString()) : '—'}</td>
        </tr>
        {expanded && <tr className="day-runs"><td colSpan={6}><DayRuns sum={sum} filter={filter}/></td></tr>}
      </Fragment>;
    })}
  </tbody></table></div>;
}

/** Day sums with their own query and paging. */
function DayHistory({ source, filter, page, onPage }: { source?: string; filter: Record<string, string | undefined>; page: number; onPage: (page: number) => void }) {
  const { mode } = usePreferences();
  const options = { ...filter, 'filter[source]': source, 'page[number]': page, 'page[size]': 10 };
  const query = useQuery({ queryKey: ['scraper', mode, 'run-days', options], queryFn: ({ signal }) => scraperApi(mode).runDays(options, signal) });
  return <QueryState query={query}>{query.data && <><RunDayTable days={query.data.items} filter={filter}/><Pagination page={query.data.page} onPage={onPage}/></>}</QueryState>;
}

/** Every run on its own row with its own query and paging. */
function FlatHistory({ source, filter, sort, page, onPage }: { source?: string; filter: Record<string, string | undefined>; sort: string; page: number; onPage: (page: number) => void }) {
  const { mode } = usePreferences();
  const options = { ...filter, 'filter[source]': source, 'page[number]': page, 'page[size]': 10, sort };
  const query = useQuery({ queryKey: ['scraper', mode, 'runs', options], queryFn: ({ signal }) => scraperApi(mode).runs(options, signal) });
  return <QueryState query={query}>{query.data && <><RunTable runs={query.data.items}/><Pagination page={query.data.page} onPage={onPage}/></>}</QueryState>;
}

/**
 * Run history with the server's closed filters, grouped by day unless the user asks for every run; used on the Scrapers page and in each source's Runs tab.
 * @param source Fix the history to one source and hide the source filter.
 */
export function RunHistory({ source }: { source?: Source }) {
  const t = useT(), { mode } = usePreferences(), filters = useFilters(), client = useQueryClient();
  const flat = filters.params.get('view') === 'runs', sort = filters.params.get('runs_sort') || '-requested_at';
  const filter = { 'filter[status]': filters.params.get('status') || undefined, 'filter[trigger]': filters.params.get('trigger') || undefined };
  const shared = { source: source ?? (filters.params.get('source') || undefined), filter, page: pageNumber(filters.params.get('page')), onPage: (value: number) => filters.set('page', String(value)) };
  /** Reload the day sums and every opened list. */
  const refresh = () => { for (const key of ['runs', 'run-days']) void client.invalidateQueries({ queryKey: ['scraper', mode, key] }); };
  return <Panel title="Run history" description="Collection runs; posts go to Kafka, runs keep only counters." action={<Button variant="secondary" onClick={refresh}><RefreshCw size={15}/>{t('Refresh')}</Button>}>
    <div className="filters">
      <Field label="Show"><select value={flat ? 'runs' : ''} onChange={e => filters.set('view', e.target.value)}><option value="">{t('Totals by day')}</option><option value="runs">{t('Every run')}</option></select></Field>
      {!source && <Field label="Source"><select value={filters.params.get('source') || ''} onChange={e => filters.set('source', e.target.value)}><option value="">{t('All sources')}</option>{sources.map(s => <option key={s} value={s}>{sourceNames[s]}</option>)}</select></Field>}
      <Field label="Status"><select value={filters.params.get('status') || ''} onChange={e => filters.set('status', e.target.value)}><option value="">{t('All statuses')}</option>{['QUEUED', 'RUNNING', 'PAUSE_REQUESTED', 'PAUSED', 'RESUME_REQUESTED', 'CANCEL_REQUESTED', 'CANCELLED', 'COMPLETED', 'FAILED', 'UNKNOWN'].map(status => <option key={status} value={status}>{t(statusNames[status])}</option>)}</select></Field>
      <Field label="Trigger"><select value={filters.params.get('trigger') || ''} onChange={e => filters.set('trigger', e.target.value)}><option value="">{t('All triggers')}</option>{(Object.keys(runTriggerNames) as RunTrigger[]).map(trigger => <option key={trigger} value={trigger}>{t(runTriggerNames[trigger])}</option>)}</select></Field>
      {flat && <Field label="Sort by"><select value={sort} onChange={e => filters.set('runs_sort', e.target.value)}><option value="-requested_at">{t('Newest request')}</option><option value="requested_at">{t('Oldest request')}</option><option value="-finished_at">{t('Latest finish')}</option><option value="status">{t('Status A–Z')}</option></select></Field>}
    </div>
    {flat ? <FlatHistory {...shared} sort={sort}/> : <DayHistory {...shared}/>}
  </Panel>;
}

/** Cross-source run history on its own page (`/admin/scrapers/runs`); the Scrapers page shows the same history. */
export function RunsPage() {
  return <>
    <PageHeading title="Scraper runs" description="Collection runs of every source; posts go to Kafka, runs keep only counters."/>
    <RunHistory/>
  </>;
}

/** Requested → started → finished as a horizontal stepper, with the wait and run durations between steps. */
function RunStepper({ run }: { run: ScraperRun }) {
  const t = useT();
  const steps: [string, string | null][] = [['Requested', run.requested_at], ['Started', run.started_at], ['Finished', run.finished_at]];
  return <ol className="run-stepper">{steps.map(([label, at], index) => <li key={label} className={at ? 'done' : ''}>
    <span className="stepper-dot"/>
    <strong>{t(label)}</strong>
    <span className="muted">{at ? date(at) : '—'}</span>
    {index > 0 && steps[index - 1][1] && at && <span className="stepper-gap">{t(index === 1 ? 'waited' : 'ran')} {elapsed(steps[index - 1][1], at, Date.now(), index === 2 ? (run.paused_duration_ms ?? 0) : 0)}</span>}
  </li>)}</ol>;
}

/** Targets of a run as one bar: succeeded and failed shares; targets a stopped poll never reached stay unfilled, and an unfinished run fills only its failures. */
function TargetBar({ requested, failed, skipped = 0, active = false }: { requested: number; failed: number; skipped?: number; active?: boolean }) {
  const t = useT();
  const ok = active ? 0 : Math.max(0, requested - failed - skipped);
  const facts = [t('{count} targets', { count: number(requested) }), t('{count} failed', { count: number(failed) }), skipped > 0 && t('{count} not run', { count: number(skipped) })].filter(Boolean);
  return <div className="target-bar"><div className="bar-track" role="img" aria-label={facts.join(', ')}>{requested > 0 && <><span className="ok" style={{ width: `${(ok / requested) * 100}%` }}/><span className="failed" style={{ width: `${(failed / requested) * 100}%` }}/></>}</div><span className="muted"><Facts items={facts}/></span></div>;
}

/** One image-archival figure with its icon; only rendered when the scraper reported media counters. */
function MediaFigure({ icon, label, value }: { icon: ReactNode; label: string; value: string }) {
  const t = useT();
  return <div className="media-figure">{icon}<strong>{value}</strong><span>{t(label)}</span></div>;
}

/** Copy an identifier to the clipboard; the button stays usable without clipboard permission. */
function CopyId({ value }: { value: string }) {
  const t = useT();
  return <button type="button" className="copy-id" aria-label={`Copy ${value}`} title={t('Copy')} onClick={() => { void navigator.clipboard?.writeText(value).catch(() => undefined); }}><Copy size={13}/></button>;
}

/** Poll a specific run only while active and visible, preserving UNKNOWN outcomes. */
export function RunDetailPage() {
  const t = useT(), { id = '' } = useParams(), { mode } = usePreferences();
  const live = useLiveState();
  const query = useQuery({ queryKey: ['scraper', mode, 'run', id], queryFn: ({ signal }) => scraperApi(mode).run(id, signal),
    refetchInterval: current => fallbackPollInterval(isActiveRun(current.state.data?.status), live) });
  const run = query.data, media = run?.counts;
  useNow(isActiveRun(run?.status) && run?.status !== 'PAUSED');
  return <>
    <BackLink to="/admin/scrapers">Scrapers</BackLink>
    <PageHeading title={run ? t('{source} run', { source: sourceNames[run.source] }) : 'Run details'} description={run ? <Facts items={[`${t('Run')} #${run.id.slice(-8)}`, t(scopeLabel(run))]}/> : 'Loading run details.'} action={<Button variant="secondary" onClick={() => { void query.refetch(); }}><RefreshCw size={15}/>{t('Refresh')}</Button>}/>
    <QueryState query={query}>{run && media && <>
      <RunControls run={run}/>
      <section className="panel run-hero">
        <div className="run-hero-figure"><SourceBadge source={run.source}/><div><strong>{number(run.counts.items_published)}</strong><span>{t('posts published')}{run.started_at ? ` ${t('in')} ${runElapsed(run)}` : ''}</span></div></div>
        <div className="run-hero-states"><span className="muted">{t('Status')}</span><Badge value={run.status}/><span className="muted">{t('Health')}</span>{run.health_status ? <Badge value={run.health_status}/> : <span className="muted">—</span>}</div>
        <TargetBar requested={run.counts.targets_requested} failed={run.counts.targets_failed} skipped={run.counts.targets_not_attempted} active={isActiveRun(run.status)}/>
        <RunStepper run={run}/>
      </section>
      {run.status === 'UNKNOWN' && <Notice>{t('The outcome is unconfirmed. UNKNOWN does not mean failed or no items in Kafka.')}</Notice>}
      {run.status === 'FAILED' && run.counts.items_published > 0 && <Notice>{t('This run stopped early. The confirmed published items remain in Kafka.')}</Notice>}
      {run.error && <Notice><strong>{run.error.code}</strong><p>{run.error.message}</p>{explainCode(run.error.code) && <p>{explainCode(run.error.code)}</p>}</Notice>}
      {media.media_discovered == null ? <p className="muted media-missing"><ImageOff size={15}/>{t('Image archival was not reported for this run.')}</p> : <Panel title="Image archival">
        <div className="media-figures">
          <MediaFigure icon={<Image size={16}/>} label="Images discovered" value={number(media.media_discovered)}/>
          <MediaFigure icon={<Target size={16}/>} label="Images stored" value={number(media.media_stored)}/>
          <MediaFigure icon={<CircleAlert size={16}/>} label="Images failed" value={number(media.media_failed)}/>
          <MediaFigure icon={<Upload size={16}/>} label="New bytes uploaded" value={number(media.media_bytes_stored)}/>
          <MediaFigure icon={<ImageOff size={16}/>} label="Items with incomplete media" value={number(media.items_media_incomplete)}/>
        </div>
      </Panel>}
      <RunLogSection run={run}/>
      <Panel title="Identifiers and configuration">
        <dl className="definition-list">
          <dt>{t('Trigger')}</dt><dd>{t(runTriggerNames[run.trigger])}</dd>
          <dt>{t('Target scope')}</dt><dd>{t(scopeLabel(run))}</dd>
          <dt>{t('Config revision')}</dt><dd>{run.config_revision}</dd>
          {run.targets && <><dt>{t('Targets')}</dt><dd><Facts items={[t('{count} seed channels', { count: number(run.targets.seeds) }), t('{count} keywords', { count: number(run.targets.keywords) })]}/></dd></>}
        </dl>
        <RunSettings options={run.options}/>
        <details className="tech-details"><summary>{t('Technical identifiers')}</summary><dl className="definition-list">
          <dt>{t('Run ID')}</dt><dd><code>{run.id}</code><CopyId value={run.id}/></dd>
          <dt>{t('Command ID')}</dt><dd><code>{run.command_id}</code><CopyId value={run.command_id}/></dd>
          <dt>{t('Scraper poll ID')}</dt><dd>{run.scraper_poll_id ? <><code>{run.scraper_poll_id}</code><CopyId value={run.scraper_poll_id}/></> : t('Not received')}</dd>
        </dl></details>
        <Link className="text-link" to={`/admin/scrapers/${run.source}`}>{t('Open source configuration')}</Link>
      </Panel>
    </>}</QueryState>
  </>;
}

/** Runtime settings frozen into the run at dispatch; settings left unset used the scraper's defaults. */
export function RunSettings({ options }: { options: ScraperRun['options'] }) {
  const t = useT();
  if (options === undefined) return null;
  const entries = Object.entries(options ?? {}).filter(([, value]) => value !== null && value !== undefined);
  return <div className="run-settings">
    <h3>{t('Run settings')}</h3>
    {entries.length ? <dl className="definition-list">{entries.map(([key, value]) => <Fragment key={key}><dt>{t(fieldLabels[key] ?? key.replaceAll('_', ' '))}</dt><dd>{typeof value === 'boolean' ? t(value ? 'Yes' : 'No') : String(value)}</dd></Fragment>)}</dl>
      : <p className="muted text-sm">{t('No overrides at dispatch: the scraper used its own defaults.')}</p>}
    <p className="muted text-sm">{t('Frozen when the run started; later configuration changes do not affect it.')}</p>
  </div>;
}

/** Targets on the left (outcome derived from their log lines), the selected target's or the whole run's log on the right. */
function RunLogSection({ run }: { run: ScraperRun }) {
  const t = useT(), { mode } = usePreferences();
  const active = isActiveRun(run.status);
  const log = useRunLog((after, limit, signal) => scraperRunLogs(mode, run.id, after, limit, signal), active, `${mode}:${run.id}`, run.id);
  const [target, setTarget] = useState<string | null>(null);
  const targets = targetProgress(log.lines);
  const done = targets.filter(tg => tg.status !== 'RUNNING').length;
  const selectedCode = targets.find(tg => tg.target === target)?.code;
  const lines = target ? log.lines.filter(line => (line.target ?? line.fields?.target_id) === target) : log.lines;
  return <div className="run-log-layout">
    <Panel title="Targets" description={targets.length ? t('{done} of {total} reported an outcome in the log.', { done, total: number(run.counts.targets_requested) }) : 'Targets appear as the scraper logs them.'}>
      <ul className="target-progress">
        <li><button type="button" className={target === null ? 'selected' : ''} aria-pressed={target === null} onClick={() => setTarget(null)}>{t('All lines')}<small>{number(log.lines.length)}</small></button></li>
        {targets.map(tg => <li key={tg.target}><button type="button" className={`${tg.status.toLowerCase()} ${target === tg.target ? 'selected' : ''}`} aria-pressed={target === tg.target} onClick={() => setTarget(tg.target)}>
          <span className="target-name" title={tg.code ? `${tg.target}: ${tg.code}` : tg.target}><span>{tg.target}</span>{tg.code && <small>{tg.code}</small>}</span><Badge value={tg.status === 'DONE' ? 'COMPLETED' : tg.status}>{t(tg.status === 'DONE' ? 'Done' : tg.status === 'FAILED' ? 'Failed' : 'Running')}</Badge>
        </button></li>)}
      </ul>
      {selectedCode && explainCode(selectedCode) && <p className="muted target-explain">{explainCode(selectedCode)}</p>}
    </Panel>
    <RunLogPanel title={target ? `${target}: log` : 'Run log'} lines={lines} error={log.error} loading={log.loading} active={active} showScope={!target}/>
  </div>;
}

/** Read one page of a scraper run's log. */
function scraperRunLogs(mode: DataMode, runId: string, after: string, limit: number, signal: AbortSignal) {
  return runLogsApi(mode).scraper(runId, { after, limit }, signal);
}
