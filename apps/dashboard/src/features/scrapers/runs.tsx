import { RunControls } from './run-controls';
import { RecordRow } from '../../components/records';
import { Link, useParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { CircleAlert, Copy, Image, ImageOff, RefreshCw, Target, Upload } from 'lucide-react';
import { Fragment, useState, type ReactNode } from 'react';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { runLogsApi } from '../../data/run-logs-api';
import { RunLogPanel, targetProgress, useRunLog } from '../runs/run-log';
import { explainCode } from '../runs/error-codes';
import { isActiveRun, sourceNames, sources, runScopeNames, type DataMode, type ScraperRun, type Source } from '../../data/contracts';
import { Badge, BackLink, Button, Empty, Field, Notice, PageHeading, Pagination, Panel, QueryState, SourceBadge, Time, statusNames } from '../../components/ui';
import { date, elapsed, number, pageNumber } from '../../lib/format';
import { useFilters, useVisible } from '../../lib/hooks';
import { fieldLabels } from '../../lib/validation';

/** Scope label of a run; News only has seeds. */
function scopeLabel(run: ScraperRun): string { return run.source === 'news' ? 'Seeds only' : runScopeNames[run.target_scope || 'ALL']; }

/** Execution history: source and outcome first, identifiers as secondary text. */
export function RunTable({ runs }: { runs: ScraperRun[] }) {
  if (!runs.length) return <Empty title="No matching scraper runs" description="No run matches the filters, or no run has been started yet."/>;
  return <div className="table-wrap"><table><thead><tr><th>Run</th><th>Status</th><th>Health</th><th className="numeric">Posts</th><th>Duration</th><th>Requested</th></tr></thead><tbody>
    {runs.map(run => <RecordRow key={run.id} to={`/admin/scrapers/runs/${run.id}`}>
      <td><Link className="record-title run-title" to={`/admin/scrapers/runs/${run.id}`}><SourceBadge source={run.source}/></Link><small>{scopeLabel(run)} · {run.trigger.toLowerCase()} · <code>{run.id.slice(-8)}</code></small></td>
      <td><Badge value={run.status}/></td>
      <td>{run.health_status ? <Badge value={run.health_status}/> : <span className="muted">—</span>}</td>
      <td className="numeric strong">{number(run.counts.items_published)}</td>
      <td className="muted nowrap">{run.started_at ? elapsed(run.started_at, run.finished_at) : '—'}</td>
      <td className="muted nowrap"><Time value={run.requested_at}/></td>
    </RecordRow>)}
  </tbody></table></div>;
}

/**
 * Run history with the server's closed filters; used on the Scrapers page and in each source's Runs tab.
 * @param source Fix the history to one source and hide the source filter.
 */
export function RunHistory({ source }: { source?: Source }) {
  const { mode } = usePreferences(), filters = useFilters(), visible = useVisible();
  const options = { 'filter[source]': source ?? (filters.params.get('source') || undefined), 'filter[status]': filters.params.get('status') || undefined, 'filter[trigger]': filters.params.get('trigger') || undefined, 'page[number]': pageNumber(filters.params.get('page')), 'page[size]': 10, sort: filters.params.get('runs_sort') || '-requested_at' };
  const query = useQuery({ queryKey: ['scraper', mode, 'runs', options], queryFn: ({ signal }) => scraperApi(mode).runs(options, signal), refetchInterval: query => visible && query.state.data?.items.some(run => isActiveRun(run.status)) ? 2000 : false });
  return <Panel title="Run history" description="Collection runs; posts go to Kafka, runs keep only counters." action={<Button variant="secondary" onClick={() => { void query.refetch(); }}><RefreshCw size={15}/>Refresh</Button>}>
    <div className="filters">
      {!source && <Field label="Source"><select value={filters.params.get('source') || ''} onChange={e => filters.set('source', e.target.value)}><option value="">All sources</option>{sources.map(s => <option key={s} value={s}>{sourceNames[s]}</option>)}</select></Field>}
      <Field label="Status"><select value={filters.params.get('status') || ''} onChange={e => filters.set('status', e.target.value)}><option value="">All statuses</option>{['QUEUED', 'RUNNING', 'PAUSE_REQUESTED', 'PAUSED', 'RESUME_REQUESTED', 'CANCEL_REQUESTED', 'CANCELLED', 'COMPLETED', 'FAILED', 'UNKNOWN'].map(status => <option key={status} value={status}>{statusNames[status]}</option>)}</select></Field>
      <Field label="Trigger"><select value={filters.params.get('trigger') || ''} onChange={e => filters.set('trigger', e.target.value)}><option value="">All triggers</option><option value="MANUAL">Manual</option><option value="SCHEDULED">Scheduled</option></select></Field>
      <Field label="Sort by"><select value={options.sort} onChange={e => filters.set('runs_sort', e.target.value)}><option value="-requested_at">Newest request</option><option value="requested_at">Oldest request</option><option value="-finished_at">Latest finish</option><option value="status">Status A–Z</option></select></Field>
    </div>
    <QueryState query={query}>{query.data && <><RunTable runs={query.data.items}/><Pagination page={query.data.page} onPage={value => filters.set('page', String(value))}/></>}</QueryState>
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
  const steps: [string, string | null][] = [['Requested', run.requested_at], ['Started', run.started_at], ['Finished', run.finished_at]];
  return <ol className="run-stepper">{steps.map(([label, at], index) => <li key={label} className={at ? 'done' : ''}>
    <span className="stepper-dot"/>
    <strong>{label}</strong>
    <span className="muted">{at ? date(at) : '—'}</span>
    {index > 0 && steps[index - 1][1] && at && <span className="stepper-gap">{index === 1 ? 'waited' : 'ran'} {elapsed(steps[index - 1][1], at)}</span>}
  </li>)}</ol>;
}

/** Targets of a run as one bar: succeeded and failed shares of the requested targets. */
function TargetBar({ requested, failed }: { requested: number; failed: number }) {
  const ok = Math.max(0, requested - failed), label = `${number(requested)} targets · ${number(failed)} failed`;
  return <div className="target-bar"><div className="bar-track" role="img" aria-label={label}>{requested > 0 && <><span className="ok" style={{ width: `${(ok / requested) * 100}%` }}/><span className="failed" style={{ width: `${(failed / requested) * 100}%` }}/></>}</div><span className="muted">{label}</span></div>;
}

/** One image-archival figure with its icon; only rendered when the scraper reported media counters. */
function MediaFigure({ icon, label, value }: { icon: ReactNode; label: string; value: string }) {
  return <div className="media-figure">{icon}<strong>{value}</strong><span>{label}</span></div>;
}

/** Copy an identifier to the clipboard; the button stays usable without clipboard permission. */
function CopyId({ value }: { value: string }) {
  return <button type="button" className="copy-id" aria-label={`Copy ${value}`} title="Copy" onClick={() => { void navigator.clipboard?.writeText(value).catch(() => undefined); }}><Copy size={13}/></button>;
}

/** Poll a specific run only while active and visible, preserving UNKNOWN outcomes. */
export function RunDetailPage() {
  const { id = '' } = useParams(), { mode } = usePreferences(), visible = useVisible();
  const query = useQuery({ queryKey: ['scraper', mode, 'run', id], queryFn: ({ signal }) => scraperApi(mode).run(id, signal), refetchInterval: query => visible && isActiveRun(query.state.data?.status) ? 2000 : false });
  const run = query.data, media = run?.counts;
  return <>
    <BackLink to="/admin/scrapers">Scrapers</BackLink>
    <PageHeading title={run ? `${sourceNames[run.source]} run` : 'Run details'} description={run ? `Run ${run.id.slice(-8)} · ${scopeLabel(run)}` : 'Loading run details.'} action={<Button variant="secondary" onClick={() => { void query.refetch(); }}><RefreshCw size={15}/>Refresh</Button>}/>
    <QueryState query={query}>{run && media && <>
      <RunControls run={run}/>
      <section className="panel run-hero">
        <div className="run-hero-figure"><SourceBadge source={run.source}/><div><strong>{number(run.counts.items_published)}</strong><span>posts published{run.started_at ? ` in ${elapsed(run.started_at, run.finished_at)}` : ''}</span></div></div>
        <div className="run-hero-states"><span className="muted">Status</span><Badge value={run.status}/><span className="muted">Health</span>{run.health_status ? <Badge value={run.health_status}/> : <span className="muted">—</span>}</div>
        <TargetBar requested={run.counts.targets_requested} failed={run.counts.targets_failed}/>
        <RunStepper run={run}/>
      </section>
      {run.status === 'UNKNOWN' && <Notice>The outcome is unconfirmed. UNKNOWN does not mean failed or no items in Kafka.</Notice>}
      {run.status === 'FAILED' && run.counts.items_published > 0 && <Notice>This run stopped early. The confirmed published items remain in Kafka.</Notice>}
      {run.error && <Notice><strong>{run.error.code}</strong><p>{run.error.message}</p>{explainCode(run.error.code) && <p>{explainCode(run.error.code)}</p>}</Notice>}
      {media.media_discovered == null ? <p className="muted media-missing"><ImageOff size={15}/>Image archival was not reported for this run.</p> : <Panel title="Image archival">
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
          <dt>Trigger</dt><dd>{run.trigger === 'MANUAL' ? 'Manual' : 'Scheduled'}</dd>
          <dt>Target scope</dt><dd>{scopeLabel(run)}</dd>
          <dt>Config revision</dt><dd>{run.config_revision}</dd>
          {run.targets && <><dt>Targets</dt><dd>{number(run.targets.seeds)} seed channels · {number(run.targets.keywords)} keywords</dd></>}
        </dl>
        <RunSettings options={run.options}/>
        <details className="tech-details"><summary>Technical identifiers</summary><dl className="definition-list">
          <dt>Run ID</dt><dd><code>{run.id}</code><CopyId value={run.id}/></dd>
          <dt>Command ID</dt><dd><code>{run.command_id}</code><CopyId value={run.command_id}/></dd>
          <dt>Scraper poll ID</dt><dd>{run.scraper_poll_id ? <><code>{run.scraper_poll_id}</code><CopyId value={run.scraper_poll_id}/></> : 'Not received'}</dd>
        </dl></details>
        <Link className="text-link" to={`/admin/scrapers/${run.source}`}>Open source configuration</Link>
      </Panel>
    </>}</QueryState>
  </>;
}

/** Runtime settings frozen into the run at dispatch; settings left unset used the scraper's defaults. */
export function RunSettings({ options }: { options: ScraperRun['options'] }) {
  if (options === undefined) return null;
  const entries = Object.entries(options ?? {}).filter(([, value]) => value !== null && value !== undefined);
  return <div className="run-settings">
    <h3>Run settings</h3>
    {entries.length ? <dl className="definition-list">{entries.map(([key, value]) => <Fragment key={key}><dt>{fieldLabels[key] ?? key.replaceAll('_', ' ')}</dt><dd>{typeof value === 'boolean' ? (value ? 'Yes' : 'No') : String(value)}</dd></Fragment>)}</dl>
      : <p className="muted text-sm">No overrides at dispatch: the scraper used its own defaults.</p>}
    <p className="muted text-sm">Frozen when the run started; later configuration changes do not affect it.</p>
  </div>;
}

/** Targets on the left (outcome derived from their log lines), the selected target's or the whole run's log on the right. */
function RunLogSection({ run }: { run: ScraperRun }) {
  const { mode } = usePreferences();
  const active = isActiveRun(run.status);
  const log = useRunLog((after, limit, signal) => scraperRunLogs(mode, run.id, after, limit, signal), active, `${mode}:${run.id}`);
  const [target, setTarget] = useState<string | null>(null);
  const targets = targetProgress(log.lines);
  const done = targets.filter(t => t.status !== 'RUNNING').length;
  const selectedCode = targets.find(t => t.target === target)?.code;
  const lines = target ? log.lines.filter(line => (line.target ?? line.fields?.target_id) === target) : log.lines;
  return <div className="run-log-layout">
    <Panel title="Targets" description={targets.length ? `${done} of ${number(run.counts.targets_requested)} reported an outcome in the log.` : 'Targets appear as the scraper logs them.'}>
      <ul className="target-progress">
        <li><button type="button" className={target === null ? 'selected' : ''} aria-pressed={target === null} onClick={() => setTarget(null)}>All lines<small>{number(log.lines.length)}</small></button></li>
        {targets.map(t => <li key={t.target}><button type="button" className={`${t.status.toLowerCase()} ${target === t.target ? 'selected' : ''}`} aria-pressed={target === t.target} onClick={() => setTarget(t.target)}>
          <span className="target-name" title={t.code ? `${t.target} · ${t.code}` : t.target}><span>{t.target}</span>{t.code && <small>{t.code}</small>}</span><Badge value={t.status === 'DONE' ? 'COMPLETED' : t.status}>{t.status === 'DONE' ? 'Done' : t.status === 'FAILED' ? 'Failed' : 'Running'}</Badge>
        </button></li>)}
      </ul>
      {selectedCode && explainCode(selectedCode) && <p className="muted target-explain">{explainCode(selectedCode)}</p>}
    </Panel>
    <RunLogPanel title={target ? `${target} · log` : 'Run log'} lines={lines} error={log.error} loading={log.loading} active={active} showScope={!target}/>
  </div>;
}

/** Read one page of a scraper run's log. */
function scraperRunLogs(mode: DataMode, runId: string, after: string, limit: number, signal: AbortSignal) {
  return runLogsApi(mode).scraper(runId, { after, limit }, signal);
}
