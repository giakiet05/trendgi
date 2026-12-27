import { useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router';
import { Play } from 'lucide-react';
import { v7 as uuid } from 'uuid';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { sourceNames, runScopeNames, type QueueStatus, type RunTargetScope, type Source } from '../../data/contracts';
import { Button, ErrorBox, Field, Modal, Notice } from '../../components/ui';
import { number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/**
 * Submit one explicit intent; an uncertain network result retains its UUIDv7 key.
 *
 * @param source Source to run.
 * @param disabled The source is off or already running.
 * @param queue Queue status of a source crawled in batches, to say that a manual run covers everything at once.
 */
export function RunButton({ source, disabled = false, queue }: { source: Source; disabled?: boolean; queue?: QueueStatus | null }) {
  const t = useT(), { mode } = usePreferences(), [open, setOpen] = useState(false), [scope, setScope] = useState<RunTargetScope>(source === 'news' ? 'SEEDS' : 'ALL'), keys = useRef<Partial<Record<RunTargetScope, string>>>({}), navigate = useNavigate(), client = useQueryClient();
  const mutation = useMutation({ mutationFn: () => { const key = keys.current[scope] ||= uuid(); return scraperApi(mode).start(source, key, scope); }, onSuccess: run => { delete keys.current[scope]; setOpen(false); void client.invalidateQueries({ queryKey:['scraper',mode] }); navigate(`/admin/scrapers/runs/${run.id}`); } });
  return <><Button disabled={disabled} onClick={() => setOpen(true)}><Play size={14}/>{t('Run now')}</Button><Modal open={open} onOpenChange={value => { if (!mutation.isPending) setOpen(value); }} title={t('Run {source}?', { source: sourceNames[source] })} description="The backend freezes the configuration and active targets in the selected scope when the command is accepted."><Notice>{t(mode === 'demo' ? 'This only simulates a collection run in your browser.' : 'This is a real collection command. Collected items will be published to Kafka.')}</Notice>{queue && <p className="body-copy">{t('This crawls every active target in one run: {seeds} seeds and {keywords} keywords. The queue starts no batch of this source until it ends.', { seeds: number(queue.seeds.active), keywords: number(queue.keywords.active) })}</p>}{source === 'news' ? <p className="body-copy">{t('News collects seed publishers and RSS feeds. Keyword collection is unavailable.')}</p> : <Field label="Collect targets"><select value={scope} disabled={mutation.isPending} onChange={event => { setScope(event.target.value as RunTargetScope); mutation.reset(); }}>{(['ALL', 'SEEDS', 'KEYWORDS'] as const).map(value => <option key={value} value={value}>{t(runScopeNames[value])}</option>)}</select></Field>}<p className="body-copy">{t('Each source can have at most one queued or active run. Open the run details to track its result.')}</p><ErrorBox error={mutation.error}/>{mutation.error && <p className="muted text-sm">{t('Retrying the same scope retains its command key. A different scope starts a separate request.')}</p>}<div className="form-actions"><Button variant="secondary" disabled={mutation.isPending} onClick={() => setOpen(false)}>{t('Close')}</Button><Button busy={mutation.isPending} onClick={() => mutation.mutate()}>{t(mutation.error ? 'Check command again' : mode === 'demo' ? 'Simulate run' : 'Confirm run')}</Button></div></Modal></>;
}
