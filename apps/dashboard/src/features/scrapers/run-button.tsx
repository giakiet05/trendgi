import { useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router';
import { Play } from 'lucide-react';
import { v7 as uuid } from 'uuid';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { sourceNames, type Source } from '../../data/contracts';
import { Button, ErrorBox, Modal, Notice } from '../../components/ui';

/** Submit one explicit intent; an uncertain network result retains its UUIDv7 key. */
export function RunButton({ source, disabled = false }: { source: Source; disabled?: boolean }) {
  const { mode } = usePreferences(), [open, setOpen] = useState(false), key = useRef<string | null>(null), navigate = useNavigate(), client = useQueryClient();
  const mutation = useMutation({ mutationFn: () => { key.current ||= uuid(); return scraperApi(mode).start(source, key.current); }, onSuccess: run => { key.current = null; setOpen(false); void client.invalidateQueries({ queryKey:['scraper',mode] }); navigate(`/admin/runs/${run.id}`); } });
  return <><Button disabled={disabled} onClick={() => setOpen(true)}><Play size={14}/>Run now</Button><Modal open={open} onOpenChange={value => { if (!mutation.isPending) setOpen(value); }} title={`Run ${sourceNames[source]}?`} description="The backend uses the configuration and all active seeds/keywords at the time the command is accepted."><Notice>{mode === 'demo' ? 'This only simulates a collection run in your browser.' : 'This is a real collection command. Collected items will be published to Kafka.'}</Notice><p className="body-copy">Each source can have at most one queued or active run. Open the run details to track its result.</p><ErrorBox error={mutation.error}/>{mutation.error && <p className="muted text-sm">Submitting again from this dialog retains the key, so the backend can identify an already accepted command.</p>}<div className="form-actions"><Button variant="secondary" disabled={mutation.isPending} onClick={() => setOpen(false)}>Close</Button><Button busy={mutation.isPending} onClick={() => mutation.mutate()}>{mutation.error ? 'Check command again' : mode === 'demo' ? 'Simulate run' : 'Confirm run'}</Button></div></Modal></>;
}
