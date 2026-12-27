import { useQuery, useQueryClient, useMutation } from '@tanstack/react-query';
import { ArrowDown, ArrowUp, Download, ExternalLink, Pin } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { useSearchParams } from 'react-router';
import { useAuth } from '../../data/auth-api';
import { useActiveNamespace } from '../../data/analytics-api';
import { fetchPublicationFeedback, fetchPublicationRules, fetchPublicationTopic, fetchPublicationTopics, fetchPublicationTraffic, publicationExportUrl, savePublicationRules, updatePublicationFeedbackStatus, usePublicationAction, usePublicationLive,
  usePublicationSummary, type FeedbackCategory, type FeedbackStatus, type PublicationAction, type PublicationRow, type PublicationRules, type PublicationView } from '../../data/publication-api';
import { sources, type Source } from '../../data/contracts';
import { Badge, Button, CheckField, Empty, ErrorBox, Facts, Field, Modal, Notice, PageHeading, Panel, QueryState, SourceBadge, Stat, Time } from '../../components/ui';
import { number } from '../../lib/format';
import { domainLabel } from '../analytics/domains';
import { useT } from '../../lib/i18n';
import './public-site.css';

/** Default address of the public site when runtime config does not override it. */
export const PUBLIC_SITE_URL = 'https://trendgi.io.vn';

/** Runtime public site origin injected via container env `PUBLIC_SITE_URL` (falls back to PUBLIC_SITE_URL). */
export function publicSiteUrl(): string {
  const configured = typeof window !== 'undefined' ? window.__DASHBOARD_CONFIG__?.publicSiteUrl?.trim() : '';
  return (configured || PUBLIC_SITE_URL).replace(/\/+$/, '');
}

/** Tabs of the page: three topic tables, user feedback inbox, traffic stats, plus the rules form. */
type Tab = PublicationView | 'feedback' | 'traffic' | 'rules';
const tabs: readonly (readonly [Tab, string])[] = [['pending', 'Pending review'], ['live', 'On the site'], ['hidden', 'Hidden'], ['feedback', 'Feedback'], ['traffic', 'Traffic'], ['rules', 'Rules']];
const tabHints: Record<Tab, string> = {
  pending: 'Topics whose open trend is HIGH risk, and every Drama topic, stay off the public site until an admin approves them.',
  live: 'Exactly what visitors see in the public ranking, in display order. Pinned topics stay on top until unpinned.',
  hidden: 'Topics an admin kept off the public site. Restore hands them back to the publishing rules.',
  feedback: 'User feedback submitted from the public site Trend Gì. Mark items resolved or archived once handled.',
  traffic: 'Live active visitors and daily/monthly pageview counts on Trend Gì (bots and rapid F5 refreshes excluded).',
  rules: 'Only topics that became a trend are public: open trends are ranked, ended ones stay in the archive. Approved, hidden and pinned topics keep the admin decision.',
};

/** Readable text of a placement reason code from the server. */
export const reasonNames: Record<string, string> = {
  rules: 'Publishing rules', approved: 'Approved by admin', drama_review: 'Drama topic', high_risk_review: 'HIGH risk trend',
  high_risk_auto_hidden: 'HIGH risk, hidden by rules', hidden_by_admin: 'Hidden by admin', hidden_in_admin: 'Topic hidden in Topics',
  unanalyzed: 'Not analyzed yet', risk_unknown: 'Risk not graded yet', no_trend: 'Never became a trend', trend_ended: 'Trend ended',
};

/** Public URL of a topic page. */
export function publicTopicUrl(row: Pick<PublicationRow, 'slug' | 'short_id'>): string {
  return `${publicSiteUrl()}/chu-de/${row.slug}-${row.short_id}`;
}

/** Rank and its change since the previous evaluation. */
export function RankCell({ rank, previous }: { rank: number | null; previous: number | null }) {
  const t = useT();
  if (rank == null) return <span className="muted">—</span>;
  const delta = previous == null ? null : previous - rank;
  return <span className="rank-cell"><strong>#{rank}</strong>
    {delta == null ? <span className="rank-delta new">{t('New')}</span>
      : delta > 0 ? <span className="rank-delta up"><ArrowUp size={12} aria-hidden="true"/>{delta}</span>
        : delta < 0 ? <span className="rank-delta down"><ArrowDown size={12} aria-hidden="true"/>{-delta}</span>
          : <span className="rank-delta same">=</span>}
  </span>;
}

