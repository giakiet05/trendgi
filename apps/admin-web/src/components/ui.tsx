import * as Dialog from '@radix-ui/react-dialog';
import { AlertCircle, ArrowDownRight, ArrowUpRight, Ban, Check, ChevronLeft, ChevronRight, CircleCheck, CircleHelp, CircleX, Clock, Database, FlaskConical, Info, LoaderCircle, PauseCircle, Rss, Sprout, TriangleAlert, X } from 'lucide-react';
import { Link } from 'react-router';
import { cloneElement, Fragment, isValidElement, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react';
import type { UseQueryResult } from '@tanstack/react-query';
import { ApiError } from '../data/client';
import { sourceNames, type PageMeta, type Source } from '../data/contracts';
import { ago, date, number } from '../lib/format';
import { usePreferences } from '../app/context';
import { useT } from '../lib/i18n';

export const statusNames: Record<string, string> = { HELD: 'Not merged', POSITIVE: 'Positive', NEUTRAL: 'Neutral', NEGATIVE: 'Negative', CREATED: 'New topic', JOINED: 'Joined a topic', DROPPED: 'Dropped', CONFIRMED: 'Confirmed', FALSE_ALARM: 'False alarm', HIDDEN: 'Hidden', EMERGING: 'Emerging', RISING: 'Rising', KEPT: 'Kept', REMOVED: 'Taken down', MERGED: 'Merged', DIFFERENT: 'Different stories', UNSURE: 'Not sure', FALLING: 'Falling', ENDED: 'Ended', DISMISSED: 'Dismissed', ARCHIVED: 'Archived', PAUSE_REQUESTED: 'Pausing', PAUSED: 'Paused', RESUME_REQUESTED: 'Resuming', CANCEL_REQUESTED: 'Cancelling', CANCELLED: 'Cancelled', QUEUED: 'Queued', RUNNING: 'Running', COMPLETED: 'Completed', FAILED: 'Failed', UNKNOWN: 'Unknown', HEALTHY: 'Healthy', DEGRADED: 'Degraded', DOWN: 'Down', READY: 'Ready', NOT_READY: 'Not ready', UNREACHABLE: 'Unreachable', LOW: 'Low', MEDIUM: 'Medium', HIGH: 'High', RIDE: 'Should ride', CAUTIOUS: 'Cautious', AVOID: 'Avoid', MONITOR: 'Monitor', WATCH: 'Watch closely', INTERVENE: 'Intervene', USER: 'User', TOPIC: 'Topic', PENDING: 'Pending', APPROVED: 'Approved', REJECTED: 'Rejected', EXPIRED: 'Expired', SUCCEEDED: 'Succeeded', SKIPPED: 'Skipped', ACTIVE: 'Active' };

const errorMessages:Record<string,string>={BACKUP_UNAVAILABLE:'The backup worker or Google Drive did not answer. Check the backup worker container and its rclone configuration.',BACKUP_RUN_ACTIVE:'Another backup or restore run is active. Wait for it to finish or cancel it.',SCRAPER_CONTROL_CONFLICT:'The run state or control revision changed. Review its refreshed status before trying again.',DATABASE_UNAVAILABLE:'MongoDB is unavailable. Try again when the backend is ready.',BACKEND_UNAVAILABLE:'Could not reach the backend through the dashboard proxy.',SCRAPER_UNAVAILABLE:'The scraper has not confirmed this command. Check the same command again to avoid duplicate runs.',SCRAPER_DISABLED:'This scraper is disabled. Enable its configuration before running it.',SCRAPER_RUN_ALREADY_ACTIVE:'This source already has a queued or active run.',NO_ACTIVE_TARGETS:'There are no active seeds or keywords to collect.',DUPLICATE_SEED_CHANNEL:'This seed already exists for the source. Edit or enable the existing record.',DUPLICATE_KEYWORD:'This keyword already exists after normalization.',CONFIG_REVISION_CONFLICT:'The server configuration changed. Your draft is preserved for comparison.',SCRAPER_RUN_NOT_FOUND:'This run was not found in the selected data source.',SCRAPER_NOT_FOUND:'This source is unconfigured or does not exist.',VALIDATION_FAILED:'Check the values in this form.',SOURCE_CAPABILITY_UNSUPPORTED:'This source does not support this operation.',IDEMPOTENCY_KEY_REUSED:'This key has already been used for a different command.',KEYWORD_PROPOSAL_CONFLICT:'This proposal was already decided or changed. The list has been refreshed.',KEYWORD_PROPOSAL_NOT_FOUND:'This proposal no longer exists.',KEYWORD_CAP_REACHED:'The limit of active topic keywords is reached. Disable a keyword or raise the limit in the expiry policy.',TOPIC_EVENT_NOT_FOUND:'The topic no longer has this development. Reload the page to see the current ones.',TOPIC_NOT_FOUND:'This topic no longer exists in the database.'};

export type Tone = 'green' | 'amber' | 'red' | 'blue' | 'neutral';

/** Color family of a status value; unknown values stay neutral. */
export function toneOf(value: string | null | undefined): Tone {
  const v = value || '';
  if (['RUNNING', 'RESUME_REQUESTED', 'CREATED', 'EMERGING', 'MERGED'].includes(v)) return 'blue';
  if (['RISING', 'COMPLETED', 'HEALTHY', 'READY', 'LOW', 'POSITIVE', 'JOINED', 'RIDE', 'MONITOR', 'APPROVED', 'CONFIRMED', 'SUCCEEDED', 'ACTIVE', 'KEPT'].includes(v)) return 'green';
  if (['FAILED', 'DOWN', 'HIGH', 'NEGATIVE', 'UNREACHABLE', 'AVOID', 'INTERVENE', 'REJECTED', 'DROPPED', 'FALSE_ALARM', 'REMOVED'].includes(v)) return 'red';
  if (['FALLING', 'PENDING', 'QUEUED', 'DEGRADED', 'MEDIUM', 'NOT_READY', 'PAUSE_REQUESTED', 'PAUSED', 'CANCEL_REQUESTED', 'CAUTIOUS', 'WATCH'].includes(v)) return 'amber';
  return 'neutral';
}

/**
 * Zigzag arrow of a rising or falling trend. Steeper than Lucide's trending arrows, which look like a flat line at
 * badge size; same shape as the public site.
 *
 * @param up true for rising, false for falling.
 */
function ZigzagArrow({ up = false }: { up?: boolean }) {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={up ? 'M15 4h7v7' : 'M15 20h7v-7'}/><path d={up ? 'M22 4l-8 11-5-5-7 10' : 'M22 20l-8-11-5 5L2 4'}/>
  </svg>;
}

/** Icon of a status: specific ones for movement and run control, otherwise one per tone. */
function statusIcon(value: string | null | undefined, tone: Tone): ReactNode {
  const specific: Record<string, ReactNode> = {
    RUNNING: <LoaderCircle size={12} className="spin"/>, RESUME_REQUESTED: <LoaderCircle size={12} className="spin"/>, QUEUED: <Clock size={12}/>,
    PAUSED: <PauseCircle size={12}/>, PAUSE_REQUESTED: <PauseCircle size={12}/>, CANCELLED: <Ban size={12}/>, CANCEL_REQUESTED: <Ban size={12}/>,
    EMERGING: <Sprout size={12}/>, RISING: <ZigzagArrow up/>, FALLING: <ZigzagArrow/>, UNKNOWN: <CircleHelp size={12}/>,
  };
  if (value && specific[value]) return specific[value];
  return { green: <CircleCheck size={12}/>, amber: <TriangleAlert size={12}/>, red: <CircleX size={12}/>, blue: <CircleCheck size={12}/>, neutral: null }[tone];
}

/** Render a status as icon plus label, so color is never the only carrier; unknown strings are preserved. */
export function Badge({ value, children }: { value?: string | null; children?: ReactNode }) {
  const tone = toneOf(value), t = useT();
  return <span className={`badge ${tone}`}>{statusIcon(value, tone)}{children || (value ? t(statusNames[value] || value) : t('Not available'))}</span>;
}

/** Render a sentiment or risk level as plain coloured words; badges are kept for states that change. @param value Level code, or null for a dash. */
export function LevelText({ value }: { value: string | null | undefined }) {
  const t = useT();
  return value ? <span className={`level-text ${toneOf(value)}`}>{t(statusNames[value] || value)}</span> : <span className="muted">—</span>;
}

/** Relative time ("2 h ago", or "in 5 min" for a future instant) with the absolute UTC+7 timestamp on hover and for assistive technology. */
export function Time({ value, empty = '—' }: { value: string | null | undefined; empty?: string }) {
  const t = useT();
  if (!value || Number.isNaN(Date.parse(value))) return <span className="muted">{t(empty)}</span>;
  const rel = ago(value), minutesAhead = Math.round((Date.parse(value) - Date.now()) / 60_000);
  const localized = minutesAhead >= 1440 ? date(value)
    : minutesAhead >= 60 ? t('in {n} h', { n: Math.floor(minutesAhead / 60) })
    : minutesAhead >= 1 ? t('in {n} min', { n: minutesAhead })
    : rel === 'just now' ? t('just now')
    : rel.endsWith(' min ago') ? t('{n} min ago', { n: rel.replace(' min ago', '') })
    : rel.endsWith(' h ago') ? t('{n} h ago', { n: rel.replace(' h ago', '') })
    : / days? ago$/.test(rel) ? t('{n} days ago', { n: rel.replace(/ days? ago$/, '') })
    : rel;
  return <time dateTime={value} title={date(value)} aria-label={date(value)}>{localized}</time>;
}

/** Keep synthetic and live data sources visible at the section level. */
export function DataBadge({ live = false }: { live?: boolean }) {
  const t = useT();
  return <span className={`data-badge ${live ? 'live' : ''}`}>{live ? <Database size={12}/> : <FlaskConical size={12}/>} {t(live ? 'Live API' : 'Demo data')}</span>;
}

/** Render a consistent source mark without relying on color alone. */
export function SourceBadge({ source }: { source: Source }) { return <span className="source-badge"><span className={`source-mark ${source}`} aria-hidden="true">{source === 'news' ? <Rss size={16}/> : <img src={`/platforms/${source}.svg`} alt="" width="16" height="16"/>}</span>{sourceNames[source]}</span>; }

/** Provide keyboard-accessible button variants with explicit busy state. */
export function Button({ children, variant = 'primary', busy = false, className = '', disabled, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost' | 'danger'; busy?: boolean }) {
  return <button type="button" {...props} disabled={disabled || busy} aria-busy={busy || undefined} className={`button ${variant} ${className}`}>{busy && <LoaderCircle size={15} className="spin"/>}{children}</button>;
}

/** Link a label and hint directly to the nested native form control. */
export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  const t = useT();
  const generated=useId(),control=isValidElement<{id?:string;'aria-describedby'?:string}>(children)?children:null,id=control?.props.id||generated;
  return <div className="field"><label htmlFor={id}>{t(label)}</label>{control?cloneElement(control,{id,'aria-describedby':hint?`${id}-hint`:control.props['aria-describedby']}):children}{hint&&<small id={`${id}-hint`}>{t(hint)}</small>}</div>;
}

/** Display a checkbox as a compact explicit boolean control. */
export function CheckField({ label, value, onChange, disabled }: { label: string; value: boolean; onChange: (value: boolean) => void; disabled?: boolean }) {
  const t = useT();
  return <label className="check-field"><input type="checkbox" checked={value} disabled={disabled} onChange={event => onChange(event.target.checked)}/><span>{t(label)}</span></label>;
}

/** Display safe field errors and correlation IDs from either data provider. */
export function ErrorBox({ error, retry, message }: { error: unknown; retry?: () => void; message?: string }) {
  const t = useT();
  if (!error) return null;
  const api = error instanceof ApiError ? error : undefined;
  return <div className="notice error" role="alert"><AlertCircle size={18}/><div><strong>{t(api?.code === 'CONFIG_REVISION_CONFLICT' ? 'Configuration changed' : 'Request failed')}</strong><p>{message ? t(message) : (api&&errorMessages[api.code] ? t(errorMessages[api.code]) : error instanceof Error ? t(error.message) : t('An error occurred. Try again.'))}</p>{api?.details?.map((detail, index) => <p key={index}><code>{detail.field}</code>: {detail.message}</p>)}{api?.requestId && <small>{t('Request ID')}: {api.requestId}</small>}{api && <small className="block">{api.code}</small>}{retry && <Button variant="secondary" onClick={retry}>{t('Try again')}</Button>}</div></div>;
}

/** Render contextual information, including demo and scheduler boundaries. */
export function Notice({ children, success = false }: { children: ReactNode; success?: boolean }) { return <div className={`notice ${success ? 'success' : ''}`} role={success ? 'status' : undefined}>{success ? <Check size={17}/> : <AlertCircle size={17}/>}<div>{children}</div></div>; }

/** Bound a query view so failures never render empty or fabricated success data. */
export function QueryState({ query, children }: { query: Pick<UseQueryResult<unknown>, 'isPending' | 'error' | 'refetch'>; children: ReactNode }) {
  const t = useT();
  if (query.isPending) return <div className="loading" role="status"><LoaderCircle className="spin" size={22}/>{t('Loading data…')}</div>;
  if (query.error) return <ErrorBox error={query.error} retry={() => { void query.refetch(); }}/>;
  return <>{children}</>;
}

/** Render an honest empty state with an optional working next action. */
export function Empty({ title = 'Not available', description = 'Try changing the filters or check again later.', action }: { title?: string; description?: string; action?: ReactNode }) {
  const t = useT();
  return <div className="empty"><Database size={28}/><h3>{t(title)}</h3><p>{t(description)}</p>{action}</div>;
}

/**
 * Lay short facts side by side, told apart by space and weight instead of punctuation; put the figure that matters in <strong>.
 * @param items Facts in reading order. Empty ones are left out, and so is a bare 0, so `count && text` is safe.
 */
export function Facts({ items }: { items: ReactNode[] }) {
  const shown = items.filter(Boolean);
  // The space keeps the facts apart for screen readers and when copied; the layout ignores it.
  return <span className="facts">{shown.map((item, index) => <Fragment key={index}>{index > 0 && ' '}<span>{item}</span></Fragment>)}</span>;
}

/** Frame section content with a concise heading and optional action. */
export function Panel({ title, description, action, children, className = '' }: { title?: string; description?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  const t = useT();
  return <section className={`panel ${className}`}>{title && <div className="panel-heading"><div><h2>{t(title)}</h2>{description && <p>{typeof description === 'string' ? t(description) : description}</p>}</div>{action}</div>}{children}</section>;
}

/** Render a page heading; live data is the normal case, so only synthetic demo data is flagged. */
export function PageHeading({ title, description, action }: { title: string; description: ReactNode; action?: ReactNode }) {
  const { mode } = usePreferences(), t = useT();
  return <div className="page-heading"><div><div className="heading-line"><h1>{t(title)}</h1>{mode === 'demo' && <DataBadge/>}</div><p>{typeof description === 'string' ? t(description) : description}</p></div><div className="page-actions">{action}</div></div>;
}

/**
 * Display one figure with its label.
 * @param detail Explanation shown as a tooltip on an info icon, keeping the card to label and value.
 * @param note Short visible context worth reading at a glance (e.g. the version a count refers to).
 * Missing values (`null` or the "Not available" placeholder) render as a small dash instead of large text.
 */
export function Stat({ label, value, detail, note, change, icon }: { label: string; value: ReactNode; detail?: string; note?: ReactNode; change?: string; icon?: ReactNode }) {
  const t = useT();
  const missing = value == null || value === 'Not available';
  const tip = detail ? t(detail) : undefined;
  return <div className="stat">
    <span className="stat-label">{icon}{t(label)}{tip && <span className="info-tip" title={tip} aria-label={tip} role="img"><Info size={13}/></span>}</span>
    <div className={`stat-value ${missing ? 'missing' : ''}`}>{missing ? '—' : typeof value === 'string' ? t(value) : value}</div>
    {(note || change) && <div className="stat-detail">{change && <span className="stat-change">{change.startsWith('-') ? <ArrowDownRight size={14}/> : <ArrowUpRight size={14}/>} {change}</span>}{typeof note === 'string' ? t(note) : note}</div>}
  </div>;
}

/** Paginate against the reported total, including an empty out-of-range page. */
export function Pagination({ page, onPage }: { page: PageMeta; onPage: (number: number) => void }) {
  const t = useT();
  return <div className="pagination"><Facts items={[<strong>{t('Page {page}/{total}', { page: page.number, total: Math.max(1, page.total_pages) })}</strong>, t('{count} records', { count: number(page.total_items) })]}/><div><Button variant="secondary" aria-label="Previous page" disabled={page.number <= 1} onClick={() => onPage(page.number - 1)}><ChevronLeft size={16}/>{t('Previous')}</Button><Button variant="secondary" aria-label="Next page" disabled={page.number >= page.total_pages} onClick={() => onPage(page.number + 1)}>{t('Next')}<ChevronRight size={16}/></Button></div></div>;
}

/** Rows per page of the client-side analytical lists. */
export const PAGE_SIZE = 10;

/** Construct a deterministic page projection for client-side analytical collections. */
export function pageMeta(total: number, page: number, size = PAGE_SIZE): PageMeta { return { number: page, size, total_items: total, total_pages: Math.ceil(total/size) }; }

/** Manage focus, dismissal, and labelling through Radix's accessible dialog. */
export function Modal({ open, onOpenChange, title, description, children }: { open: boolean; onOpenChange: (open: boolean) => void; title: string; description: string; children: ReactNode }) {
  const t = useT();
  const returnFocus=useRef<HTMLElement|null>(null);
  return <Dialog.Root open={open} onOpenChange={onOpenChange}><Dialog.Portal><Dialog.Overlay className="dialog-overlay"/><Dialog.Content className="dialog-content" onOpenAutoFocus={()=>{returnFocus.current=document.activeElement instanceof HTMLElement?document.activeElement:null;}} onCloseAutoFocus={event=>{event.preventDefault();if(returnFocus.current?.isConnected)returnFocus.current.focus();}}><div className="dialog-heading"><div><Dialog.Title>{t(title)}</Dialog.Title><Dialog.Description>{t(description)}</Dialog.Description></div><Dialog.Close asChild><Button variant="ghost" aria-label={t('Close')}><X size={20}/></Button></Dialog.Close></div>{children}</Dialog.Content></Dialog.Portal></Dialog.Root>;
}

/** Return an in-app detail breadcrumb with native link semantics. */
export function BackLink({ to, children }: { to: string; children: ReactNode }) {
  const t = useT();
  return <Link to={to} className="back-link"><ChevronLeft size={15}/>{typeof children === 'string' ? t(children) : children}</Link>;
}
