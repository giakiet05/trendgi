/** One of the three parts MATCH_TOPICS works in, with its counters in display order. */
export interface MatchingPart { title: string; counters: [label: string, value: number][] }

/**
 * Split the counters of MATCH_TOPICS into its three parts; the stored totals hold both passes over clusters.
 *
 * @param counts Counters of the step.
 * @returns The parts and the counters that belong to none, or null for a run made before the passes were counted apart.
 */
export function matchingParts(counts: Record<string, number>): { parts: MatchingPart[]; rest: Record<string, number> } | null {
  if (counts.regroup_documents == null || counts.regroup_created == null) return null;
  const passes = [['Joined to a topic', 'clusters_joined', 'regroup_joined'], ['New topics', 'topics_created', 'regroup_created'],
    ['Dropped', 'clusters_dropped', 'regroup_dropped'], ['Skipped (LLM failed)', 'clusters_skipped', 'regroup_skipped']] as const;
  const shown = new Set<string>([...passes.flatMap(([, total, second]) => [total, second]), 'regroup_documents', 'regroup_clusters', 'regroup_asked']);
  return {
    parts: [
      { title: 'Main clusters', counters: passes.map(([label, total, second]) => [label, (counts[total] ?? 0) - (counts[second] ?? 0)]) },
      { title: 'Regroup leftover posts', counters: [['Posts clustered again', counts.regroup_documents], ['Clusters found', counts.regroup_clusters ?? 0], ['Clusters judged', counts.regroup_asked ?? 0]] },
      { title: 'Clusters just regrouped', counters: passes.map(([label, , second]) => [label, counts[second] ?? 0]) },
    ],
    rest: Object.fromEntries(Object.entries(counts).filter(([key]) => !shown.has(key))),
  };
}