/** Sources a topic appears on, as source badges. */
function SourceList({ counts }: { counts: Record<string, number> }) {
  const present = sources.filter(source => (counts[source] ?? 0) > 0);
  return <span className="badge-row">{present.map(source => <SourceBadge key={source} source={source as Source}/>)}</span>;
}

/** Buttons that apply to a topic in its current state. */
function actionsFor(row: PublicationRow, view: PublicationView): PublicationAction[] {
  const pinned = row.publication?.pinned ?? false;
  if (view === 'pending') return ['hide', 'approve'];
  if (view === 'live') return [pinned ? 'unpin' : 'pin', 'hide'];
  return ['restore'];
}

const actionLabels: Record<PublicationAction, string> = { approve: 'Approve', hide: 'Hide', restore: 'Restore', pin: 'Pin', unpin: 'Unpin' };
const actionVariants: Record<PublicationAction, 'primary' | 'secondary' | 'danger'> = { approve: 'primary', hide: 'danger', restore: 'secondary', pin: 'secondary', unpin: 'secondary' };

/** Modal that asks why a topic is hidden; the reason is required and kept in the action history. */
export function HideModal({ name, busy, error, onConfirm, onClose }: { name: string; busy: boolean; error: unknown; onConfirm: (reason: string) => void; onClose: () => void }) {
  const t = useT();
  const [reason, setReason] = useState('');
  return <Modal open onOpenChange={open => { if (!open) onClose(); }} title="Hide from the public site" description={name}>
    <div className="form-grid">
      <Field label="Reason" hint="Required. Kept in the action history; never shown on the public site.">
        <textarea rows={3} maxLength={500} value={reason} onChange={event => setReason(event.target.value)}/>
      </Field>
    </div>
    {Boolean(error) && <ErrorBox error={error}/>}
    <div className="form-actions">
      <Button variant="secondary" disabled={busy} onClick={onClose}>{t('Cancel')}</Button>
      <Button variant="danger" busy={busy} disabled={!reason.trim()} onClick={() => onConfirm(reason.trim())}>{t('Hide')}</Button>
    </div>
  </Modal>;
}

/** Action buttons of one topic, including the hide modal; read-only for viewers. */
export function PublicationActions({ row, actions }: { row: PublicationRow; actions: PublicationAction[] }) {
  const t = useT(), { isAdmin } = useAuth(), mutation = usePublicationAction();
  const [hiding, setHiding] = useState(false);
  if (!isAdmin) return null;
  return <div className="publication-actions">
    {actions.map(action => <Button key={action} variant={actionVariants[action]} busy={mutation.isPending && mutation.variables?.action === action}
      onClick={() => action === 'hide' ? setHiding(true) : mutation.mutate({ topicId: row.id, action })}>{t(actionLabels[action])}</Button>)}
    {mutation.error && !hiding && <ErrorBox error={mutation.error}/>}
    {hiding && <HideModal name={row.name} busy={mutation.isPending} error={mutation.error}
      onClose={() => { mutation.reset(); setHiding(false); }}
      onConfirm={reason => mutation.mutate({ topicId: row.id, action: 'hide', reason }, { onSuccess: () => setHiding(false) })}/>}
  </div>;
}

/** Preview of how a topic reads on the public site. */
function Preview({ row, view }: { row: PublicationRow; view: PublicationView }) {
  const t = useT();
  return <Panel title="Preview on the public site" action={<a className="text-link" href={publicTopicUrl(row)} target="_blank" rel="noreferrer">{t('Open page')}<ExternalLink size={13}/></a>}>
    <div className="publication-preview">
      {row.trend && <Badge value={row.trend.status}/>}
      <p className="publication-preview-name">{row.name}</p>
      {row.development && <p className="publication-preview-development">{row.development}</p>}
      {row.summary && <p className="publication-preview-summary">{row.summary}</p>}
    </div>
    <p className="publication-note">{t('The name is the topic name and is never edited here. A topic that reads wrong is hidden, not rewritten.')}</p>
    <PublicationActions row={row} actions={actionsFor(row, view)}/>
  </Panel>;
}

