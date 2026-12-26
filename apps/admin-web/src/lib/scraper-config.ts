import type { ScraperConfig } from '../data/contracts';

/** Compare mutable values, ignoring metadata, object key order, and empty overrides. */
export function configFingerprint(config: ScraperConfig): string {
  const schedule=config.schedule;
  return JSON.stringify([config.is_enabled,schedule.is_enabled,schedule.timezone,schedule.anchor_time,schedule.interval_minutes,schedule.target_scope??'ALL',schedule.mode??null,Object.entries(config.runtime_overrides||{}).filter(([,value])=>value!=null).sort(([a],[b])=>a.localeCompare(b))]);
}

/** Represent stored override values as editable text without inventing defaults. */
export function overrideInputs(config: ScraperConfig): Record<string,string> {
  return Object.fromEntries(Object.entries(config.runtime_overrides||{}).map(([key,value])=>[key,String(value)]));
}
