import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { isActiveRun, type RunControlAction, type ScraperRun } from '../../data/contracts';
import { Button, ErrorBox, Modal, Notice, Panel } from '../../components/ui';
import { useT } from '../../lib/i18n';

/** Control an existing execution without treating request acceptance as acknowledgment. */
export function RunControls({run}: {run: ScraperRun}) {
  const t = useT(), {mode} = usePreferences(), client = useQueryClient(), [confirmCancel, setConfirmCancel] = useState(false);
  const mutation = useMutation({
    mutationFn: (action: RunControlAction) => scraperApi(mode).control(run.id, action, run.control_revision || 0),
    onSuccess: saved => {
      client.setQueryData(['scraper',mode,'run',run.id], saved);
      setConfirmCancel(false);
    },
    onSettled: () => { void client.invalidateQueries({queryKey:['scraper',mode]}); },
  });
  const active = isActiveRun(run.status), canCancel = active && run.status !== 'CANCEL_REQUESTED';
  if (!active && run.status !== 'CANCELLED') return null;
  return <Panel title="Run controls">
    {run.status === 'PAUSED' && <Notice>{t('This run is paused and keeps its browser context, memory and source slot. Other sources can continue.')}</Notice>}
    {run.status.endsWith('_REQUESTED') && <Notice>{t('The request is pending. The scraper must finish its current bounded operation before confirming the change.')}</Notice>}
    <p className="body-copy">{t('Cancellation keeps items already published to Kafka and flushes completed items. A cancelled run cannot resume.')}</p>
    <div className="form-actions">
      {run.status === 'RUNNING' && <Button variant="secondary" disabled={mutation.isPending} onClick={() => mutation.mutate('pause')}>{t('Pause run')}</Button>}
      {run.status === 'PAUSED' && <Button disabled={mutation.isPending} onClick={() => mutation.mutate('resume')}>{t('Resume run')}</Button>}
      {canCancel && <Button variant="danger" disabled={mutation.isPending} onClick={() => setConfirmCancel(true)}>{t('Cancel run')}</Button>}
    </div>
    <ErrorBox error={mutation.error}/>
    <Modal open={confirmCancel} onOpenChange={value => {if (!mutation.isPending) setConfirmCancel(value);}} title="Cancel this run?" description="Stop collecting new items, finish bounded work in progress and retain published data. This run cannot resume after cancellation.">
      <ErrorBox error={mutation.error}/>
      <div className="form-actions"><Button variant="secondary" disabled={mutation.isPending} onClick={() => setConfirmCancel(false)}>{t('Keep run')}</Button><Button variant="danger" busy={mutation.isPending} onClick={() => mutation.mutate('cancel')}>{t('Confirm cancellation')}</Button></div>
    </Modal>
  </Panel>;
}
