import { useSearchParams } from 'react-router';
import { useSyncExternalStore } from 'react';

/** Subscribe to browser visibility so polling stops immediately in hidden tabs. */
function subscribeVisibility(listener: () => void) { document.addEventListener('visibilitychange', listener); return () => document.removeEventListener('visibilitychange', listener); }
/** Return true only while the current document is visible. */
export function useVisible() { return useSyncExternalStore(subscribeVisibility, () => !document.hidden, () => true); }

/** Keep filters and pagination shareable and reset the page when a filter changes. */
export function useFilters() {
  const [params, setParams] = useSearchParams();
  return { params, set: (key: string, value: string) => setParams(previous => {
    const next = new URLSearchParams(previous);
    if (value) next.set(key, value); else next.delete(key);
    if (key !== 'page') next.delete('page');
    return next;
  }), clear: () => setParams({}) };
}
