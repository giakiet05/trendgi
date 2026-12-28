import { describe, expect, it } from 'vitest';
import { matchingParts } from './matching-parts';

describe('parts of the matching step', () => {
  it('takes the second pass out of the totals and keeps the other counters', () => {
    const found = matchingParts({ clusters_joined: 10, clusters_dropped: 6, topics_created: 5, regroup_documents: 900, regroup_clusters: 8, regroup_asked: 7, regroup_joined: 1, regroup_created: 3, regroup_dropped: 3, regroup_skipped: 0, candidate_topics: 40 });
    expect(found?.parts.map(part => part.counters.map(([, value]) => value))).toEqual([[9, 2, 3, 0], [900, 8, 7], [1, 3, 3, 0]]);
    expect(found?.rest).toEqual({ candidate_topics: 40 });
  });

  it('leaves runs without separate counters alone', () => {
    expect(matchingParts({ clusters_joined: 10, regroup_clusters: 8, regroup_asked: 7 })).toBeNull();
  });
});
