import { createDemoState } from './fixtures';
import { isActiveRun, sources, type DemoState } from './contracts';
import { advanceDemoRun } from './demo-pipeline';

const storageKey = 'thesis.dashboard.demo.v12';
// Older stores used retired Processor shapes; they are dropped instead of being reported as damaged.
const retiredStorageKeys = ['thesis.dashboard.demo.v1', 'thesis.dashboard.demo.v2', 'thesis.dashboard.demo.v3', 'thesis.dashboard.demo.v4', 'thesis.dashboard.demo.v5', 'thesis.dashboard.demo.v6', 'thesis.dashboard.demo.v7', 'thesis.dashboard.demo.v8', 'thesis.dashboard.demo.v9', 'thesis.dashboard.demo.v10'];
let cached: DemoState | undefined;
let storageWarning: string | null = null;
const listeners = new Set<() => void>();

/** Validate persisted demo structure before accepting a browser-controlled snapshot. */
function validState(value: unknown): value is DemoState {
  if (!value || typeof value !== 'object') return false;
  const record = value as Record<string, unknown>;
  return record.version === 7 && typeof record.updated_at === 'string' && ['configs', 'seeds', 'keywords', 'runs', 'topics', 'trends', 'items', 'pipelineRuns', 'proposals'].every(key => Array.isArray(record[key])) &&
    (record.configs as DemoState['configs']).length === sources.length && (record.configs as DemoState['configs']).every(c => c && sources.includes(c.source) && typeof c.revision === 'number' && c.schedule && typeof c.schedule.timezone === 'string') &&
    (record.topics as DemoState['topics']).every(t => t && typeof t.name === 'string' && typeof t.size === 'number' && [t.observations, t.events, t.daily, t.representative_ids, t.sample_ids, t.facets].every(Array.isArray)) &&
    (record.trends as DemoState['trends']).every(t => t && typeof t.started_at === 'string' && Array.isArray(t.observations)) &&
    (record.items as DemoState['items']).every(t => t && typeof t.id === 'string' && Array.isArray(t.observations));
}

/** Return a stable external-store snapshot, recovering safely from damaged storage. */
export function demoSnapshot(): DemoState {
  if (cached) return cached;
  try {
    retiredStorageKeys.forEach(key => localStorage.removeItem(key));
    const stored = localStorage.getItem(storageKey);
    if (stored) { const parsed: unknown = JSON.parse(stored); if (validState(parsed)) { cached = parsed; return cached; } storageWarning = 'The saved demo data was invalid. A new dataset has been created.'; }
  } catch { storageWarning = 'Browser storage is unavailable. Demo changes apply for this session only.'; }
  cached = createDemoState();
  try { localStorage.setItem(storageKey, JSON.stringify(cached)); } catch { storageWarning = 'Could not save demo data. Detail links remain stable for this session only.'; }
  return cached;
}

/** Subscribe React views to demo mutations; return the matching unsubscribe. */
export function subscribeDemo(listener: () => void): () => void { listeners.add(listener); return () => { listeners.delete(listener); }; }

/** Persist only namespaced synthetic state; live API data never enters this store. */
export function updateDemo(change: (state: DemoState) => void): void {
  const next = structuredClone(demoSnapshot());
  change(next); next.updated_at = new Date().toISOString(); cached = next;
  try { localStorage.setItem(storageKey, JSON.stringify(next)); retiredStorageKeys.forEach(key => localStorage.removeItem(key)); } catch { storageWarning = 'Could not save demo data. Changes apply for this session only.'; }
  listeners.forEach(listener => listener());
}

/** Replace only synthetic records and notify all subscribed views. */
export function resetDemo(): void { cached = createDemoState(); storageWarning = null; updateDemo(() => {}); }

/** Expose a recoverable storage warning without hiding failures. */
export function demoStorageWarning(): string | null { return storageWarning; }

/** Advance active demo commands; callers pause this clock when the page is hidden. */
export function advanceDemo(now = Date.now()): void {
  const current = demoSnapshot();
  if (!current.runs.some(r => r.status === 'QUEUED' || r.status === 'RUNNING') && !current.pipelineRuns.some(r => isActiveRun(r.status) && r.status !== 'PAUSED')) return;
  updateDemo(state => {
    state.pipelineRuns.forEach(run => advanceDemoRun(run, now));
    for (const run of state.runs) {
      const age = now - Date.parse(run.requested_at);
      if (run.status === 'QUEUED' && age >= 1000) { run.status = 'RUNNING'; run.started_at = new Date(now).toISOString(); }
      if (run.status === 'RUNNING' && age >= 5000) { run.status = 'COMPLETED'; run.finished_at = new Date(now).toISOString(); run.health_status = 'HEALTHY'; run.counts.items_published = run.counts.targets_requested * 7; }
    }
  });
}
