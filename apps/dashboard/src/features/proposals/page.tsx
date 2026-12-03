import { useState } from 'react';
import * as Tabs from '@radix-ui/react-tabs';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router';
import { Check, RefreshCw, RotateCcw, X } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { ApiError } from '../../data/client';
import { keywordSources, sourceNames, type KeywordPolicy, type KeywordProposal, type KeywordSource, type ProposalReview, type ProposalStatus } from '../../data/contracts';
import { useActiveNamespace } from '../../data/analytics-api';
import { proposalApi } from '../../data/proposal-api';
import { Badge, Button, Empty, ErrorBox, Field, Notice, PageHeading, Pagination, Panel, QueryState, Time } from '../../components/ui';
import { pageNumber } from '../../lib/format';
import { useFilters } from '../../lib/hooks';
import { archiveRetentionRemaining, proposalTtlInfo } from '../scrapers/keyword-lifecycle';
import { KeywordPolicyPanel } from './policy';

const activeStatuses: ProposalStatus[] = ['PENDING', 'APPROVED', 'REJECTED'];

/** Readable expiry reasons of proposals the sweep moved to Archive (ADR-0033). */
const expiredReasons: Record<string, string> = { TTL: 'Not decided in time', TOPIC_INACTIVE: 'Topic no longer active', SUPERSEDED: 'Replaced by a newer analysis' };

/** Tabs of the proposals page, kept in `?tab=` so links can open one; Proposals is the default. */
const tabs = ['proposals', 'archive', 'settings'] as const;
type Tab = typeof tabs[number];

/**
 * Admin review of keyword proposals: ANALYZE_TOPICS proposes search queries for coherent event topics,
 * and nothing is crawled until an admin approves a query for chosen sources.
 *
 * Proposals, expired Archive (with Restore) and Policy Settings live in separate tabs (plan v0.9 3.8, 3.13).
 * The list follows the selected data source: live by default, or a backtest series read-only (ADR-0038).
 */
export function KeywordProposalsPage() {
  const { mode } = usePreferences(), filters = useFilters(), client = useQueryClient();
  const tab: Tab = tabs.includes(filters.params.get('tab') as Tab) ? filters.params.get('tab') as Tab : 'proposals';
  const policyQuery = useQuery({ queryKey: ['keyword-policy', mode], queryFn: ({ signal }) => proposalApi(mode).policy(signal) });
  return <>
    <PageHeading title="Keyword proposals" description="Search queries the LLM proposed from coherent event topics. Approved queries become active scraper keywords for the chosen sources; expired proposals move to Archive and can be restored."
      action={tab !== 'settings' && <Button variant="secondary" onClick={() => { void client.invalidateQueries({ queryKey: ['proposals', mode] }); }}><RefreshCw size={15}/>Refresh</Button>}/>
    <Tabs.Root value={tab} onValueChange={value => filters.set('tab', value === 'proposals' ? '' : value)}>
      <Tabs.List className="resource-tabs" aria-label="Keyword proposal sections">
        <Tabs.Trigger value="proposals">Proposals</Tabs.Trigger>
        <Tabs.Trigger value="archive">Archive</Tabs.Trigger>
        <Tabs.Trigger value="settings">Settings</Tabs.Trigger>
      </Tabs.List>
      <Tabs.Content value="proposals"><ProposalList policy={policyQuery.data}/></Tabs.Content>
      <Tabs.Content value="archive"><ProposalArchiveList policy={policyQuery.data}/></Tabs.Content>
      <Tabs.Content value="settings"><KeywordPolicyPanel/></Tabs.Content>
    </Tabs.Root>
  </>;
}

/** The filterable, paged list of active/decided proposals with TTL and remaining countdown columns. */
function ProposalList({ policy }: { policy?: KeywordPolicy }) {
  const { mode } = usePreferences(), filters = useFilters(), [notice, setNotice] = useState(''), namespace = useActiveNamespace();
  const status = (activeStatuses as string[]).includes(filters.params.get('status') || '') ? filters.params.get('status')! : filters.params.get('status') === 'ALL' ? '' : 'PENDING';
  // Pending proposals come best LLM score first (LLM_ASSISTED mode, ADR-0034); unreviewed ones keep the newest-first order.
  const options = { 'filter[status]': status || undefined, 'filter[namespace]': namespace ?? undefined, sort: status === 'PENDING' ? '-review_score' : undefined, 'page[number]': pageNumber(filters.params.get('page')), 'page[size]': 20 };
  const query = useQuery({ queryKey: ['proposals', mode, options], queryFn: ({ signal }) => proposalApi(mode).list(options, signal) });
  return <Panel>
    <div className="filters"><Field label="Status"><select value={status || 'ALL'} onChange={event => { setNotice(''); filters.set('status', event.target.value === 'PENDING' ? '' : event.target.value); }}>
      <option value="PENDING">Pending</option><option value="APPROVED">Approved</option><option value="REJECTED">Rejected</option><option value="ALL">All</option>
    </select></Field></div>
    {namespace && <Notice>Backtest series <strong>{namespace}</strong>: what the system would have proposed. These proposals are read-only; switch the data source to Live to decide proposals.</Notice>}
    {notice && <Notice success>{notice}</Notice>}
    <QueryState query={query}>{query.data && <>
      {query.data.items.length ? <div className="table-wrap"><table className="proposals-table">
        <thead><tr><th>Query</th><th>Topic</th><th>TTL</th><th>Remaining</th><th>Sources</th><th>Decision</th></tr></thead>
        <tbody>{query.data.items.map(proposal => <ProposalRow key={proposal.id} proposal={proposal} policy={policy} readOnly={Boolean(namespace)} onDecided={setNotice}/>)}</tbody>
      </table></div> : <Empty title={status === 'PENDING' ? 'No pending proposals' : 'No matching proposals'} description="New proposals appear after an Evaluate run analyzes coherent event topics."/>}
      <Pagination page={query.data.page} onPage={value => filters.set('page', String(value))}/>
    </>}</QueryState>
  </Panel>;
}

