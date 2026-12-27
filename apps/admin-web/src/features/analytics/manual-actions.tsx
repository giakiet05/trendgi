import { useState } from 'react';
import { reanalyzeTopicAction, renameTopicAction, useActions, useAnalyticsAction } from '../../data/analytics-api';
import type { DismissReason, HideReason, ManualAction, Topic } from '../../data/contracts';
import { topicName } from '../../data/topics';
import { Button, Empty, ErrorBox, Field, Modal, Panel, QueryState } from '../../components/ui';
import { date } from '../../lib/format';
import { PencilLine, Sparkles } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { useT } from '../../lib/i18n';

/** Choices of the topic Hide dialog as `[value, label]`. */
export const hideReasons: readonly (readonly [HideReason, string])[] = [['SPAM', 'Spam'], ['DUPLICATE', 'Duplicate'], ['OUT_OF_SCOPE', 'Out of scope'], ['OTHER', 'Other']];
/** Choices of the trend Dismiss dialog as `[value, label]`. */
export const dismissReasons: readonly (readonly [DismissReason, string])[] = [['FALSE_ALARM', 'False alarm'], ['NOT_AN_EVENT', 'Not an event'], ['DUPLICATE', 'Duplicate'], ['OTHER', 'Other']];

const reasonNames: Record<string, string> = Object.fromEntries([...hideReasons, ...dismissReasons]);
const actionNames: Record<string, string> = { HIDE: 'Hidden', UNHIDE: 'Unhidden', DISMISS: 'Dismissed', RESTORE: 'Restored', LABEL: 'Labelled', RENAME: 'Renamed', REANALYZE: 'Reanalysis requested', REINSTATE: 'Brought back', EDIT_EVENT: 'Development edited', DELETE_EVENT: 'Development deleted', RESTORE_EVENT: 'Development restored' };

/**
 * Human-readable name of a manual action reason.
 * @param reason Reason code such as `OUT_OF_SCOPE`.
 * @returns Its label, or the code itself when unknown.
 */
export function reasonName(reason: string | null | undefined): string {
  return reason ? reasonNames[reason] ?? reason : '—';
}

/**
 * Dialog asking why a manual action is taken: a reason select plus an optional note.
 * @param title Dialog title.
 * @param description Subject of the action.
 * @param reasons Reason choices; the first one is preselected.
 * @param confirmLabel Text of the confirm button.
 * @param busy Whether the action is being sent.
 * @param error Error of the last attempt, shown above the buttons.
 * @param onConfirm Called with the chosen reason and the note.
 * @param onClose Called when the dialog is dismissed or cancelled.
 */
export function ReasonModal<R extends string>({ title, description, reasons, confirmLabel, busy, error, onConfirm, onClose }: {
  title: string; description: string; reasons: readonly (readonly [R, string])[]; confirmLabel: string; busy: boolean; error: unknown;
  onConfirm: (reason: R, note: string) => void; onClose: () => void;
}) {
  const t = useT();
  const [reason, setReason] = useState<R>(reasons[0][0]), [note, setNote] = useState('');
  return <Modal open onOpenChange={open => { if (!open) onClose(); }} title={title} description={description}>
    <div className="form-grid">
      <Field label="Reason"><select value={reason} onChange={event => setReason(event.target.value as R)}>{reasons.map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}</select></Field>
      <Field label="Note" hint="Optional. Kept in the action history."><textarea rows={3} maxLength={500} value={note} onChange={event => setNote(event.target.value)}/></Field>
    </div>
    {Boolean(error) && <ErrorBox error={error}/>}
    <div className="form-actions">
      <Button variant="secondary" disabled={busy} onClick={onClose}>{t('Cancel')}</Button>
      <Button variant="danger" busy={busy} onClick={() => onConfirm(reason, note)}>{t(confirmLabel)}</Button>
    </div>
  </Modal>;
}

/**
 * Short text of a state stored before or after an action: primitive fields of an object, or the value itself.
 * @param value State snapshot from the action log.
 * @returns Text such as "status: RISING", or an em dash when empty.
 */
