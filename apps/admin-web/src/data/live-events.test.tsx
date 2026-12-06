import { act, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { QueryClient } from '@tanstack/react-query';
import { applyEvent, fallbackPollInterval, FALLBACK_POLL_MS, onRunLog, useLiveEvents, useLiveState, type LiveEvent } from './live-events';

/** Minimal EventSource the tests drive by hand. */
class FakeEventSource {
  static last: FakeEventSource | null = null;
  static readonly CLOSED = 2;
  readyState = 1;
  onmessage: ((message: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  constructor(readonly url: string) { FakeEventSource.last = this; }
  emit(event: LiveEvent) { act(() => { this.onmessage?.({ data: JSON.stringify(event) }); }); }
  fail() { act(() => { this.onerror?.(); }); }
  close() { this.closed = true; }
}

/** Mount the stream and show its state. */
function Harness({ client, enabled = true }: { client: QueryClient; enabled?: boolean }) {
  useLiveEvents(client, enabled);
  return <p>{useLiveState()}</p>;
}

afterEach(() => { vi.unstubAllGlobals(); FakeEventSource.last = null; });

describe('event mapping', () => {
  it('invalidates the queries each event affects', () => {
    const client = new QueryClient();
    const spy = vi.spyOn(client, 'invalidateQueries');
    const keys = (event: LiveEvent) => { spy.mockClear(); applyEvent(client, event); return spy.mock.calls.map(call => call[0]?.queryKey); };
    expect(keys({ type: 'pipeline.run', id: 'r', status: 'RUNNING' })).toEqual([['pipeline'], ['overview']]);
    expect(keys({ type: 'pipeline.run', id: 'r', status: 'COMPLETED' })).toEqual([['pipeline'], ['overview'], ['analytics']]);
    expect(keys({ type: 'scraper.run', id: 's', source: 'news' })).toEqual([['scraper'], ['overview']]);
    expect(keys({ type: 'pipeline.schedule' })).toEqual([['pipeline']]);
    expect(keys({ type: 'analytics' })).toEqual([['analytics']]);
    expect(keys({ type: 'notify.settings' })).toEqual([['notifications']]);
    expect(keys({ type: 'resync' })).toEqual([['pipeline'], ['scraper'], ['analytics'], ['backend'], ['overview'], ['notifications']]);
    expect(keys({ type: 'unknown' })).toEqual([]);
  });

  it('wakes only the log readers of the announced run', () => {
    const client = new QueryClient(), a = vi.fn(), b = vi.fn();
    const stopA = onRunLog('run-a', a), stopB = onRunLog('run-b', b);
    applyEvent(client, { type: 'run.log', id: 'run-a' });
    expect(a).toHaveBeenCalledTimes(1);
    expect(b).not.toHaveBeenCalled();
    stopA(); stopB();
    applyEvent(client, { type: 'run.log', id: 'run-a' });
    expect(a).toHaveBeenCalledTimes(1);
  });
});

describe('event stream', () => {
  it('goes live on ready, reloads after a reconnect and closes on unmount', () => {
    vi.stubGlobal('EventSource', FakeEventSource);
    const client = new QueryClient();
    const spy = vi.spyOn(client, 'invalidateQueries');
    const reader = vi.fn();
    const stop = onRunLog('run-a', reader);
    const { unmount } = render(<Harness client={client}/>);
    const source = FakeEventSource.last!;
    expect(source.url).toBe('/api/v1/admin/events');
    expect(screen.getByText('connecting')).toBeTruthy();
    source.emit({ type: 'ready' });
    expect(screen.getByText('live')).toBeTruthy();
    expect(spy).not.toHaveBeenCalled();
    source.fail();
    expect(screen.getByText('reconnecting')).toBeTruthy();
    spy.mockClear();
    source.emit({ type: 'ready' });
    expect(screen.getByText('live')).toBeTruthy();
    expect(spy.mock.calls.map(call => call[0]?.queryKey)).toEqual([['pipeline'], ['scraper'], ['analytics'], ['backend'], ['overview'], ['notifications']]);
    expect(reader).toHaveBeenCalledTimes(1);
    unmount();
    expect(source.closed).toBe(true);
    stop();
  });

  it('opens nothing in demo mode', () => {
    vi.stubGlobal('EventSource', FakeEventSource);
    render(<Harness client={new QueryClient()} enabled={false}/>);
    expect(FakeEventSource.last).toBeNull();
    expect(screen.getByText('off')).toBeTruthy();
  });
});

describe('fallbackPollInterval', () => {
  it('polls an active run only while the stream is not live', () => {
    expect(fallbackPollInterval(true, 'live')).toBe(false);
    expect(fallbackPollInterval(false, 'reconnecting')).toBe(false);
    for (const state of ['off', 'connecting', 'reconnecting'] as const) expect(fallbackPollInterval(true, state)).toBe(FALLBACK_POLL_MS);
  });
});
