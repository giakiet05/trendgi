import { useEffect, useSyncExternalStore } from 'react';
import type { QueryClient } from '@tanstack/react-query';

/** Change notice pushed by the server over SSE (plan v0.6 round 2, ADR-0022); only `type` is always set. */
export interface LiveEvent { type: string; id?: string; source?: string; status?: string }

/** State of the event stream, shown in the top bar. */
export type LiveState = 'off' | 'connecting' | 'live' | 'reconnecting';

const EVENTS_URL = '/api/v1/admin/events';
const TERMINAL = new Set(['COMPLETED', 'FAILED', 'CANCELLED', 'UNKNOWN']);

let state: LiveState = 'off';
const stateListeners = new Set<() => void>();
const logListeners = new Map<string, Set<() => void>>();
const resyncListeners = new Set<() => void>();

/** Set the stream state and notify subscribers. */
function setState(next: LiveState) {
  if (state === next) return;
  state = next;
  stateListeners.forEach(listener => listener());
}

/** Current stream state for components. */
export function useLiveState(): LiveState {
  return useSyncExternalStore(listener => { stateListeners.add(listener); return () => { stateListeners.delete(listener); }; }, () => state, () => 'off');
}

/**
 * Call `listener` whenever the server announces new log lines of a run, and after every reconnect
 * (lines may have arrived while the stream was down).
 *
 * @param runId Run whose lines are watched.
 * @param listener Reads the next lines.
 * @returns Unsubscribe function.
 */
export function onRunLog(runId: string, listener: () => void): () => void {
  const listeners = logListeners.get(runId) ?? new Set();
  listeners.add(listener);
  logListeners.set(runId, listeners);
  resyncListeners.add(listener);
  return () => { listeners.delete(listener); resyncListeners.delete(listener); if (!listeners.size) logListeners.delete(runId); };
}

/**
 * Invalidate the queries one event affects. Keys follow the dashboard's query keys:
 * ['pipeline', …], ['scraper', …], ['analytics', …], ['backup', …], ['backend', …].
 *
 * @param client Query client of the app.
 * @param event Change notice from the server.
 */
export function applyEvent(client: QueryClient, event: LiveEvent): void {
  switch (event.type) {
    case 'pipeline.run':
      void client.invalidateQueries({ queryKey: ['pipeline'] });
      void client.invalidateQueries({ queryKey: ['overview'] });
      if (event.status && TERMINAL.has(event.status)) void client.invalidateQueries({ queryKey: ['analytics'] });
      return;
    case 'pipeline.schedule': case 'pipeline.config': case 'pipeline.backtest':
      void client.invalidateQueries({ queryKey: ['pipeline'] });
      return;
    case 'analytics':
      void client.invalidateQueries({ queryKey: ['analytics'] });
      return;
    case 'scraper.run': case 'scraper.config':
      void client.invalidateQueries({ queryKey: ['scraper'] });
      void client.invalidateQueries({ queryKey: ['overview'] });
      return;
    case 'backup.run': case 'backup.settings':
      void client.invalidateQueries({ queryKey: ['backup'] });
      return;
    case 'notify.settings':
      void client.invalidateQueries({ queryKey: ['notifications'] });
      return;
    case 'run.log':
      if (event.id) logListeners.get(event.id)?.forEach(listener => listener());
      return;
    case 'resync':
      resync(client);
      return;
  }
}

/** Reload everything shown: events may have been missed. */
function resync(client: QueryClient) {
  for (const key of ['pipeline', 'scraper', 'analytics', 'backend', 'overview', 'notifications']) void client.invalidateQueries({ queryKey: [key] });
  resyncListeners.forEach(listener => listener());
}

/**
 * Keep one event stream open while the dashboard shows live data, and turn its notices into query
 * invalidations. EventSource reconnects by itself; after a reconnect everything shown is reloaded once,
 * so changes made while the stream was down are not missed. There is no polling fallback.
 *
 * @param client Query client of the app.
 * @param enabled False in demo mode, which has no server.
 */
export function useLiveEvents(client: QueryClient, enabled: boolean): void {
  useEffect(() => {
    if (!enabled || typeof EventSource === 'undefined') { setState('off'); return; }
    setState('connecting');
    let opened = false;
    const source = new EventSource(EVENTS_URL);
    source.onmessage = message => {
      let event: LiveEvent;
      try { event = JSON.parse(message.data) as LiveEvent; } catch (error) { console.warn('ignored malformed live event', error); return; }
      if (event.type === 'ready') {
        if (opened) resync(client);
        opened = true;
        setState('live');
        return;
      }
      applyEvent(client, event);
    };
    source.onerror = () => { setState(source.readyState === EventSource.CLOSED ? 'off' : 'reconnecting'); void client.invalidateQueries({ queryKey: ['backend'] }); };
    return () => { source.close(); setState('off'); };
  }, [client, enabled]);
}

/** Polling period of a run detail page while the event stream cannot deliver its changes. */
export const FALLBACK_POLL_MS = 5000;

/**
 * Refetch interval of a run detail query: poll only while the run is active and the event stream is not
 * live (disconnected, reconnecting, or starved by the browser's per-domain HTTP/1.1 connection limit when
 * several tabs are open), so a page never freezes on a stale status.
 *
 * @param active Whether the run is still queued or running.
 * @param live Current state of the event stream.
 * @returns FALLBACK_POLL_MS, or false to rely on pushed events.
 */
export function fallbackPollInterval(active: boolean, live: LiveState): number | false {
  return active && live !== 'live' ? FALLBACK_POLL_MS : false;
}

/**
 * Current time that ticks every second while `active`, so running durations count up without a request.
 *
 * @param active Whether anything on screen is still running.
 * @returns Milliseconds since the epoch, refreshed each second while active.
 */
export function useNow(active: boolean): number {
  return useSyncExternalStore(listener => {
    if (!active) return () => {};
    const timer = setInterval(listener, 1000);
    return () => clearInterval(timer);
  }, () => (active ? Math.floor(Date.now() / 1000) * 1000 : 0), () => 0) || Date.now();
}
