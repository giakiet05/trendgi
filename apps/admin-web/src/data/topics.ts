import type { Topic, Trend } from './contracts';

/** The name shown for a topic: the user's, otherwise its locked one. */
export function topicName(topic: Pick<Topic, 'name' | 'name_override'>): string { return topic.name_override || topic.name; }

/** Effective domain of a topic: the user's choice, otherwise the LLM's; null while unclassified. */
export function topicDomain(topic: Pick<Topic, 'domain' | 'domain_override'>) { return topic.domain_override?.value ?? topic.domain; }

/** A trend is open while it rises or falls. */
export function isOpenTrend(trend: Pick<Trend, 'status'>): boolean { return ['EMERGING', 'RISING', 'FALLING'].includes(trend.status); }

/** Posts of a topic per day, oldest first. */
export function dailyTotals(topic: Pick<Topic, 'daily'>): number[] {
  return topic.daily.map(entry => Object.values(entry.counts).reduce((sum, value) => sum + (value ?? 0), 0));
}
