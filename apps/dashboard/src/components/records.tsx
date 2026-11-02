import type { MouseEvent, ReactNode } from 'react';
import { useNavigate } from 'react-router';

/** Require either a detail destination or a local editor action for a record. */
type RecordAction = { to: string; onOpen?: never } | { to?: never; onOpen: () => void };
type RecordProps = RecordAction & { children: ReactNode; className?: string };

/** Open a record on a plain click while preserving controls, links, and text selection. */
function useRecordActivation(action: RecordAction) {
  const navigate = useNavigate();
  return (event: MouseEvent<HTMLElement>) => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (event.target instanceof Element && event.target.closest('a, button, input, select, textarea, label, summary, [role="button"], [role="link"], [contenteditable]')) return;
    if (window.getSelection()?.toString()) return;
    if (action.to !== undefined) navigate(action.to);
    else action.onOpen();
  };
}

/** Make a table record clickable; its nested title link/button remains the keyboard entry. */
export function RecordRow({ children, className = '', ...action }: RecordProps) {
  const activate = useRecordActivation(action);
  return <tr className={`record-row ${className}`} onClick={activate}>{children}</tr>;
}

/** Make a card clickable without nesting or overriding its native links and controls. */
export function RecordCard({ children, className = '', as: Surface = 'article', ...action }: RecordProps & { as?: 'article' | 'div' }) {
  const activate = useRecordActivation(action);
  return <Surface className={`record-card ${className}`} onClick={activate}>{children}</Surface>;
}
