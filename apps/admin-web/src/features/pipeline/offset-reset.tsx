import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { History, RotateCcw } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { opsApi, type ResetRequest } from '../../data/ops-api';
import type { OffsetReset } from '../../data/contracts';
import { Button, Empty, ErrorBox, Field, Modal, Notice, Panel, QueryState, Time } from '../../components/ui';
import { number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Human label of a reset target. */
function targetLabel(reset: Pick<OffsetReset, 'target' | 'at'>): string {
  if (reset.target === 'earliest') return 'From the beginning';
  if (reset.target === 'latest') return 'Latest (skip backlog)';
  return reset.at ? `From ${new Date(reset.at).toLocaleString()}` : 'From a time';
}

/** Events read again (negative delta) or skipped (positive delta) by one partition of a reset. */
function deltaText(before: number, after: number): string {
  const delta = after - before;
  if (delta === 0) return 'no change';
  return delta < 0 ? `${number(-delta)} read again` : `${number(delta)} skipped`;
}

/**
 * Move where the next ingest run starts reading Kafka (plan v0.4 section 3.6): pick a time or a position,
 * preview the offsets per partition, then confirm. Old runs are never changed; re-read events are not duplicated.
 * @param disabled True while an ingest run is active; the server rejects resets then.
 */
export function OffsetResetPanel({ disabled }: { disabled: boolean }) {
  const t = useT(), { mode } = usePreferences(), client = useQueryClient();
  const [open, setOpen] = useState(false), [target, setTarget] = useState<ResetRequest['target']>('time'), [at, setAt] = useState(''), [reason, setReason] = useState('');
  const history = useQuery({ queryKey: ['pipeline', 'offset-resets'], queryFn: ({ signal }) => opsApi.resets(signal), enabled: mode === 'hybrid' });
  const request = (): ResetRequest => ({ target, at: target === 'time' && at ? new Date(at).toISOString() : null, reason });
  const preview = useMutation({ mutationFn: () => opsApi.previewReset(request()) });
  const create = useMutation({ mutationFn: () => opsApi.createReset(request()), onSuccess: () => {
    setOpen(false); preview.reset(); setReason('');
    void client.invalidateQueries({ queryKey: ['pipeline'] });
  } });
  /** Clear a stale preview whenever the choice changes. */
  function choose(next: ResetRequest['target']) { setTarget(next); preview.reset(); create.reset(); }
  if (mode === 'demo') return <Panel title="Kafka read point"><Notice>{t('Resetting the Kafka read point needs the live backend; demo data has no Kafka.')}</Notice></Panel>;
  const ready = target !== 'time' || Boolean(at);
  return <Panel title="Kafka read point" description="Where the next ingest run starts reading each raw topic."
    action={<Button variant="secondary" disabled={disabled} title={disabled ? t('Wait for the active ingest run to finish') : undefined} onClick={() => setOpen(true)}><RotateCcw size={15}/>{t('Reset read point')}</Button>}>
    <QueryState query={history}>{history.data && (history.data.length ? <div className="table-wrap"><table><thead><tr><th><History size={14}/> {t('Reset')}</th><th>{t('Target')}</th><th>{t('Effect')}</th><th>{t('Reason')}</th></tr></thead><tbody>
      {history.data.map(reset => <tr key={reset.id}><td className="nowrap"><Time value={reset.requested_at}/></td><td>{t(targetLabel(reset))}</td>
        <td className="muted">{reset.partitions.map(p => `${p.topic}/${p.partition}: ${deltaText(p.before, p.after)}`).join(' · ')}</td><td className="muted">{reset.reason || '—'}</td></tr>)}
    </tbody></table></div> : <Empty title="No resets yet" description="Ingest continues from the end of the last completed ingest run."/>)}</QueryState>
    <Modal open={open} onOpenChange={value => { setOpen(value); if (!value) { preview.reset(); create.reset(); } }} title="Reset Kafka read point" description="The next ingest run starts from here. Old runs are not changed, and events read again are not stored twice.">
      <div className="form-stack">
        <div className="row-actions" role="group" aria-label={t('Read from')}>
          <Button variant={target === 'time' ? 'primary' : 'secondary'} onClick={() => choose('time')}>{t('From a time')}</Button>
          <Button variant={target === 'earliest' ? 'primary' : 'secondary'} onClick={() => choose('earliest')}>{t('From the beginning')}</Button>
          <Button variant={target === 'latest' ? 'primary' : 'secondary'} onClick={() => choose('latest')}>{t('Latest')}</Button>
        </div>
        {target === 'time' && <Field label="Time" hint="When events entered Kafka, which is close to when they were collected, not when the posts were published."><input id="reset-at" type="datetime-local" value={at} onChange={e => { setAt(e.target.value); preview.reset(); }}/></Field>}
        {target === 'latest' && <Notice>{t('Skipped events are never processed. They stay in Kafka only until its retention removes them.')}</Notice>}
        <Field label="Reason (optional)"><input id="reset-reason" value={reason} maxLength={500} onChange={e => setReason(e.target.value)}/></Field>
        <ErrorBox error={preview.error ?? create.error}/>
        {preview.data && <div className="table-wrap"><table><thead><tr><th>{t('Topic')}</th><th>{t('Partition')}</th><th className="numeric">{t('Now')}</th><th className="numeric">{t('After')}</th><th>{t('Effect')}</th></tr></thead><tbody>
          {preview.data.partitions.map(p => <tr key={`${p.topic}-${p.partition}`}><td><code>{p.topic}</code></td><td>{p.partition}</td><td className="numeric">{number(p.before)}</td><td className="numeric">{number(p.after)}</td><td>{deltaText(p.before, p.after)}</td></tr>)}
        </tbody></table></div>}
        <div className="form-actions">
          <Button variant="secondary" disabled={!ready} busy={preview.isPending} onClick={() => preview.mutate()}>{t('Preview')}</Button>
          <Button disabled={!preview.data || create.isPending} busy={create.isPending} onClick={() => create.mutate()}>{t('Confirm reset')}</Button>
        </div>
      </div>
    </Modal>
  </Panel>;
}
