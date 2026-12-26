import { useState } from 'react';
import { Power, PowerOff, Trash2, X } from 'lucide-react';
import { Button, ErrorBox, Modal } from '../../components/ui';
import { useT } from '../../lib/i18n';

/** Outcome of applying one action to several targets independently. */
export interface BulkOutcome { done: number; failed: number; error?: unknown }

/** Requests sent at once by a bulk action, so hundreds of targets do not flood the server. */
const BULK_PARALLEL = 10;

/**
 * Apply `action` to every item without stopping at the first failure, so one stale row does not block the rest.
 *
 * @param items Targets to change.
 * @param action Request for one target.
 * @returns How many succeeded and failed, with the first failure for display.
 */
export async function applyToEach<T>(items: T[], action: (item: T) => Promise<unknown>): Promise<BulkOutcome> {
  const results: PromiseSettledResult<unknown>[] = [];
  for (let start = 0; start < items.length; start += BULK_PARALLEL) results.push(...await Promise.allSettled(items.slice(start, start + BULK_PARALLEL).map(action)));
  const failures = results.filter((result): result is PromiseRejectedResult => result.status === 'rejected');
  return { done: results.length - failures.length, failed: failures.length, error: failures[0]?.reason };
}

/**
 * Toolbar shown while rows are selected: enable, disable or delete them all, or clear the selection.
 *
 * @param count Number of selected rows.
 * @param busy An action is running.
 * @param onAction Runs the chosen action on the selection (delete is confirmed by the caller).
 * @param onClear Clears the selection.
 */
export function BulkBar({ count, busy, onAction, onClear }: { count: number; busy: boolean; onAction: (action: 'enable' | 'disable' | 'delete') => void; onClear: () => void }) {
  const t = useT();
  if (count === 0) return null;
  return <div className="bulk-bar" role="toolbar" aria-label={t('Selected targets')}>
    <strong>{t('{count} selected', { count })}</strong>
    <Button variant="secondary" disabled={busy} onClick={() => onAction('enable')}><Power size={14}/>{t('Enable')}</Button>
    <Button variant="secondary" disabled={busy} onClick={() => onAction('disable')}><PowerOff size={14}/>{t('Disable')}</Button>
    <Button variant="danger" disabled={busy} onClick={() => onAction('delete')}><Trash2 size={14}/>{t('Delete')}</Button>
    <Button variant="ghost" disabled={busy} onClick={onClear}><X size={14}/>{t('Clear selection')}</Button>
  </div>;
}

/**
 * Confirmation before a permanent deletion, listing what will be removed.
 *
 * @param labels Names of the targets to delete; the dialog is closed when empty.
 * @param busy The deletion is running.
 * @param error Failure of the last attempt.
 * @param onConfirm Deletes the targets.
 * @param onCancel Closes without deleting.
 */
export function ConfirmDelete({ labels, busy, error, onConfirm, onCancel }: { labels: string[]; busy: boolean; error?: unknown; onConfirm: () => void; onCancel: () => void }) {
  const t = useT();
  return <Modal open={labels.length > 0} onOpenChange={open => { if (!open && !busy) onCancel(); }} title="Delete permanently?"
    description="Deleted targets are removed from every run and cannot be restored. Items already collected stay.">
    <ul className="confirm-list">{labels.slice(0, 10).map(label => <li key={label}>{label}</li>)}</ul>
    {labels.length > 10 && <p className="muted">{t('and {count} more', { count: labels.length - 10 })}</p>}
    <ErrorBox error={error}/>
    <div className="form-actions">
      <Button variant="secondary" disabled={busy} onClick={onCancel}>{t('Cancel')}</Button>
      <Button variant="danger" busy={busy} onClick={onConfirm}><Trash2 size={14}/>{t('Delete {count}', { count: labels.length })}</Button>
    </div>
  </Modal>;
}

/** Selected row IDs of the current page; selection outside the visible rows is dropped. */
export function useSelection(visibleIds: string[]) {
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const current = new Set([...selected].filter(id => visibleIds.includes(id)));
  return {
    selected: current,
    toggle: (id: string, on: boolean) => setSelected(previous => { const next = new Set(previous); if (on) next.add(id); else next.delete(id); return next; }),
    setAll: (on: boolean) => setSelected(on ? new Set(visibleIds) : new Set()),
    clear: () => setSelected(new Set()),
  };
}