/** Archived (EXPIRED) proposals hidden from the main list, with Restore and retention countdown. */
function ProposalArchiveList({ policy }: { policy?: KeywordPolicy }) {
  const { mode } = usePreferences(), filters = useFilters(), [notice, setNotice] = useState(''), namespace = useActiveNamespace();
  const options = { 'filter[status]': 'EXPIRED', 'filter[namespace]': namespace ?? undefined, 'page[number]': pageNumber(filters.params.get('page')), 'page[size]': 20 };
  const query = useQuery({ queryKey: ['proposals', mode, 'archive', options], queryFn: ({ signal }) => proposalApi(mode).list(options, signal) });
  const retentionDays = policy?.proposal_archive_retention_days ?? 7;
  return <Panel title="Archived proposals" description={retentionDays > 0 ? `Expired proposals stay here for ${retentionDays} days before automatic deletion. Restore one to bring it back to Pending with a fresh TTL.` : 'Expired proposals are kept here indefinitely. Restore one to bring it back to Pending with a fresh TTL.'}>
    {namespace && <Notice>Backtest series <strong>{namespace}</strong>: archived proposals are read-only.</Notice>}
    {notice && <Notice success>{notice}</Notice>}
    <QueryState query={query}>{query.data && <>
      {query.data.items.length ? <div className="table-wrap"><table className="proposals-table">
        <thead><tr><th>Query</th><th>Topic</th><th>Expired</th><th>Retention</th><th>Action</th></tr></thead>
        <tbody>{query.data.items.map(proposal => <ArchivedProposalRow key={proposal.id} proposal={proposal} retentionDays={retentionDays} readOnly={Boolean(namespace)} onRestored={setNotice}/>)}</tbody>
      </table></div> : <Empty title="Archive is empty" description="Proposals whose TTL elapsed move here automatically."/>}
      <Pagination page={query.data.page} onPage={value => filters.set('page', String(value))}/>
    </>}</QueryState>
  </Panel>;
}

/** One archived proposal with its expiry reason, deletion countdown and Restore control. */
function ArchivedProposalRow({ proposal, retentionDays, readOnly, onRestored }: { proposal: KeywordProposal; retentionDays: number; readOnly: boolean; onRestored: (message: string) => void }) {
  const { mode } = usePreferences(), client = useQueryClient();
  const restore = useMutation({
    mutationFn: () => proposalApi(mode).restore(proposal.id, proposal.revision),
    onSuccess: restored => {
      onRestored(`Restored “${restored.query}” to Pending with a fresh TTL.`);
      void client.invalidateQueries({ queryKey: ['proposals', mode] });
    },
    onError: error => { if (error instanceof ApiError && error.code === 'KEYWORD_PROPOSAL_CONFLICT') void client.invalidateQueries({ queryKey: ['proposals', mode] }); },
  });
  return <tr>
    <td className="proposal-query-cell"><strong className="record-title">{proposal.query}</strong><small>Proposed <Time value={proposal.created_at}/></small></td>
    <td className="proposal-topic-cell"><Link className="inline-link" to={`/admin/topics/${proposal.topic_id}`}>{proposal.topic_name || 'Unnamed topic'}</Link></td>
    <td><Badge value="EXPIRED"/>{proposal.expired_reason && <small className="block muted">{expiredReasons[proposal.expired_reason] ?? proposal.expired_reason}</small>}<small className="block muted"><Time value={proposal.decided_at}/></small></td>
    <td className="muted nowrap">{archiveRetentionRemaining(proposal.decided_at, retentionDays)}</td>
    <td>
      {readOnly ? <span className="muted">Read-only</span> : <Button variant="secondary" busy={restore.isPending} aria-label={`Restore ${proposal.query}`} onClick={() => { onRestored(''); restore.mutate(); }}><RotateCcw size={14}/>Restore</Button>}
      <ErrorBox error={restore.error}/>
    </td>
  </tr>;
}