export function stateText(value: unknown): string {
  if (value == null || value === '') return '—';
  if (typeof value !== 'object') return String(value);
  const parts = Object.entries(value as Record<string, unknown>).filter(([, field]) => field != null && field !== '' && typeof field !== 'object').map(([key, field]) => `${key}: ${String(field)}`);
  return parts.length ? parts.join(', ') : '—';
}

/** Rows of the action history table, newest first as returned by the backend. */
function ActionRows({ actions }: { actions: ManualAction[] }) {
  const t = useT();
  if (!actions.length) return <Empty title="No manual actions" description="Hide, dismiss and label actions on this record appear here."/>;
  return <div className="table-wrap"><table><thead><tr><th>{t('When')}</th><th>{t('Action')}</th><th>{t('Reason')}</th><th>{t('Note')}</th><th>{t('Before')}</th><th>{t('After')}</th></tr></thead><tbody>
    {actions.map(action => <tr key={action.id}>
      <td className="nowrap">{date(action.at)}</td>
      <td>{t(actionNames[action.action.toUpperCase()] ?? action.action)}</td>
      <td>{t(reasonName(action.reason))}</td>
      <td>{action.note || <span className="muted">—</span>}</td>
      <td className="muted">{stateText(action.before)}</td>
      <td>{stateText(action.after)}</td>
    </tr>)}
  </tbody></table></div>;
}

/** History panel of manual actions on a topic or trend; live mode only because demo actions are not logged. @param subjectId Topic or trend identifier. */
export function ActionHistory({ subjectId }: { subjectId: string }) {
  const { mode } = usePreferences(), query = useActions(subjectId);
  if (mode !== 'hybrid') return null;
  return <Panel title="History" description="Manual actions on this record, newest first. Nothing is deleted; every action can be undone.">
    <QueryState query={query}>{query.data && <ActionRows actions={query.data}/>}</QueryState>
  </Panel>;
}

/** Rename button of a topic with its dialog; a trend shows the name of its topic, so its page uses the same one. @param topic Topic to rename. */
export function RenameTopic({ topic }: { topic: Pick<Topic, 'id' | 'name' | 'name_override'> }) {
  const t = useT(), rename = useAnalyticsAction(), [open, setOpen] = useState(false), [value, setValue] = useState('');
  const save = (name: string | null) => rename.mutate(renameTopicAction(topic.id, name), { onSuccess: () => setOpen(false) });
  return <>
    <Button variant="secondary" onClick={() => { setValue(topicName(topic)); rename.reset(); setOpen(true); }}><PencilLine size={13}/>{t('Rename')}</Button>
    <Modal open={open} onOpenChange={setOpen} title="Rename this topic" description="Your name is shown everywhere, also on its trends, instead of the generated one. The change is kept in the history.">
      <Field label="New name"><input value={value} maxLength={160} onChange={event => setValue(event.target.value)}/></Field>
      <ErrorBox error={rename.error}/>
      <div className="form-actions">
        {topic.name_override && <Button variant="secondary" disabled={rename.isPending} onClick={() => save(null)}>{t('Use the generated name')}</Button>}
        <Button busy={rename.isPending} disabled={!value.trim()} onClick={() => save(value)}>{t('Save name')}</Button>
      </div>
    </Modal>
  </>;
}

/** Button asking the next run to write the topic again; its name, identity and domain stay locked. @param topic Topic to analyze. */
export function ReanalyzeTopic({ topic }: { topic: Pick<Topic, 'id' | 'reanalyze_requested_at'> }) {
  const t = useT(), reanalyze = useAnalyticsAction(), requestedAt = topic.reanalyze_requested_at;
  return <>
    <Button variant="secondary" disabled={Boolean(requestedAt)} busy={reanalyze.isPending} title={requestedAt ? t('Requested {time}; runs on the next pipeline run.', { time: date(requestedAt) }) : undefined}
      onClick={() => reanalyze.mutate(reanalyzeTopicAction(topic.id))}><Sparkles size={13}/>{t(requestedAt ? 'Reanalysis requested' : 'Reanalyze')}</Button>
    <ErrorBox error={reanalyze.error}/>
  </>;
}
