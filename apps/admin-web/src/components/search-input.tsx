import { useEffect, useRef, useState, type InputHTMLAttributes } from 'react';

/** Quiet time after the last keystroke before the search runs. */
export const SEARCH_DELAY_MS = 300;

/**
 * Search box whose committed value lives outside, usually in the URL.
 *
 * The URL updates one beat after a keystroke. An input bound straight to it falls back to the old text in between, which
 * breaks input methods that compose accents, such as Vietnamese ones. The typed text therefore stays in this component and
 * is committed once the composition is over and typing pauses, or on Enter.
 * @param value Committed value; a change made elsewhere, such as the back button, replaces the typed text.
 * @param onCommit Receives the text to search for.
 */
export function SearchInput({ value, onCommit, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange'> & { value: string; onCommit: (text: string) => void }) {
  const [text, setText] = useState(value), [known, setKnown] = useState(value), [sent, setSent] = useState<string | null>(null);
  const composing = useRef(false), timer = useRef<number | undefined>(undefined), latest = useRef(onCommit);
  useEffect(() => { latest.current = onCommit; });
  useEffect(() => () => window.clearTimeout(timer.current), []);
  if (value !== known) {
    setKnown(value);
    setSent(null);
    // The echo of our own commit must not undo what was typed since.
    if (value !== sent) setText(value);
  }

  /** Commit the text now and drop the pending commit. */
  function commit(next: string) {
    window.clearTimeout(timer.current);
    if (next === value) return;
    setSent(next);
    latest.current(next);
  }
  /** Commit the text once typing pauses. */
  function schedule(next: string) {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => commit(next), SEARCH_DELAY_MS);
  }

  return <input {...props} value={text}
    onChange={event => { setText(event.target.value); if (!composing.current) schedule(event.target.value); }}
    onCompositionStart={() => { composing.current = true; window.clearTimeout(timer.current); }}
    onCompositionEnd={event => { composing.current = false; schedule(event.currentTarget.value); }}
    onKeyDown={event => { if (event.key === 'Enter' && !composing.current) commit(event.currentTarget.value); }}/>;
}
