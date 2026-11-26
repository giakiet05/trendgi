"""Merge guard of MATCH_TOPICS (`guard_merged_clusters`, plan v0.7 section 3.9, ADR-0026)."""

from __future__ import annotations

import unittest

from trend_processor.processing.matching import guard_merged_clusters

RECENT = {"labour": "2", "laos": "2"}


def items(prefix: str, count: int) -> set[str]:
    """Return content item IDs `prefix<n>`."""

    return {f"{prefix}{n}" for n in range(count)}


class MergeGuardTests(unittest.TestCase):
    """Only clusters holding a large part of two or more topics are split back."""

    def test_merged_cluster_hands_back_the_other_topic(self) -> None:
        """Items of the topic that did not get the cluster go back to it; others follow the match."""

        cluster = {0: items("w", 30) | items("l", 20) | items("n", 5)}
        topics = {"labour": items("w", 30), "laos": items("l", 20)}
        guarded = guard_merged_clusters(cluster, topics, {0: "labour"}, recency=RECENT, min_items=10, min_share=0.3)
        self.assertEqual(guarded, {0: dict.fromkeys(sorted(items("l", 20)), "laos")})

    def test_below_thresholds_nothing_moves(self) -> None:
        """A topic with too few items or too small a share of the cluster is not a merge."""

        cluster = {0: items("w", 30) | items("l", 9)}
        topics = {"labour": items("w", 30), "laos": items("l", 9)}
        self.assertEqual(guard_merged_clusters(cluster, topics, {0: "labour"}, recency=RECENT, min_items=10, min_share=0.1), {})
        cluster = {0: items("w", 80) | items("l", 15)}
        topics = {"labour": items("w", 80), "laos": items("l", 15)}
        self.assertEqual(guard_merged_clusters(cluster, topics, {0: "labour"}, recency=RECENT, min_items=10, min_share=0.3), {})

    def test_disabled_and_new_topic_cases(self) -> None:
        """0 disables the guard; a cluster that became a new topic hands both old topics their items."""

        cluster = {0: items("w", 20) | items("l", 20)}
        topics = {"labour": items("w", 20), "laos": items("l", 20)}
        self.assertEqual(guard_merged_clusters(cluster, topics, {0: "x"}, recency=RECENT, min_items=0, min_share=0.3), {})
        guarded = guard_merged_clusters(cluster, topics, {0: "new"}, recency=RECENT, min_items=10, min_share=0.3)
        self.assertEqual(set(guarded[0].values()), {"labour", "laos"})
        self.assertEqual(len(guarded[0]), 40)

    def test_item_follows_its_most_recent_topic(self) -> None:
        """An item listed by two merged topics belongs to the one that held it last."""

        shared = {"s0"}
        cluster = {0: items("w", 20) | items("l", 20) | shared}
        topics = {"labour": items("w", 20) | shared, "laos": items("l", 20) | shared}
        guarded = guard_merged_clusters(cluster, topics, {0: "labour"}, recency={"labour": "2", "laos": "1"},
                                        min_items=10, min_share=0.3)
        self.assertNotIn("s0", guarded[0])
        guarded = guard_merged_clusters(cluster, topics, {0: "labour"}, recency={"labour": "1", "laos": "2"},
                                        min_items=10, min_share=0.3)
        self.assertEqual(guarded[0]["s0"], "laos")

    def test_stale_topic_does_not_claim_items_that_moved_on(self) -> None:
        """A topic last seen long ago still lists old items, but they now belong to a newer topic."""

        cluster = {0: items("w", 30) | items("l", 20)}
        topics = {"labour": items("w", 30), "laos": items("l", 20), "old": items("l", 20)}
        guarded = guard_merged_clusters(cluster, topics, {0: "labour"}, recency={"labour": "3", "laos": "3", "old": "1"},
                                        min_items=10, min_share=0.3)
        self.assertEqual(set(guarded[0].values()), {"laos"})
        cluster = {0: items("w", 30) | items("l", 20)}
        topics = {"labour": items("w", 30) | items("l", 20), "old": items("l", 20)}
        self.assertEqual(guard_merged_clusters(cluster, topics, {0: "labour"}, recency={"labour": "3", "old": "1"},
                                               min_items=10, min_share=0.3), {})

if __name__ == "__main__":
    unittest.main()
