"""Owner of an item several candidate topics list (`item_owners`, `owner_recency`; plan v0.7 section 3.11)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.matching import item_owners, shared_item_pairs
from trend_processor.rematch import owner_recency

T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)


class ItemOwnerTests(unittest.TestCase):
    """The id rule depends on topic IDs; the recent rule does not."""

    def test_id_rule_keeps_the_smallest_topic_id(self) -> None:
        """Without recency an item listed twice goes to the smallest topic ID, whatever its age."""

        topics = {"b-new": {"x", "y"}, "a-stale": {"x"}}
        self.assertEqual(item_owners(topics), {"x": "a-stale", "y": "b-new"})

    def test_recent_rule_follows_the_topic_seen_last(self) -> None:
        """With recency the topic seen last owns the item, and renaming the IDs changes nothing."""

        recency = {"b-new": "2026-11-02", "a-stale": "2026-10-20"}
        self.assertEqual(item_owners({"b-new": {"x", "y"}, "a-stale": {"x"}}, recency), {"x": "b-new", "y": "b-new"})
        renamed = item_owners({"a-new": {"x", "y"}, "z-stale": {"x"}}, {"a-new": "2026-11-02", "z-stale": "2026-10-20"})
        self.assertEqual(renamed, {"x": "a-new", "y": "a-new"})

    def test_pairs_count_items_for_their_owner(self) -> None:
        """A cluster of a live topic's items is not credited to a stale topic that still lists them."""

        cluster = {0: {f"i{n}" for n in range(10)}}
        topics = {"a-stale": {f"i{n}" for n in range(10)}, "b-live": {f"i{n}" for n in range(10)}}
        by_id = shared_item_pairs(cluster, topics, min_overlap=0.2)
        by_recency = shared_item_pairs(cluster, topics, min_overlap=0.2, recency={"a-stale": "1", "b-live": "2"})
        self.assertEqual([pair[3] for pair in by_id], ["a-stale"])
        self.assertEqual([pair[3] for pair in by_recency], ["b-live"])


class OwnerRecencyTests(unittest.TestCase):
    """Replay keys per owner rule."""

    def test_rules(self) -> None:
        """id gives None; recent ranks by last seen; oldest ranks earlier creation higher; others raise."""

        times = {"a": (T0, T0 + timedelta(days=3)), "b": (T0 + timedelta(days=1), T0 + timedelta(days=2))}
        self.assertIsNone(owner_recency(times, "id"))
        recent = owner_recency(times, "recent")
        self.assertGreater(recent["a"], recent["b"])
        oldest = owner_recency(times, "oldest")
        self.assertGreater(oldest["a"], oldest["b"])
        with self.assertRaises(ValueError):
            owner_recency(times, "largest")


if __name__ == "__main__":
    unittest.main()