/** The LLM's recommendation under a proposal: decision, score and reason. */
export function ReviewNote({ review }: { review: ProposalReview }) {
  const failed = (Object.entries(review.flags) as [string, boolean][]).filter(([, ok]) => !ok).map(([name]) => name);
  return <span className="review-note block">
    <Badge value={review.decision === 'APPROVE' ? 'READY' : 'INACTIVE'}>LLM {review.decision === 'APPROVE' ? 'suggests approve' : 'suggests reject'}{review.score !== null ? ` · ${review.score}` : ''}</Badge>
    <small className="block muted">{review.reason}{failed.length ? ` (not ${failed.join(', ')})` : ''}</small>
  </span>;
}

/**
 * One proposal: pending live rows choose sources and decide; decided and backtest rows show the outcome only.
 *
 * @param proposal The proposal.
 * @param policy Active policy used to render TTL and remaining time.
 * @param readOnly A backtest series is shown, so no decision controls render.
 * @param onDecided Reports the outcome of a decision, or clears it with an empty string.
 */
function ProposalRow({ proposal, policy, readOnly, onDecided }: { proposal: KeywordProposal; policy?: KeywordPolicy; readOnly: boolean; onDecided: (message: string) => void }) {
  const { mode } = usePreferences(), client = useQueryClient();
  const [chosen, setChosen] = useState<KeywordSource[]>([...keywordSources]);
  /** Refresh proposals and keyword lists; a conflict means another decision already landed. */
  function settle() { void client.invalidateQueries({ queryKey: ['proposals', mode] }); void client.invalidateQueries({ queryKey: ['scraper', mode] }); }
  const approve = useMutation({ mutationFn: () => proposalApi(mode).approve(proposal.id, chosen, proposal.revision),
    onSuccess: decided => { onDecided(`Approved “${decided.query}” for ${decided.keywords.map(keyword => sourceNames[keyword.source]).join(', ')}.`); settle(); },
    onError: error => { if (error instanceof ApiError && error.code === 'KEYWORD_PROPOSAL_CONFLICT') settle(); } });
  const reject = useMutation({ mutationFn: () => proposalApi(mode).reject(proposal.id, proposal.revision),
    onSuccess: decided => { onDecided(`Rejected “${decided.query}”. It will not be proposed again.`); settle(); },
    onError: error => { if (error instanceof ApiError && error.code === 'KEYWORD_PROPOSAL_CONFLICT') settle(); } });
  const busy = approve.isPending || reject.isPending, pending = proposal.status === 'PENDING' && !readOnly;
  const ttl = proposalTtlInfo(proposal, policy);
  return <tr>
    <td className="proposal-query-cell">
      <div className="badge-row"><strong className="record-title">{proposal.query}</strong>{proposal.is_renewal && <Badge value="CANDIDATE">Renewal</Badge>}</div>
      <small>Coherence: {proposal.coherence.toLowerCase()} · <Time value={proposal.restored_at || proposal.created_at}/></small>
      {proposal.review && <ReviewNote review={proposal.review}/>}
    </td>
    <td className="proposal-topic-cell">
      <Link className="inline-link" to={`/admin/topics/${proposal.topic_id}`}>{proposal.topic_name || 'Unnamed topic'}</Link>
      {proposal.natural_items_count != null && <small className="block muted">{proposal.natural_items_count} organic posts</small>}
    </td>
    <td className="muted nowrap">{ttl.ttl}</td>
    <td className="muted nowrap" title={ttl.expiresAt ?? undefined}>{ttl.remaining}</td>
    <td>{pending
      ? <fieldset className="source-choices" aria-label={`Sources for ${proposal.query}`}>{keywordSources.map(source => <label className="check-field" key={source}>
          <input type="checkbox" checked={chosen.includes(source)} disabled={busy} aria-label={`${sourceNames[source]} for ${proposal.query}`}
            onChange={event => setChosen(previous => event.target.checked ? keywordSources.filter(value => value === source || previous.includes(value)) : previous.filter(value => value !== source))}/>
          <span>{sourceNames[source]}</span></label>)}</fieldset>
      : proposal.keywords.length ? <span className="text-sm">{proposal.keywords.map(keyword => `${sourceNames[keyword.source]}${keyword.created ? '' : keyword.reactivated ? ' (reactivated)' : ' (existing)'}`).join(', ')}</span> : <span className="muted">—</span>}
    </td>
    <td>{pending
      ? <div className="proposal-actions">
          <Button busy={approve.isPending} disabled={busy || chosen.length === 0} aria-label={`Approve ${proposal.query}`} onClick={() => { onDecided(''); approve.mutate(); }}><Check size={15}/>Approve</Button>
          <Button variant="secondary" busy={reject.isPending} disabled={busy} aria-label={`Reject ${proposal.query}`} onClick={() => { onDecided(''); reject.mutate(); }}><X size={15}/>Reject</Button>
        </div>
      : <><div className="badge-row"><Badge value={proposal.status}/>{proposal.status === 'APPROVED' && proposal.decided_by === 'LLM' && <Badge value="READY">Approved by LLM</Badge>}</div>{proposal.expired_reason && <small className="block muted">{expiredReasons[proposal.expired_reason] ?? proposal.expired_reason}</small>}<small className="block muted"><Time value={proposal.decided_at}/></small></>}
      <ErrorBox error={approve.error ?? reject.error}/>
    </td>
  </tr>;
}
