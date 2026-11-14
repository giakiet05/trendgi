import { describe, expect, it } from 'vitest';
import type { ScraperRun, ScraperSummary } from '../../data/contracts';
import { sourceHealth } from './tiles';

/** Build a summary with a completed, healthy last run unless overridden. */
function summary(overrides: Partial<ScraperSummary> = {}, run: Partial<ScraperRun> | null = {}): ScraperSummary {
  const lastRun = run === null ? null : {
    id: 'run', command_id: 'cmd', scraper_poll_id: 'poll', source: 'threads', trigger: 'MANUAL', status: 'COMPLETED', health_status: 'HEALTHY',
    config_revision: 1, requested_at: '2026-11-13T00:00:00Z', started_at: '2026-11-13T00:00:01Z', finished_at: '2026-11-13T00:03:00Z',
    counts: { targets_requested: 3, targets_failed: 0, items_published: 74 }, error: null, ...run,
  } as ScraperRun;
  return { source: 'threads', is_configured: true, is_enabled: true, schedule: null, revision: 1, service_status: 'READY', last_run: lastRun, ...overrides };
}

describe('source health verdict', () => {
  it('is ready when the service is ready and the latest run completed healthily', () => {
    expect(sourceHealth(summary())).toEqual({ tone: 'green', label: 'Ready' });
    expect(sourceHealth(summary({}, null)).label).toBe('Ready · no runs yet');
  });
  it('puts configuration and reachability before anything else', () => {
    expect(sourceHealth(summary({ is_configured: false, service_status: 'UNREACHABLE' })).label).toBe('Not configured');
    expect(sourceHealth(summary({ service_status: 'UNREACHABLE' }, { status: 'RUNNING' }))).toEqual({ tone: 'red', label: 'Service unreachable' });
  });
  it('shows an active run before a disabled configuration or a degraded result', () => {
    expect(sourceHealth(summary({ is_enabled: false }, { status: 'RUNNING', health_status: null })).tone).toBe('blue');
    expect(sourceHealth(summary({ is_enabled: false })).label).toBe('Disabled');
  });
  it('reports the most severe outcome of the latest run', () => {
    expect(sourceHealth(summary({}, { status: 'FAILED', health_status: 'DEGRADED' })).label).toBe('Last run failed');
    expect(sourceHealth(summary({}, { health_status: 'DOWN' })).tone).toBe('red');
    expect(sourceHealth(summary({}, { health_status: 'DEGRADED' }))).toEqual({ tone: 'amber', label: 'Last run degraded' });
    expect(sourceHealth(summary({}, { status: 'UNKNOWN', health_status: null })).tone).toBe('amber');
  });
});
