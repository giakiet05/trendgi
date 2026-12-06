import { useSyncExternalStore } from 'react';

const KEY = 'thesis.dashboard.namespace';
const listeners = new Set<() => void>();

/** Read the stored namespace; storage may be unavailable (private mode), then nothing is selected. */
function read(): string | null { try { return sessionStorage.getItem(KEY) || null; } catch { return null; } }

let current = read();

/** Select which data the user pages read: null for live data, or a backtest series name (dev mode). */
export function setAnalyticsNamespace(value: string | null): void {
  current = value || null;
  try { if (current) sessionStorage.setItem(KEY, current); else sessionStorage.removeItem(KEY); } catch { /* the choice still applies to this page */ }
  listeners.forEach(listener => listener());
}

/** Subscribe to namespace changes. */
function subscribe(listener: () => void): () => void { listeners.add(listener); return () => { listeners.delete(listener); }; }

/** The selected backtest series name, or null for live data; kept for the browser tab across user pages. */
export function useAnalyticsNamespace(): string | null { return useSyncExternalStore(subscribe, () => current, () => null); }