/** One topic table with a preview of the selected row. */
function TopicTable({ view }: { view: PublicationView }) {
  const t = useT(), namespace = useActiveNamespace();
  const query = useQuery({ queryKey: ['publication', 'topics', view, namespace], queryFn: ({ signal }) => fetchPublicationTopics(view, namespace, signal) });
  const [selected, setSelected] = useState<string | null>(null);
  const rows = query.data ?? [];
  const current = rows.find(row => row.id === selected) ?? rows[0];
  const third: Record<PublicationView, string> = { pending: 'Why', live: 'Mode', hidden: 'Reason' };
  const thirdCell = (row: PublicationRow): ReactNode => {
    if (view === 'pending') return <><Badge value={row.open_trend?.risk ?? undefined}>{t(reasonNames[row.decision.reason] ?? row.decision.reason)}</Badge>{row.domain && <small>{t(domainLabel(row.domain))}</small>}</>;
    if (view === 'live') return <>{row.publication?.pinned && <Pin size={13} aria-label={t('Pinned')}/>} {t(row.publication?.mode === 'APPROVED' ? 'Approved' : 'Auto')}</>;
    return <>{row.publication?.hidden_reason ?? '—'}<small>{row.publication?.by}</small></>;
  };
  return <QueryState query={query}>
    {rows.length === 0 ? <Empty title="Nothing here" description={tabHints[view]}/> : <div className="publication-layout">
      <div className="table-wrap publication-table"><table><thead><tr>
        <th>{t('Topic')}</th><th>{t('Trend')}</th><th>{t(third[view])}</th>{view === 'live' && <th>{t('Rank')}</th>}<th className="numeric">{t('Posts (24h)')}</th><th>{t('Sources')}</th><th>{t('Last seen')}</th><th aria-label={t('Actions')}/>
      </tr></thead><tbody>
        {rows.map(row => <tr key={row.id} className={row.id === current?.id ? 'selected' : undefined}>
          <td className="topic-cell"><button type="button" className="record-title link-button" onClick={() => setSelected(row.id)}>{row.name}</button>
            {(row.development ?? row.summary) && <p className="topic-summary-line">{row.development ?? row.summary}</p>}</td>
          <td>{row.trend ? <Badge value={row.trend.status}/> : <span className="muted">—</span>}</td>
          <td>{thirdCell(row)}</td>
          {view === 'live' && <td><RankCell rank={row.rank} previous={row.previous_rank}/></td>}
          <td className="numeric">{number(row.items)}</td>
          <td><SourceList counts={row.sources}/></td>
          <td className="nowrap"><Time value={row.last_seen_at}/></td>
          <td><Button variant="ghost" onClick={() => setSelected(row.id)}>{t('Preview')}</Button></td>
        </tr>)}
      </tbody></table></div>
      {current && <Preview row={current} view={view}/>}
    </div>}
  </QueryState>;
}

/** Form for the publishing rules; viewers see it read-only. */
function RulesForm() {
  const t = useT(), { isAdmin } = useAuth(), client = useQueryClient();
  const query = useQuery({ queryKey: ['publication', 'rules'], queryFn: ({ signal }) => fetchPublicationRules(signal) });
  const [draft, setDraft] = useState<PublicationRules | null>(null);
  const save = useMutation({ mutationFn: savePublicationRules, onSuccess: saved => { client.setQueryData(['publication', 'rules'], saved); setDraft(null); void client.invalidateQueries({ queryKey: ['publication'] }); } });
  const rules = draft ?? query.data;
  const change = (patch: Partial<PublicationRules>) => { if (rules) setDraft({ ...rules, ...patch }); };
  return <QueryState query={query}>{rules && <div className="form-grid publication-rules">
    <Field label="HIGH-risk trends" hint="The public site shows the risk level on the topic page only; it also decides whether a topic needs review.">
      <select disabled={!isAdmin} value={rules.high_risk} onChange={event => change({ high_risk: event.target.value as PublicationRules['high_risk'] })}>
        <option value="PUBLISH">{t('Publish automatically')}</option><option value="QUEUE">{t('Queue for review')}</option><option value="HIDE">{t('Hide automatically')}</option>
      </select>
    </Field>
    <Field label="Show channel names from" hint="Social channels below this follower count read as a public account. Press outlets always show their site.">
      <input type="number" min={0} disabled={!isAdmin} value={rules.channel_name_min_followers} onChange={event => change({ channel_name_min_followers: Number(event.target.value) })}/>
    </Field>
    <CheckField label="Keep ended topics in the public archive" value={rules.archive_enabled} disabled={!isAdmin} onChange={value => change({ archive_enabled: value })}/>
    <Notice>{t('Drama topics always wait for review, whatever their risk. This rule is fixed.')}</Notice>
    {save.error && <ErrorBox error={save.error}/>}
    {isAdmin && <div className="form-actions">
      <Button variant="secondary" disabled={!draft || save.isPending} onClick={() => setDraft(null)}>{t('Discard')}</Button>
      <Button busy={save.isPending} disabled={!draft} onClick={() => draft && save.mutate(draft)}>{t('Save rules')}</Button>
    </div>}
  </div>}</QueryState>;
}

