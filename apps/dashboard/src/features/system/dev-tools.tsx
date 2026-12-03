import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router';
import { Play, Trash2 } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { Button, CheckField, ErrorBox, Field, Notice, PageHeading, Panel, QueryState } from '../../components/ui';
import { devToolsApi } from '../../data/devtools-api';
import { useDevMode } from '../../data/system-api';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import type { ReclusterPreview } from '../../data/contracts';

/** Collections in the order the reset reports them, with what each holds. */
const resetLabels: Record<string, string> = {
  topics: 'Topics', topic_assignments: 'Topic memberships', topic_observations: 'Topic observations', topic_analyses: 'Topic analysis history', trends: 'Trends',
  trend_observations: 'Trend observations', run_clusters: 'Run clusters', run_documents: 'Run document lists',
  keyword_proposals: 'Keyword proposals', manual_actions: 'Manual action history',
};

/** `YYYY-MM-DDTHH:mm` in local time for a datetime-local input. */
function localInput(iso: string): string {
  const at = new Date(iso);
  return new Date(at.getTime() - at.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

/**
 * Dev tools (plan v0.6 round 1, dev mode only): wipe Processing-derived analytics, and re-cluster every
 * stored document in one EVALUATE run.
 */
export function DevToolsPage() {
  const t = useT(), dev = useDevMode();
  if (!dev) return <><PageHeading title="Dev tools" description="Development-only feature."/><Notice>{t('Dev tools are available only when the backend runs in dev mode (APP_MODE=dev).')}</Notice></>;
  return <>
    <PageHeading title="Dev tools" description="Start experiments over: delete topics and trends, then cluster every stored document again. Documents and embeddings are never deleted."/>
    <div className="two-col"><ResetPanel/><ReclusterPanel/></div>
  </>;
}

/** Delete topics, trends and their derived rows after typing RESET. */
function ResetPanel() {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient();
  const [includeBacktests, setIncludeBacktests] = useState(false), [confirm, setConfirm] = useState('');
  const reset = useMutation({
    mutationFn: () => devToolsApi(mode).reset(includeBacktests),
    onSuccess: () => { setConfirm(''); void client.invalidateQueries({ queryKey: ['analytics'] }); void client.invalidateQueries({ queryKey: ['pipeline'] }); },
  });
  return <Panel title="Reset analytics" description="Deletes topics, trends and everything derived from them. Run history, logs, documents and embeddings stay.">
    <ul className="dev-list">
      <li>{t('Live data only by default; backtest series keep their results unless you include them.')}</li>
      <li>{t('Live evaluations before the reset no longer block an earlier evaluation time.')}</li>
      <li>{t('Refused while a pipeline run is active.')}</li>
    </ul>
    <CheckField label="Also delete the results of every backtest series" value={includeBacktests} onChange={setIncludeBacktests}/>
    <Field label="Type RESET to confirm"><input value={confirm} onChange={event => setConfirm(event.target.value)} autoComplete="off" placeholder="RESET"/></Field>
    <ErrorBox error={reset.error}/>
    <div className="form-actions"><Button variant="danger" busy={reset.isPending} disabled={confirm !== 'RESET'} onClick={() => reset.mutate()}><Trash2 size={15}/>{t('Delete topics and trends')}</Button></div>
    {reset.data && <div className="dev-result" role="status">
      <p><strong>{t('Reset')} {date(reset.data.at)}</strong> · {t(reset.data.include_backtests ? 'live data and every backtest series' : 'live data')}</p>
      <table><tbody>{Object.keys(resetLabels).map(name => <tr key={name}><td>{t(resetLabels[name])}</td><td className="numeric">{number(reset.data.deleted[name] ?? 0)}</td></tr>)}</tbody></table>
    </div>}
  </Panel>;
}

/** True when documents exist, but none of the version the Processor selects falls in the window. */
export function missingVersion(preview: ReclusterPreview): boolean {
  const others = Object.entries(preview.stored_versions ?? {}).some(([version, count]) => version !== preview.preprocessing_version && count > 0);
  return preview.documents === 0 && others;
}

/** Preview and start one EVALUATE run at T whose window covers every stored document. */
function ReclusterPanel() {
  const t = useT(), { mode } = usePreferences(), navigate = useNavigate(), client = useQueryClient();
  const [at, setAt] = useState('');
  const chosen = at ? new Date(at).toISOString() : null;
  const preview = useQuery({ queryKey: ['pipeline', mode, 'recluster', chosen], queryFn: ({ signal }) => devToolsApi(mode).preview(chosen, signal), enabled: mode !== 'demo' });
  const start = useMutation({
    mutationFn: () => devToolsApi(mode).recluster(chosen),
    onSuccess: run => { void client.invalidateQueries({ queryKey: ['pipeline'] }); navigate(`/admin/processing/runs/${run.id}`); },
  });
  const data = preview.data;
  return <Panel title="Re-cluster all documents" description="One EVALUATE run at time T with a cluster window wide enough for every stored document (at most 90 days).">
    <Field label="Evaluation time T (empty: newest document)"><input type="datetime-local" value={at || (data ? localInput(data.evaluated_at) : '')} onChange={event => setAt(event.target.value)}/></Field>
    <QueryState query={preview}>{data && <>
      <dl className="definition-list">
        <dt>T</dt><dd>{date(data.evaluated_at)}</dd>
        <dt>{t('Window')}</dt><dd>{data.window_hours ? t('{hours} hours ({days} days), from {earliest}', { hours: number(data.window_hours), days: Math.round(data.window_hours / 24), earliest: date(data.earliest) }) : t('No document in the 90 days before T')}</dd>
        <dt>{t('Documents')}</dt><dd>{t('{count} of version {version}', { count: number(data.documents), version: data.preprocessing_version || '—' })}</dd>
        <dt>{t('Without a vector')}</dt><dd>{number(data.missing_vectors)}</dd>
        <dt>{t('Stored versions')}</dt><dd>{Object.entries(data.stored_versions ?? {}).sort().map(([version, count]) => `${version}: ${number(count)}`).join(' · ') || t('None')}</dd>
      </dl>
      {missingVersion(data) && <Notice>{t('The Processor selects {version} documents, but none is stored in this window. Run', { version: data.preprocessing_version })} <strong>Processing → Reprocess…</strong> {t("over the items' last-seen dates first to build {version} documents from the stored items.", { version: data.preprocessing_version })}</Notice>}
      {data.missing_vectors > 0 && <Notice>{t('Embed documents will encode {count} documents on Modal. To reuse vectors from the lab first, run', { count: number(data.missing_vectors) })} <code>trend-processor lab import-embeddings</code> {t('in the processor container.')}</Notice>}
    </>}</QueryState>
    <ErrorBox error={start.error}/>
    <div className="form-actions"><Button busy={start.isPending} disabled={!data?.window_hours} onClick={() => start.mutate()}><Play size={15}/>{t('Start re-cluster run')}</Button></div>
  </Panel>;
}
