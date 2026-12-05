import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ChevronDown, CircleAlert, CircleCheck, Copy, Download, LoaderCircle, Search } from 'lucide-react';
import { Empty, ErrorBox, Panel } from '../../components/ui';
import type { RunLogEntry, RunLogPage } from '../../data/contracts';
import { onRunLog } from '../../data/live-events';
import { useT } from '../../lib/i18n';

/** Lines asked per read; a full page means more are waiting, so the next read follows at once. */
const PAGE_SIZE = 500;
/** Lines kept in the browser; older ones are dropped from view (the server keeps them). */
const MAX_LINES = 5000;

type LevelFilter = 'ALL' | 'WARNING' | 'ERROR';

/**
 * Read a run's log from the start, then read on whenever the server announces new lines (SSE `run.log`).
 *
 * There is no timer: while the run is active, each announcement (and each reconnect of the event stream)
 * reads the lines after the cursor. A failed read is retried on the next announcement.
 *
 * @param load Reads one page after a cursor (empty for the start).
 * @param active Whether the run can still write lines; announcements are ignored once it is false.
 * @param resetKey Changing it (another step, target or run) starts over from the first line.
 * @param runId Run whose announcements trigger reads.
 * @returns Lines so far, the last read error and whether the first read is still in progress.
 */
export function useRunLog(load: (after: string, limit: number, signal: AbortSignal) => Promise<RunLogPage>, active: boolean, resetKey: string, runId: string) {
  const [lines, setLines] = useState<RunLogEntry[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const cursor = useRef('');
  const loadRef = useRef(load);
  loadRef.current = load;
  // Reset synchronously on key change so lines of the previous selection never mix with the new one.
  const [key, setKey] = useState(resetKey);
  if (key !== resetKey) { setKey(resetKey); setLines([]); setError(null); setLoading(true); cursor.current = ''; }

  useEffect(() => {
    const controller = new AbortController();
    let reading = false, again = false;
    /** Read every page after the cursor; an announcement during a read schedules one more pass. */
    const read = async () => {
      if (reading) { again = true; return; }
      reading = true;
      try {
        for (;;) {
          const page = await loadRef.current(cursor.current, PAGE_SIZE, controller.signal);
          if (controller.signal.aborted) return;
          if (!page || !Array.isArray(page.items)) throw new Error('The log response is not a page of lines.');
          cursor.current = page.next || cursor.current;
          if (page.items.length) setLines(current => [...current, ...page.items].slice(-MAX_LINES));
          setError(null);
          if (page.items.length < PAGE_SIZE) break;
        }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure);
      } finally {
        reading = false;
        if (!controller.signal.aborted) setLoading(false);
      }
      if (again && !controller.signal.aborted) { again = false; void read(); }
    };
    void read();
    const unsubscribe = active ? onRunLog(runId, () => { void read(); }) : () => {};
    return () => { controller.abort(); unsubscribe(); };
  }, [key, active, runId]);
  return { lines, error, loading };
}

/** Short wall-clock time of a line. */
function clock(at: string): string {
  const value = new Date(at);
  return Number.isNaN(value.getTime()) ? at : value.toLocaleTimeString('en-GB', { hour12: false });
}

/** Compact one-line rendering of the extra fields, without the target already shown. */
function fieldsText(fields: RunLogEntry['fields']): string {
  if (!fields) return '';
  return Object.entries(fields).filter(([key, value]) => key !== 'target_id' && value !== null && value !== undefined)
    .map(([key, value]) => `${key}=${typeof value === 'object' ? JSON.stringify(value) : String(value)}`).join(' ');
}

/** True for WARNING and above. */
function atLeast(line: RunLogEntry, level: LevelFilter): boolean {
  if (level === 'ALL') return true;
  if (level === 'WARNING') return line.level !== 'INFO' && line.level !== 'DEBUG';
  return line.level === 'ERROR' || line.level === 'CRITICAL';
}

/**
 * Terminal-style log view: follows the bottom while new lines arrive, unless the reader scrolled up.
 *
 * @param lines Lines in write order.
 * @param showScope Show the step/attempt or target of each line (for a view that mixes several).
 */
