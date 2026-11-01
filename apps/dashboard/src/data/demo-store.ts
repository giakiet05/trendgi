import { v7 as uuid } from 'uuid';
import { createDemoState } from './fixtures';
import { sources, type DemoState, type ProcessingRun } from './contracts';

const storageKey = 'thesis.dashboard.demo.v1';
let cached: DemoState | undefined;
let storageWarning: string | null = null;
const listeners = new Set<() => void>();
export const processingSteps = ['VALIDATE', 'QUALITY_FILTER', 'PERSIST_ITEMS', 'EMBED', 'CLUSTER', 'MATCH_TOPICS', 'EVALUATE_TRENDS', 'ANALYZE'];

/** Validate persisted demo structure before accepting a browser-controlled snapshot. */
function validState(value: unknown): value is DemoState {
  if (!value || typeof value !== 'object') return false;
  const record = value as Record<string, unknown>;
  return record.version === 1 && typeof record.updated_at === 'string' && ['configs', 'seeds', 'keywords', 'runs', 'topics', 'trends', 'items', 'processorConfigs', 'processingRuns'].every(key => Array.isArray(record[key])) &&
    (record.configs as DemoState['configs']).length === 4 && (record.configs as DemoState['configs']).every(c => c && sources.includes(c.source) && typeof c.revision === 'number' && c.schedule && typeof c.schedule.timezone === 'string') &&
    (record.topics as DemoState['topics']).every(t => t && typeof t.name === 'string' && Array.isArray(t.observations)) &&
    (record.trends as DemoState['trends']).every(t => t && typeof t.title === 'string' && Array.isArray(t.observations)) &&
    (record.items as DemoState['items']).every(t => t && typeof t.id === 'string' && Array.isArray(t.observations));
}

/** Return a stable external-store snapshot, recovering safely from damaged storage. */
export function demoSnapshot(): DemoState {
  if (cached) return cached;
  try {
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
  try { localStorage.setItem(storageKey, JSON.stringify(next)); } catch { storageWarning = 'Could not save demo data. Changes apply for this session only.'; }
  listeners.forEach(listener => listener());
}

/** Replace only synthetic records and notify all subscribed views. */
export function resetDemo(): void { cached = createDemoState(); storageWarning = null; updateDemo(() => {}); }

/** Expose a recoverable storage warning without hiding failures. */
export function demoStorageWarning(): string | null { return storageWarning; }

/** Read the latest failed attempt and resume that step without rewriting history. */
export function resumeProcessing(id: string): void {
  updateDemo(state => {
    const run = state.processingRuns.find(r => r.id === id);
    if (!run || (run.status !== 'FAILED' && run.status !== 'UNKNOWN')) throw new Error('Only interrupted or failed demo runs can be resumed.');
    const step = run.current_step || processingSteps[0];
    const number = Math.max(0, ...run.step_attempts.filter(a => a.step === step).map(a => a.attempt_number)) + 1;
    run.status = 'RUNNING'; run.error = null; run.completed_at = null; run.current_step = step;
    run.step_attempts.push({ id: uuid(), step, attempt_number: number, status: 'RUNNING', started_at: new Date().toISOString(), completed_at: null, error: null });
  });
}

/** Create an independent synthetic run using a frozen config snapshot. */
export function startProcessing(configId: string): string {
  const id = uuid();
  updateDemo(state => {
    const config = state.processorConfigs.find(c => c.id === configId);
    if (!config) throw new Error('Processor configuration not found.');
    if (state.processingRuns.some(r => r.status === 'RUNNING' || r.status === 'QUEUED')) throw new Error('A demo pipeline is already running.');
    const now = new Date().toISOString();
    state.processingRuns.unshift({ id, processor_config_id: configId, config_revision: config.revision, config_snapshot: structuredClone(config), batch_id: uuid(), status: 'RUNNING', trigger: 'MANUAL', current_step: processingSteps[0], created_at: now, completed_at: null, offsets: sources.map(source => ({ topic: `raw-${source}`, partition: 0, start_offset: 2000, last_offset: 2249 })), step_attempts: [{ id: uuid(), step: processingSteps[0], attempt_number: 1, status: 'RUNNING', started_at: now, completed_at: null, error: null }], item_counts: { input: 1000, accepted: 0, rejected: 0 }, output_counts: null, error: null });
  });
  return id;
}

/** Advance one synthetic pipeline step when its illustrative work duration elapses. */
function advanceProcessing(run: ProcessingRun, now: number): boolean {
  const attempt = run.step_attempts.at(-1);
  if (run.status !== 'RUNNING' || !attempt || now - Date.parse(attempt.started_at) < 1800) return false;
  attempt.status = 'COMPLETED'; attempt.completed_at = new Date(now).toISOString();
  const nextIndex = processingSteps.indexOf(attempt.step) + 1;
  if (nextIndex >= processingSteps.length) { run.status = 'COMPLETED'; run.completed_at = new Date(now).toISOString(); run.current_step = null; run.output_counts = { topics: 6, trends: 3 }; }
  else { run.current_step = processingSteps[nextIndex]; run.step_attempts.push({ id: uuid(), step: run.current_step, attempt_number: 1, status: 'RUNNING', started_at: new Date(now).toISOString(), completed_at: null, error: null }); }
  if (nextIndex >= 2) run.item_counts = { input: 1000, accepted: 850, rejected: 150 };
  return true;
}

/** Advance active demo commands; callers pause this clock when the page is hidden. */
export function advanceDemo(now = Date.now()): void {
  const current = demoSnapshot();
  if (!current.runs.some(r => r.status === 'QUEUED' || r.status === 'RUNNING') && !current.processingRuns.some(r => r.status === 'RUNNING')) return;
  updateDemo(state => {
    for (const run of state.runs) {
      const age = now - Date.parse(run.requested_at);
      if (run.status === 'QUEUED' && age >= 1000) { run.status = 'RUNNING'; run.started_at = new Date(now).toISOString(); }
      if (run.status === 'RUNNING' && age >= 5000) { run.status = 'COMPLETED'; run.finished_at = new Date(now).toISOString(); run.health_status = 'HEALTHY'; run.counts.items_published = run.counts.targets_requested * 7; }
    }
    state.processingRuns.forEach(run => advanceProcessing(run, now));
  });
}
