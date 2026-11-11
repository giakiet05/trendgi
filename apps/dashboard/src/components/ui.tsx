import * as Dialog from '@radix-ui/react-dialog';
import { AlertCircle, ArrowDownRight, ArrowUpRight, Check, ChevronLeft, ChevronRight, Database, FlaskConical, LoaderCircle, Rss, X } from 'lucide-react';
import { Link } from 'react-router';
import { cloneElement, isValidElement, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react';
import type { UseQueryResult } from '@tanstack/react-query';
import { ApiError } from '../data/client';
import { sourceNames, type PageMeta, type Source } from '../data/contracts';
import { number } from '../lib/format';

export const statusNames: Record<string, string> = { RISING: 'Rising', PEAKED: 'Peaked', FALLING: 'Falling', CANDIDATE: 'Candidate', ENDED: 'Ended', DISMISSED: 'Dismissed', ARCHIVED: 'Archived', INSUFFICIENT_DATA: 'Insufficient data', LOW_POTENTIAL: 'Low potential', STABLE_TOPIC: 'Stable', POTENTIAL_TOPIC: 'Potential topic', PAUSE_REQUESTED: 'Pausing', PAUSED: 'Paused', RESUME_REQUESTED: 'Resuming', CANCEL_REQUESTED: 'Cancelling', CANCELLED: 'Cancelled', QUEUED: 'Queued', RUNNING: 'Running', COMPLETED: 'Completed', FAILED: 'Failed', UNKNOWN: 'Unknown', HEALTHY: 'Healthy', DEGRADED: 'Degraded', DOWN: 'Down', READY: 'Ready', NOT_READY: 'Not ready', UNREACHABLE: 'Unreachable', LOW: 'Low', MEDIUM: 'Medium', HIGH: 'High', TRUE: 'Sufficient data', FALSE: 'Insufficient', INCREASING: 'Rising', STABLE: 'Stable', USER: 'User', TOPIC: 'Topic' };

const errorMessages:Record<string,string>={SCRAPER_CONTROL_CONFLICT:'The run state or control revision changed. Review its refreshed status before trying again.',DATABASE_UNAVAILABLE:'MongoDB is unavailable. Try again when the backend is ready.',BACKEND_UNAVAILABLE:'Could not reach the backend through the dashboard proxy.',SCRAPER_UNAVAILABLE:'The scraper has not confirmed this command. Check the same command again to avoid duplicate runs.',SCRAPER_DISABLED:'This scraper is disabled. Enable its configuration before running it.',SCRAPER_RUN_ALREADY_ACTIVE:'This source already has a queued or active run.',NO_ACTIVE_TARGETS:'There are no active seeds or keywords to collect.',DUPLICATE_SEED_CHANNEL:'This seed already exists for the source. Edit or enable the existing record.',DUPLICATE_KEYWORD:'This keyword already exists after normalization.',CONFIG_REVISION_CONFLICT:'The server configuration changed. Your draft is preserved for comparison.',SCRAPER_RUN_NOT_FOUND:'This run was not found in the selected data source.',SCRAPER_NOT_FOUND:'This source is unconfigured or does not exist.',VALIDATION_FAILED:'Check the values in this form.',SOURCE_CAPABILITY_UNSUPPORTED:'This source does not support this operation.',IDEMPOTENCY_KEY_REUSED:'This key has already been used for a different command.'};

/** Render a semantically colored state, preserving unknown status strings. */
export function Badge({ value, children }: { value?: string | null; children?: ReactNode }) {
  const tone = ['RISING','POTENTIAL_TOPIC','COMPLETED','HEALTHY','READY','LOW','TRUE','INCREASING'].includes(value || '') ? 'green' : ['FAILED','DOWN','HIGH','UNREACHABLE'].includes(value || '') ? 'red' : ['CANDIDATE','QUEUED','RUNNING','DEGRADED','MEDIUM','NOT_READY','PEAKED'].includes(value || '') ? 'amber' : 'neutral';
  return <span className={`badge ${tone}`}><span className="badge-dot" />{children || (value ? statusNames[value] || value : 'Not available')}</span>;
}

/** Keep synthetic and live data sources visible at the section level. */
export function DataBadge({ live = false }: { live?: boolean }) { return <span className={`data-badge ${live ? 'live' : ''}`}>{live ? <Database size={12}/> : <FlaskConical size={12}/>} {live ? 'Live API' : 'Demo data'}</span>; }

/** Render a consistent source mark without relying on color alone. */
export function SourceBadge({ source }: { source: Source }) { return <span className="source-badge"><span className={`source-mark ${source}`} aria-hidden="true">{source === 'news' ? <Rss size={16}/> : <img src={`/platforms/${source}.svg`} alt="" width="16" height="16"/>}</span>{sourceNames[source]}</span>; }

/** Provide keyboard-accessible button variants with explicit busy state. */
export function Button({ children, variant = 'primary', busy = false, className = '', disabled, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost' | 'danger'; busy?: boolean }) {
  return <button type="button" {...props} disabled={disabled || busy} aria-busy={busy || undefined} className={`button ${variant} ${className}`}>{busy && <LoaderCircle size={15} className="spin"/>}{children}</button>;
}

/** Link a label and hint directly to the nested native form control. */
export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  const generated=useId(),control=isValidElement<{id?:string;'aria-describedby'?:string}>(children)?children:null,id=control?.props.id||generated;
  return <div className="field"><label htmlFor={id}>{label}</label>{control?cloneElement(control,{id,'aria-describedby':hint?`${id}-hint`:control.props['aria-describedby']}):children}{hint&&<small id={`${id}-hint`}>{hint}</small>}</div>;
}

/** Display a checkbox as a compact explicit boolean control. */
export function CheckField({ label, value, onChange, disabled }: { label: string; value: boolean; onChange: (value: boolean) => void; disabled?: boolean }) { return <label className="check-field"><input type="checkbox" checked={value} disabled={disabled} onChange={event => onChange(event.target.checked)}/><span>{label}</span></label>; }

/** Display safe field errors and correlation IDs from either data provider. */
export function ErrorBox({ error, retry, message }: { error: unknown; retry?: () => void; message?: string }) {
  if (!error) return null;
  const api = error instanceof ApiError ? error : undefined;
  return <div className="notice error" role="alert"><AlertCircle size={18}/><div><strong>{api?.code === 'CONFIG_REVISION_CONFLICT' ? 'Configuration changed' : 'Request failed'}</strong><p>{message || (api&&errorMessages[api.code] ? errorMessages[api.code] : error instanceof Error ? error.message : 'An error occurred. Try again.')}</p>{api?.details?.map((detail, index) => <p key={index}><code>{detail.field}</code>: {detail.message}</p>)}{api?.requestId && <small>Request ID: {api.requestId}</small>}{api && <small className="block">{api.code}</small>}{retry && <Button variant="secondary" onClick={retry}>Try again</Button>}</div></div>;
}

/** Render contextual information, including demo and scheduler boundaries. */
export function Notice({ children, success = false }: { children: ReactNode; success?: boolean }) { return <div className={`notice ${success ? 'success' : ''}`} role={success ? 'status' : undefined}>{success ? <Check size={17}/> : <AlertCircle size={17}/>}<div>{children}</div></div>; }

/** Bound a query view so failures never render empty or fabricated success data. */
export function QueryState({ query, children }: { query: Pick<UseQueryResult<unknown>, 'isPending' | 'error' | 'refetch'>; children: ReactNode }) {
  if (query.isPending) return <div className="loading" role="status"><LoaderCircle className="spin" size={22}/>Loading data…</div>;
  if (query.error) return <ErrorBox error={query.error} retry={() => { void query.refetch(); }}/>;
  return <>{children}</>;
}

/** Render an honest empty state with an optional working next action. */
export function Empty({ title = 'Not available', description = 'Try changing the filters or check again later.', action }: { title?: string; description?: string; action?: ReactNode }) { return <div className="empty"><Database size={28}/><h3>{title}</h3><p>{description}</p>{action}</div>; }

/** Frame section content with a concise heading and optional action. */
export function Panel({ title, description, action, children, className = '' }: { title?: string; description?: string; action?: ReactNode; children: ReactNode; className?: string }) { return <section className={`panel ${className}`}>{title && <div className="panel-heading"><div><h2>{title}</h2>{description && <p>{description}</p>}</div>{action}</div>}{children}</section>; }

/** Render a page heading without duplicating navigation context. */
export function PageHeading({ title, description, action, live = false }: { title: string; description: string; action?: ReactNode; live?: boolean }) { return <div className="page-heading"><div><div className="heading-line"><h1>{title}</h1><DataBadge live={live}/></div><p>{description}</p></div><div className="page-actions">{action}</div></div>; }

/** Display a scoped statistic; differences are shown only if explicitly supplied. */
export function Stat({ label, value, detail, change }: { label: string; value: ReactNode; detail: string; change?: string }) { return <div className="stat"><span className="stat-label">{label}</span><div className="stat-value">{value}</div><div className="stat-detail">{change && <span className="stat-change">{change.startsWith('-') ? <ArrowDownRight size={14}/> : <ArrowUpRight size={14}/>} {change}</span>}{detail}</div></div>; }

/** Paginate against the reported total, including an empty out-of-range page. */
export function Pagination({ page, onPage }: { page: PageMeta; onPage: (number: number) => void }) { return <div className="pagination"><span>{number(page.total_items)} records · Page {page.number}/{Math.max(1, page.total_pages)}</span><div><Button variant="secondary" aria-label="Previous page" disabled={page.number <= 1} onClick={() => onPage(page.number - 1)}><ChevronLeft size={16}/>Previous</Button><Button variant="secondary" aria-label="Next page" disabled={page.number >= page.total_pages} onClick={() => onPage(page.number + 1)}>Next<ChevronRight size={16}/></Button></div></div>; }

/** Construct a deterministic page projection for analytical demo collections. */
export function pageMeta(total: number, page: number, size = 8): PageMeta { return { number: page, size, total_items: total, total_pages: Math.ceil(total/size) }; }

/** Manage focus, dismissal, and labelling through Radix's accessible dialog. */
export function Modal({ open, onOpenChange, title, description, children }: { open: boolean; onOpenChange: (open: boolean) => void; title: string; description: string; children: ReactNode }) {
  const returnFocus=useRef<HTMLElement|null>(null);
  return <Dialog.Root open={open} onOpenChange={onOpenChange}><Dialog.Portal><Dialog.Overlay className="dialog-overlay"/><Dialog.Content className="dialog-content" onOpenAutoFocus={()=>{returnFocus.current=document.activeElement instanceof HTMLElement?document.activeElement:null;}} onCloseAutoFocus={event=>{event.preventDefault();if(returnFocus.current?.isConnected)returnFocus.current.focus();}}><div className="dialog-heading"><div><Dialog.Title>{title}</Dialog.Title><Dialog.Description>{description}</Dialog.Description></div><Dialog.Close asChild><Button variant="ghost" aria-label="Close"><X size={20}/></Button></Dialog.Close></div>{children}</Dialog.Content></Dialog.Portal></Dialog.Root>;
}

/** Return an in-app detail breadcrumb with native link semantics. */
export function BackLink({ to, children }: { to: string; children: ReactNode }) { return <Link to={to} className="back-link"><ChevronLeft size={15}/>{children}</Link>; }
