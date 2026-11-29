import { useMemo, useState } from 'react';
import { useParams } from 'react-router';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Square } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { BackLink, Badge, Button, ErrorBox, Notice, PageHeading, Panel, QueryState } from '../../components/ui';
import { LogViewer, useRunLog } from '../runs/run-log';
import { activeRun, archiveApi, progressText, stepNames, type ArchiveRun, type ArchiveStep } from '../../data/archive-api';
import type { RunLogEntry } from '../../data/contracts';
import { useAuth } from '../../data/auth-api';
import { date, elapsed } from '../../lib/format';
import { resultText } from './archive';

/** Refetch period while a run is active, in case the live event stream is down (same idea as v0.8 V3). */
const FALLBACK_POLL_MS = 5000;

/** Trigger names shown in the heading and the run list. */
export const triggerNames: Record<ArchiveRun['trigger'], string> = { SCHEDULE: 'Schedule', MANUAL: 'Manual', RESTORE: 'Restore' };

/**
 * Latest progress line of every step, from the loaded log.
 *
 * @param lines Log lines of the run, oldest first.
 * @returns Step type to its newest progress summary.
 */
export function latestProgress(lines: RunLogEntry[]): Partial<Record<string, string>> {
  const result: Partial<Record<string, string>> = {};
  for (const line of lines) {
    if (line.message !== 'progress' || !line.step) continue;
    const text = progressText(line.fields);
    if (text) result[line.step] = text;
  }
  return result;
}

/** One archive or restore run: steps with live progress, the log filtered by step, and Cancel for admins. */
export function ArchiveRunPage() {
  const { runId = '' } = useParams();
  const { mode } = usePreferences();
  const run = useQuery({
    queryKey: ['archive', mode, 'run', runId], queryFn: ({ signal }) => archiveApi(mode).run(runId, signal),
    refetchInterval: query => query.state.data && activeRun(query.state.data) ? FALLBACK_POLL_MS : false,
  });
  return <>
    <BackLink to="/admin/system/archive?section=runs">Archive runs</BackLink>
    <QueryState query={run}>{run.data && <RunBody run={run.data}/>}</QueryState>
  </>;
}

/** Heading, step table and log of a loaded run. */
function RunBody({ run }: { run: ArchiveRun }) {
  const { mode } = usePreferences(), { isAdmin } = useAuth(), client = useQueryClient();
  const [step, setStep] = useState<ArchiveStep | null>(null);
  const active = activeRun(run);
  const cancel = useMutation({ mutationFn: () => archiveApi(mode).cancel(run.id), onSuccess: () => { void client.invalidateQueries({ queryKey: ['archive'] }); } });
  const log = useRunLog((after, limit, signal) => archiveApi(mode).logs(run.id, { after, limit }, signal), active, `${mode}:${run.id}`, run.id);
  const progress = useMemo(() => latestProgress(log.lines), [log.lines]);
  const shown = step ? log.lines.filter(line => line.step === step) : log.lines;
  return <>
    <PageHeading title={`${triggerNames[run.trigger]} run · ${run.id.slice(-8)}`} description={`Created ${date(run.created_at)}${run.restore?.backup ? ` · backup ${run.restore.backup}` : ''}`}
      action={active && isAdmin && <Button variant="danger" busy={cancel.isPending} disabled={run.cancel_requested} onClick={() => cancel.mutate()}><Square size={14}/>{run.cancel_requested ? 'Stopping after this step…' : 'Cancel'}</Button>}/>
    {run.error && <Notice>{run.error.code}: {run.error.message}</Notice>}
    <ErrorBox error={cancel.error}/>
    <Panel title="Steps" description="Select a step to show only its log lines." action={<span className="row-actions"><Badge value={run.status}/>{run.started_at && <span className="muted text-sm">{elapsed(run.started_at, run.finished_at)}</span>}</span>}>
      <div className="table-wrap"><table className="archive-steps"><thead><tr><th>Step</th><th>Status</th><th>Duration</th><th>Result or progress</th></tr></thead>
        <tbody>{run.step_states.map(state => <tr key={state.type} className={state.type === step ? 'selected' : ''} onClick={() => setStep(current => current === state.type ? null : state.type)}>
          <td><button className="text-link" aria-pressed={state.type === step}>{stepNames[state.type]}</button></td>
          <td><Badge value={state.status}/></td>
          <td>{state.started_at ? elapsed(state.started_at, state.finished_at ?? null) : '—'}</td>
          <td className="text-sm">{state.error ?? (state.status === 'RUNNING' ? <span className="progress">{progress[state.type] ?? 'Working…'}</span> : resultText(state.result))}</td>
        </tr>)}</tbody></table></div>
    </Panel>
    <Panel title={step ? `Log · ${stepNames[step]}` : 'Log'} action={step && <Button variant="secondary" onClick={() => setStep(null)}>All steps</Button>}>
      <LogViewer lines={shown} error={log.error} loading={log.loading} active={active} fileName={`archive-${run.id}${step ? `-${step.toLowerCase()}` : ''}`} emptyText={step ? 'No log line for this step yet.' : 'No log line yet.'}/>
    </Panel>
  </>;
}
