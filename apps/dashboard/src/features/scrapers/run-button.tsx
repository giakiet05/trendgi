import { useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router';
import { Play } from 'lucide-react';
import { v7 as uuid } from 'uuid';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { sourceNames, runScopeNames, type RunTargetScope, type Source } from '../../data/contracts';
import { Button, ErrorBox, Field, Modal, Notice } from '../../components/ui';

/** Submit one explicit intent; an uncertain network result retains its UUIDv7 key. */
export function RunButton({ source, disabled = false }: { source: Source; disabled?: boolean }) {
  const { mode } = usePreferences(), [open, setOpen] = useState(false), [scope, setScope] = useState<RunTargetScope>(source === 'news' ? 'SEEDS' : 'ALL'), keys = useRef<Partial<Record<RunTargetScope, string>>>({}), navigate = useNavigate(), client = useQueryClient();
  const mutation = useMutation({ mutationFn: () => { const key = keys.current[scope] ||= uuid(); return scraperApi(mode).start(source, key, scope); }, onSuccess: run => { delete keys.current[scope]; setOpen(false); void client.invalidateQueries({ queryKey:['scraper',mode] }); navigate(`/admin/scrapers/runs/${run.id}`); } });
  return <><Button disabled={disabled} onClick={() => setOpen(true)}><Play size={14}/>Run now</Button><Modal open={open} onOpenChange={value => { if (!mutation.isPending) setOpen(value); }} title={`Run ${sourceNames[source]}?`} description="The backend freezes the configuration and active targets in the selected scope when the command is accepted."><Notice>{mode === 'demo' ? 'This only simulates a collection run in your browser.' : 'This is a real collection command. Collected items will be published to Kafka.'}</Notice>{source === 'news' ? <p className="body-copy">News collects seed publishers and RSS feeds. Keyword collection is unavailable.</p> : <Field label="Collect targets"><select value={scope} disabled={mutation.isPending} onChange={event => { setScope(event.target.value as RunTargetScope); mutation.reset(); }}>{(['ALL', 'SEEDS', 'KEYWORDS'] as const).map(value => <option key={value} value={value}>{runScopeNames[value]}</option>)}</select></Field>}<p className="body-copy">Each source can have at most one queued or active run. Open the run details to track its result.</p><ErrorBox error={mutation.error}/>{mutation.error && <p className="muted text-sm">Retrying the same scope retains its command key. A different scope starts a separate request.</p>}<div className="form-actions"><Button variant="secondary" disabled={mutation.isPending} onClick={() => setOpen(false)}>Close</Button><Button busy={mutation.isPending} onClick={() => mutation.mutate()}>{mutation.error ? 'Check command again' : mode === 'demo' ? 'Simulate run' : 'Confirm run'}</Button></div></Modal></>;
}