export function LogLines({ lines, showScope = false }: { lines: RunLogEntry[]; showScope?: boolean }) {
  const box = useRef<HTMLOListElement>(null);
  const pinned = useRef(true);
  useLayoutEffect(() => {
    const element = box.current;
    if (element && pinned.current) element.scrollTop = element.scrollHeight;
  }, [lines]);
  return <ol className="log-lines" ref={box} aria-live="polite" onScroll={event => {
    const element = event.currentTarget;
    pinned.current = element.scrollHeight - element.scrollTop - element.clientHeight < 24;
  }}>
    {lines.map(line => <li key={line.id} className={`log-line level-${line.level.toLowerCase()}`}>
      <time dateTime={line.at}>{clock(line.at)}</time>
      <span className="log-level">{line.level}</span>
      {showScope && (line.step || line.target) && <span className="log-scope">{line.target ?? `${line.step}${line.attempt && line.attempt > 1 ? ` #${line.attempt}` : ''}`}</span>}
      <span className="log-message">{line.message}{fieldsText(line.fields) && <span className="log-fields"> {fieldsText(line.fields)}</span>}</span>
      {line.exception && <details className="log-exception"><summary>Stack trace</summary><pre>{line.exception}</pre></details>}
    </li>)}
  </ol>;
}

/**
 * Panel with a level filter around `LogLines`.
 *
 * @param title Panel title.
 * @param lines Lines to show.
 * @param error Last read error, shown above the lines.
 * @param loading Whether the first read is still running.
 * @param active Whether the run is still writing lines.
 * @param showScope Show each line's step or target.
 */
export function RunLogPanel({ title, lines, error, loading, active, showScope = false }: { title: string; lines: RunLogEntry[]; error: unknown; loading: boolean; active: boolean; showScope?: boolean }) {
  const t = useT();
  const [level, setLevel] = useState<LevelFilter>('ALL');
  const shown = lines.filter(line => atLeast(line, level));
  const errors = lines.filter(line => line.level === 'ERROR' || line.level === 'CRITICAL').length;
  const status = active ? <span className="log-status"><LoaderCircle size={14} className="spin"/>{t('Following')}</span>
    : errors ? <span className="log-status error"><CircleAlert size={14}/>{t(errors > 1 ? '{count} errors' : '{count} error', { count: errors })}</span>
      : <span className="log-status"><CircleCheck size={14}/>{t('Finished')}</span>;
  return <Panel title={title} description="INFO and above, kept for 14 days. Lines older than the 5,000-line limit of a run are dropped except warnings and errors."
    action={<div className="log-toolbar">{status}<label className="log-filter">{t('Show')}<select value={level} onChange={event => setLevel(event.target.value as LevelFilter)}>
      <option value="ALL">{t('All lines')}</option><option value="WARNING">{t('Warnings and errors')}</option><option value="ERROR">{t('Errors only')}</option>
    </select></label></div>}>
    <ErrorBox error={error}/>
    {shown.length ? <LogLines lines={shown} showScope={showScope}/>
      : loading ? <p className="muted">{t('Loading log…')}</p>
        : <Empty title={lines.length ? 'No lines at this level' : 'No log lines yet'} description={lines.length ? 'Choose “All lines” to see informational lines.' : active ? 'Lines appear as the worker reports them.' : 'This run stored no log lines (runs before v0.5 have none).'}/>}
  </Panel>;
}

/** A collapsible section of a log view, such as one attempt or one step. */
export interface LogGroup { key: string; title: string }

/** Plain-text form of one line, for copy, download and search. */
export function lineText(line: RunLogEntry): string {
  const fields = fieldsText(line.fields);
  return `${line.at} ${line.level} ${line.message}${fields ? ` ${fields}` : ''}`;
}

/** Wrap case-insensitive matches of `query` in <mark>; returns the text unchanged without a query. */
function highlight(text: string, query: string): ReactNode {
  if (!query) return text;
  const lower = text.toLowerCase(), needle = query.toLowerCase(), parts: ReactNode[] = [];
  let from = 0;
  for (let at = lower.indexOf(needle); at >= 0; at = lower.indexOf(needle, from)) {
    if (at > from) parts.push(text.slice(from, at));
    parts.push(<mark key={at}>{text.slice(at, at + needle.length)}</mark>);
    from = at + needle.length;
  }
  parts.push(text.slice(from));
  return parts;
}

/**
 * Full-height terminal log of a run, step or attempt, in the style of a CI job log.
 *
 * Lines keep their number in the whole log while filtered, so a number can be quoted; groups
 * (attempts or steps) collapse independently. The view follows the bottom unless the reader scrolled up.
 *
 * @param lines Lines in write order.
 * @param error Last read error, shown above the lines.
 * @param loading Whether the first read is still running.
 * @param active Whether the run is still writing lines.
 * @param groupOf Section a line belongs to; omit for one flat list.
 * @param fileName Name of the downloaded `.log` file, without extension.
 * @param emptyText What to say when nothing was logged.
 */
export function LogViewer({ lines, error, loading, active, groupOf, fileName, emptyText }: {
  lines: RunLogEntry[]; error: unknown; loading: boolean; active: boolean; groupOf?: (line: RunLogEntry) => LogGroup | null; fileName: string; emptyText?: string;
}) {
  const t = useT();
  const [level, setLevel] = useState<LevelFilter>('ALL');
  const [query, setQuery] = useState('');
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set());
  const [copied, setCopied] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const needle = query.trim();
  const matches = (line: RunLogEntry) => atLeast(line, level) && (!needle || lineText(line).toLowerCase().includes(needle.toLowerCase()));
  const shown = lines.filter(matches);
  const errors = lines.filter(line => line.level === 'ERROR' || line.level === 'CRITICAL').length;
  useLayoutEffect(() => {
    const element = box.current;
    if (element && pinned.current) element.scrollTop = element.scrollHeight;
  }, [lines, level, needle, closed]);

  const rows: ReactNode[] = [];
  let group: LogGroup | null = null;
  lines.forEach((line, index) => {
    const next = groupOf?.(line) ?? null;
    if (next && next.key !== group?.key) {
      group = next;
      const key = next.key, isClosed = closed.has(key), count = lines.filter(l => groupOf?.(l)?.key === key && matches(l)).length;
      rows.push(<button type="button" key={`group-${key}`} className={`log-group ${isClosed ? 'closed' : ''}`} aria-expanded={!isClosed}
        onClick={() => setClosed(current => { const copy = new Set(current); if (copy.has(key)) copy.delete(key); else copy.add(key); return copy; })}>
        <ChevronDown size={14}/>{next.title}<span>{t(count === 1 ? '{count} line' : '{count} lines', { count })}</span></button>);
    }
    if ((group && closed.has(group.key)) || !matches(line)) return;
    const fields = fieldsText(line.fields);
    rows.push(<div key={line.id} className={`log-row level-${line.level.toLowerCase()}`}>
      <span className="log-no">{index + 1}</span>
      <time dateTime={line.at}>{clock(line.at)}</time>
      <span className="log-level">{line.level}</span>
      <span className="log-message">{highlight(line.message, needle)}{fields && <span className="log-fields"> {highlight(fields, needle)}</span>}
        {line.exception && <details className="log-exception"><summary>{t('Stack trace')}</summary><pre>{line.exception}</pre></details>}</span>
    </div>);
  });

  /** Copy the visible lines as plain text. */
  async function copy() {
    try { await navigator.clipboard.writeText(shown.map(lineText).join('\n')); setCopied(true); setTimeout(() => setCopied(false), 1500); }
    catch (failure) { console.warn('copy log failed', failure); }
  }
  /** Download every loaded line, unfiltered, as a text file. */
  function download() {
    const url = URL.createObjectURL(new Blob([lines.map(line => `${lineText(line)}${line.exception ? `\n${line.exception}` : ''}`).join('\n')], { type: 'text/plain' }));
    const link = document.createElement('a');
    link.href = url; link.download = `${fileName}.log`; link.click();
    URL.revokeObjectURL(url);
  }

  const status = active ? <span className="log-status"><LoaderCircle size={14} className="spin"/>{t('Following')}</span>
    : errors ? <span className="log-status error"><CircleAlert size={14}/>{t(errors > 1 ? '{count} errors' : '{count} error', { count: errors })}</span>
      : lines.length ? <span className="log-status"><CircleCheck size={14}/>{t('Finished')}</span> : null;
  return <div className="log-viewer">
    <div className="log-bar">
      <label className="log-search"><Search size={14}/><input type="search" aria-label={t('Search log')} placeholder={t('Search log')} value={query} onChange={event => setQuery(event.target.value)}/></label>
      <label className="log-filter">{t('Show')}<select value={level} onChange={event => setLevel(event.target.value as LevelFilter)}>
        <option value="ALL">{t('All lines')}</option><option value="WARNING">{t('Warnings and errors')}</option><option value="ERROR">{t('Errors only')}</option>
      </select></label>
      {needle && <span className="log-count">{t(shown.length === 1 ? '{count} match' : '{count} matches', { count: shown.length })}</span>}
      <span className="log-spacer"/>
      {status}
      <button type="button" className="log-tool" onClick={() => { void copy(); }} disabled={!shown.length}><Copy size={14}/>{t(copied ? 'Copied' : 'Copy')}</button>
      <button type="button" className="log-tool" onClick={download} disabled={!lines.length}><Download size={14}/>{t('Download')}</button>
    </div>
    {Boolean(error) && <div className="log-error"><ErrorBox error={error}/></div>}
    <div className="log-body" ref={box} aria-live="polite" onScroll={event => {
      const element = event.currentTarget;
      pinned.current = element.scrollHeight - element.scrollTop - element.clientHeight < 24;
    }}>
      {shown.length || (lines.length && rows.length) ? rows
        : <p className="log-empty">{t(loading ? 'Loading log…' : lines.length ? 'No lines match the filter.' : emptyText ?? (active ? 'Lines appear as the worker reports them.' : 'No log lines were stored (runs before v0.5 have none).'))}</p>}
    </div>
  </div>;
}

/** Outcome of one scraper target, derived from its log lines. */
export interface TargetProgress { target: string; status: 'DONE' | 'FAILED' | 'RUNNING'; code: string | null; lines: number }

/** Log messages that end a target as failed; other warnings with a code (a missing video, partial details) do not. */
const TARGET_FAILURES = new Set(['target_failed', 'target_timed_out', 'feed_failed', 'publisher_failed']);

/**
 * Group scraper log lines by target. A target's outcome comes from its terminal lines, the last one winning:
 * `target_completed` or `feed_published` mark it done (a retried target that failed first and then completed
 * is done), a failure message or an ERROR line with a code marks it failed. A WARNING with a code only
 * records that code, so a completed target can show `Done · DETAILS_INCOMPLETE`.
 *
 * @param lines Scraper run lines in write order.
 * @returns Targets in the order they first appeared.
 */
export function targetProgress(lines: RunLogEntry[]): TargetProgress[] {
  const byTarget = new Map<string, TargetProgress>();
  for (const line of lines) {
    const target = line.target ?? (typeof line.fields?.target_id === 'string' ? line.fields.target_id : null);
    if (!target) continue;
    const entry = byTarget.get(target) ?? { target, status: 'RUNNING' as TargetProgress['status'], code: null, lines: 0 };
    entry.lines += 1;
    const code = typeof line.fields?.error_code === 'string' ? line.fields.error_code : null;
    if (code && line.level !== 'INFO' && line.level !== 'DEBUG') entry.code = code;
    if (TARGET_FAILURES.has(line.message) || ((line.level === 'ERROR' || line.level === 'CRITICAL') && code)) entry.status = 'FAILED';
    else if (line.message === 'target_completed' || line.message === 'feed_published') entry.status = 'DONE';
    byTarget.set(target, entry);
  }
  return [...byTarget.values()];
}