/** Admin inbox for user feedback submitted from the public site. */
function FeedbackTab() {
  const t = useT(), { isAdmin } = useAuth(), client = useQueryClient();
  const [filter, setFilter] = useState<FeedbackStatus | ''>('');
  const query = useQuery({
    queryKey: ['publication', 'feedback', filter],
    queryFn: ({ signal }) => fetchPublicationFeedback(filter, signal),
  });
  const update = useMutation({
    mutationFn: ({ id, status }: { id: string; status: FeedbackStatus }) => updatePublicationFeedbackStatus(id, status),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['publication', 'feedback'] }); },
  });
  const categoryLabels: Record<FeedbackCategory, string> = {
    SUGGESTION: 'Suggestion',
    BUG: 'Bug report',
    CONTENT: 'Content',
    OTHER: 'Other',
  };
  const statusBadge: Record<FeedbackStatus, string> = {
    NEW: 'PENDING',
    RESOLVED: 'APPROVED',
    ARCHIVED: 'HIDDEN',
  };
  const items = query.data?.items ?? [];
  return <>
    <div className="badge-row" style={{ marginBottom: 12 }}>
      {([['', 'All'], ['NEW', 'New'], ['RESOLVED', 'Resolved'], ['ARCHIVED', 'Archived']] as const).map(([val, label]) => (
        <Button key={val || 'all'} variant={filter === val ? 'primary' : 'secondary'} onClick={() => setFilter(val)}>
          {t(label)}
        </Button>
      ))}
    </div>
    {update.error && <ErrorBox error={update.error}/>}
    <QueryState query={query}>
      {items.length === 0 ? <Empty title="No feedback yet" description="User submissions from Trend Gì will appear here."/> : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t('Category')}</th>
                <th>{t('Message')}</th>
                <th>{t('Page')}</th>
                <th>{t('Status')}</th>
                <th>{t('Submitted')}</th>
                {isAdmin && <th aria-label={t('Actions')}/>}
              </tr>
            </thead>
            <tbody>
              {items.map(item => (
                <tr key={item.id}>
                  <td className="nowrap"><Badge value="NEUTRAL">{t(categoryLabels[item.category] ?? item.category)}</Badge></td>
                  <td style={{ whiteSpace: 'pre-wrap', maxWidth: 480 }}>{item.message}</td>
                  <td className="nowrap"><code style={{ fontSize: 12 }}>{item.page_path}</code></td>
                  <td className="nowrap"><Badge value={statusBadge[item.status]}>{t(item.status)}</Badge></td>
                  <td className="nowrap"><Time value={item.created_at}/></td>
                  {isAdmin && (
                    <td className="nowrap">
                      <div className="badge-row">
                        {item.status !== 'RESOLVED' && (
                          <Button variant="primary" disabled={update.isPending} onClick={() => update.mutate({ id: item.id, status: 'RESOLVED' })}>
                            {t('Mark resolved')}
                          </Button>
                        )}
                        {item.status === 'RESOLVED' && (
                          <Button variant="secondary" disabled={update.isPending} onClick={() => update.mutate({ id: item.id, status: 'NEW' })}>
                            {t('Reopen')}
                          </Button>
                        )}
                        {item.status !== 'ARCHIVED' && (
                          <Button variant="ghost" disabled={update.isPending} onClick={() => update.mutate({ id: item.id, status: 'ARCHIVED' })}>
                            {t('Archive')}
                          </Button>
                        )}
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </QueryState>
  </>;
}

/** Live online visitors plus daily and monthly pageview breakdown for Trend Gì. */
function TrafficTab() {
  const t = useT();
  const query = useQuery({
    queryKey: ['publication', 'traffic'],
    queryFn: ({ signal }) => fetchPublicationTraffic(signal),
    refetchInterval: 30_000,
  });
  const data = query.data;
  const maxDaily = data?.daily.reduce((m, row) => Math.max(m, row.views), 0) ?? 0;
  return <QueryState query={query}>
    {data && <>
      <div className="stats-grid" style={{ marginBottom: 16 }}>
        <Stat label="Online now" value={number(data.online)} note={t('Active in last 3 minutes')}/>
        <Stat label="Today" value={number(data.today_views)} note={t('Deduplicated pageviews')}/>
        <Stat label="This month" value={number(data.month_views)}/>
        <Stat label="All-time views" value={number(data.total_views)}/>
      </div>
      <div className="publication-layout">
        <Panel title="Daily views" description="Most recent 60 days (Vietnam time).">
          {data.daily.length === 0 ? <Empty title="No traffic recorded yet" description="Pageviews from Trend Gì will appear here."/> : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t('Date')}</th>
                    <th>{t('Distribution')}</th>
                    <th className="numeric">{t('Views')}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.daily.map(row => {
                    const pct = maxDaily > 0 ? Math.max(2, Math.round((row.views / maxDaily) * 100)) : 0;
                    return <tr key={row.date}>
                      <td className="nowrap"><strong>{row.date}</strong></td>
                      <td style={{ width: '55%' }}>
                        <div style={{ height: 8, borderRadius: 999, background: 'var(--border-subtle)', overflow: 'hidden' }}>
                          <div style={{ width: `${pct}%`, height: '100%', background: 'var(--primary)', borderRadius: 999 }}/>
                        </div>
                      </td>
                      <td className="numeric nowrap"><strong>{number(row.views)}</strong></td>
                    </tr>;
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
        <Panel title="Monthly views" description="Aggregated by calendar month.">
          {data.monthly.length === 0 ? <Empty title="No monthly data yet" description="Monthly totals accumulate automatically."/> : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t('Month')}</th>
                    <th className="numeric">{t('Active days')}</th>
                    <th className="numeric">{t('Views')}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.monthly.map(row => (
                    <tr key={row.month}>
                      <td className="nowrap"><strong>{row.month}</strong></td>
                      <td className="numeric nowrap">{number(row.days)}</td>
                      <td className="numeric nowrap"><strong>{number(row.views)}</strong></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>
    </>}
  </QueryState>;
}

/**
 * Public site management (ADR-0046): review queue, what visitors see, hidden topics, user feedback, traffic and publishing rules.
 * Data lives on the server only, so demo mode shows a notice instead.
 */
export function PublicSitePage() {
  const t = useT(), live = usePublicationLive(), namespace = useActiveNamespace();
  const [params, setParams] = useSearchParams();
  const tab = (tabs.find(([value]) => value === params.get('tab'))?.[0] ?? 'pending') as Tab;
  const summary = usePublicationSummary();
  const feedbackCounts = useQuery({
    queryKey: ['publication', 'feedback', ''],
    queryFn: ({ signal }) => fetchPublicationFeedback('', signal),
    enabled: live,
    refetchInterval: 60_000,
  });
  const exportView: PublicationView | 'all' = tab === 'live' || tab === 'pending' || tab === 'hidden' ? tab : 'all';
  const heading = <PageHeading title="Public site" description="Choose which topics appear on the public site Trend Gì. Topics follow the publishing rules; HIGH-risk and Drama topics wait here for review."
    action={<div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
      {live && <a className="button ghost" href={publicationExportUrl(exportView, 'csv', namespace)} download><Download size={14}/>{t('Export CSV')}</a>}
      {live && <a className="button ghost" href={publicationExportUrl(exportView, 'json', namespace)} download><Download size={14}/>{t('Export JSON')}</a>}
      <a className="button ghost" href={publicSiteUrl()} target="_blank" rel="noreferrer">{t('Open public site')}<ExternalLink size={14}/></a>
    </div>}/>;
  if (!live) return <>{heading}<Notice>{t('Public site management works on live data only; switch to live data in System → Settings.')}</Notice></>;
  const counts = summary.data;
  const tabCount: Partial<Record<Tab, number>> = counts ? {
    pending: counts.pending,
    live: counts.live,
    hidden: counts.hidden_by_admin,
    feedback: feedbackCounts.data?.new_count,
  } : {};
  return <>
    {heading}
    {namespace && <Notice>{t('Dev mode: managing public site preview for data source "{ns}".', { ns: namespace })}</Notice>}
    <div className="stats-grid">
      <Stat label="Live on site" value={counts ? number(counts.live) : null} note={counts ? <Facts items={[t('{count} auto', { count: counts.auto }), t('{count} approved', { count: counts.approved }), t('{count} pinned', { count: counts.pinned })]}/> : undefined}/>
      <Stat label="Pending review" value={counts ? number(counts.pending) : null} note={counts?.oldest_pending_since ? <>{t('Oldest since')} <Time value={counts.oldest_pending_since}/></> : undefined}/>
      <Stat label="Hidden by admin" value={counts ? number(counts.hidden_by_admin) : null}/>
      <Stat label="In public archive" value={counts ? number(counts.archive) : null} note={counts?.evaluated_at ? <>{t('Ranked at')} <Time value={counts.evaluated_at}/></> : undefined}/>
    </div>
    <Panel>
      <div className="topic-tabs" role="tablist" aria-label={t('Public site views')}>
        {tabs.map(([value, label]) => <button key={value} type="button" role="tab" aria-selected={tab === value} className={`topic-tab ${tab === value ? 'active' : ''}`}
          onClick={() => setParams(value === 'pending' ? {} : { tab: value })}>
          <span>{t(label)}</span>{tabCount[value] != null && <span className="tab-count">{number(tabCount[value])}</span>}
        </button>)}
      </div>
      <p className="tab-hint">{t(tabHints[tab])}</p>
      {tab === 'rules' ? <RulesForm/> : tab === 'feedback' ? <FeedbackTab/> : tab === 'traffic' ? <TrafficTab/> : <TopicTable key={tab} view={tab}/>}
    </Panel>
  </>;
}

/**
 * Panel on the admin topic page: the topic's public placement and its actions.
 * @param topicId Topic ID.
 * @param candidate False when the topic never had a trend: the public site only lists topics that did, so the server has no row to read.
 */
export function TopicPublicationPanel({ topicId, candidate = true }: { topicId: string; candidate?: boolean }) {
  const t = useT(), live = usePublicationLive(), namespace = useActiveNamespace();
  const query = useQuery({ queryKey: ['publication', 'topic', topicId, namespace], queryFn: ({ signal }) => fetchPublicationTopic(topicId, namespace, signal), enabled: live && candidate, retry: false });
  if (!live) return null;
  const row = query.data;
  const view: PublicationView = row?.publication?.mode === 'HIDDEN' ? 'hidden' : row?.decision.placement === 'PENDING' ? 'pending' : 'live';
  return <Panel title="Public site" description="Whether visitors of the public site see this topic.">
    {candidate && query.isPending ? <p className="muted">{t('Loading data…')}</p> : !row ? <p className="muted">{t('This topic is not a candidate for the public site.')}</p> : <>
      <div className="badge-row">
        <Badge value={row.decision.placement === 'RANKED' || row.decision.placement === 'ARCHIVE_ONLY' ? 'APPROVED' : row.decision.placement === 'PENDING' ? 'PENDING' : 'HIDDEN'}>
          {t({ RANKED: 'Ranked', ARCHIVE_ONLY: 'Archive only', PENDING: 'Pending review', HIDDEN: 'Not public' }[row.decision.placement])}
        </Badge>
        <span className="muted">{t(reasonNames[row.decision.reason] ?? row.decision.reason)}</span>
        {row.rank != null && <RankCell rank={row.rank} previous={row.previous_rank}/>}
      </div>
      {row.decision.placement !== 'HIDDEN' || row.publication?.mode === 'HIDDEN'
        ? <PublicationActions row={row} actions={row.decision.placement === 'RANKED' ? actionsFor(row, 'live') : actionsFor(row, view)}/> : null}
    </>}
  </Panel>;
}
