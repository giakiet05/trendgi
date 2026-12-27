import { useMemo, useState } from 'react';
import { useParams } from 'react-router';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Square } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { BackLink, Badge, Button, ErrorBox, Facts, Notice, PageHeading, Panel, QueryState } from '../../components/ui';
import { LogViewer, useRunLog } from '../runs/run-log';
import { activeRun, backupApi, progressText, stepNames, type BackupRun, type BackupStep } from '../../data/backup-api';
import type { RunLogEntry } from '../../data/contracts';
import { useAuth } from '../../data/auth-api';
import { date, elapsed } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { resultText } from './backup';

/** Refetch period while a run is active, in case the live event stream is down (same idea as v0.8 V3). */
const FALLBACK_POLL_MS = 5000;

/** Trigger names shown in the heading and the run list. */
export const triggerNames: Record<BackupRun['trigger'], string> = { SCHEDULE: 'Schedule', MANUAL: 'Manual', RESTORE: 'Restore' };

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

/** One backup or restore run: steps with live progress, the log filtered by step, and Cancel for admins. */
export function BackupRunPage() {
  const { runId = '' } = useParams();
  const { mode } = usePreferences();
  const run = useQuery({
    queryKey: ['backup', mode, 'run', runId], queryFn: ({ signal }) => backupApi(mode).run(runId, signal),
    refetchInterval: query => query.state.data && activeRun(query.state.data) ? FALLBACK_POLL_MS : false,
  });
  return <>
    <BackLink to="/admin/system/backup?section=runs">Backup runs</BackLink>
    <QueryState query={run}>{run.data && <RunBody run={run.data}/>}</QueryState>
  </>;
}

/** Heading, step table and log of a loaded run. */
function RunBody({ run }: { run: BackupRun }) {
  const t = useT(), { mode } = usePreferences(), { isAdmin } = useAuth(), client = useQueryClient();
  const [step, setStep] = useState<BackupStep | null>(null);
  const active = activeRun(run);
  const cancel = useMutation({ mutationFn: () => backupApi(mode).cancel(run.id), onSuccess: () => { void client.invalidateQueries({ queryKey: ['backup'] }); } });
  const log = useRunLog((after, limit, signal) => backupApi(mode).logs(run.id, { after, limit }, signal), active, `${mode}:${run.id}`, run.id);
  const progress = useMemo(() => latestProgress(log.lines), [log.lines]);
  const shown = step ? log.lines.filter(line => line.step === step) : log.lines;
  return <>
    <PageHeading title={`${t(triggerNames[run.trigger])} ${t('run')} #${run.id.slice(-8)}`} description={<Facts items={[<>{t('Created')} <strong>{date(run.created_at)}</strong></>, run.restore?.backup && <>{t('backup')} <strong>{run.restore.backup}</strong></>]}/>}
      action={active && isAdmin && <Button variant="danger" busy={cancel.isPending} disabled={run.cancel_requested} onClick={() => cancel.mutate()}><Square size={14}/>{t(run.cancel_requested ? 'Stopping after this step…' : 'Cancel')}</Button>}/>
    {run.error && <Notice>{run.error.code}: {run.error.message}</Notice>}
    <ErrorBox error={cancel.error}/>
    <Panel title="Steps" description="Select a step to show only its log lines." action={<span className="row-actions"><Badge value={run.status}/>{run.started_at && <span className="muted text-sm">{elapsed(run.started_at, run.finished_at)}</span>}</span>}>
      <div className="table-wrap"><table className="backup-steps"><thead><tr><th>{t('Step')}</th><th>{t('Status')}</th><th>{t('Duration')}</th><th>{t('Result or progress')}</th></tr></thead>
        <tbody>{run.step_states.map(state => <tr key={state.type} className={state.type === step ? 'selected' : ''} onClick={() => setStep(current => current === state.type ? null : state.type)}>
          <td><button className="text-link" aria-pressed={state.type === step}>{t(stepNames[state.type])}</button></td>
          <td><Badge value={state.status}/></td>
          <td>{state.started_at ? elapsed(state.started_at, state.finished_at ?? null) : '—'}</td>
          <td className="text-sm">{state.error ?? (state.status === 'RUNNING' ? <span className="progress">{progress[state.type] ?? t('Working…')}</span> : resultText(state.result))}</td>
        </tr>)}</tbody></table></div>
    </Panel>
    <Panel title={step ? `${t('Log')}: ${t(stepNames[step])}` : 'Log'} action={step && <Button variant="secondary" onClick={() => setStep(null)}>{t('All steps')}</Button>}>
      <LogViewer lines={shown} error={log.error} loading={log.loading} active={active} fileName={`backup-${run.id}${step ? `-${step.toLowerCase()}` : ''}`} emptyText={step ? 'No log line for this step yet.' : 'No log line yet.'}/>
    </Panel>
  </>;
}
