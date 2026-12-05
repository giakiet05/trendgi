"""Topic identity on ambiguous splits and absorbed duplicates (v0.9.1 plan 3.7)."""

from __future__ import annotations

import unittest

from trend_processor.processing.matching import (
    absorbed_topics,
    match_by_shared_items,
    prefer_anchor_holders,
    shared_item_pairs,
)


def items(prefix: str, count: int) -> set[str]:
    """Return `count` content item IDs `prefix-<n>`."""

    return {f"{prefix}-{n}" for n in range(count)}


class AnchorSplitTests(unittest.TestCase):
    """A mixed topic that splits keeps its ID on the part holding the evidence it was named from."""

    def setUp(self) -> None:
        """Topic T held 45 items of story B and 40 of story A (+16 others); it was named after A (7 anchors there)."""

        self.story_a, self.story_b = items("a", 40), items("b", 45)
        self.topic = {"T": self.story_a | self.story_b | items("other", 16)}
        # Story B cluster: 45 old items + 32 new. Story A cluster: 40 old items + 62 new.
        self.clusters = {1: self.story_b | items("nb", 32), 2: self.story_a | items("na", 62)}
        self.anchors = {"T": set(sorted(self.story_a)[:7]) | set(sorted(self.story_b)[:3])}

    def topic_of(self, matches, label: int) -> str:
        """Topic ID chosen for one cluster label."""

        return next(match.topic_id for match in matches if match.label == label)

    def test_shared_count_alone_hands_the_id_to_the_larger_part(self) -> None:
        """Without anchors the 45-item part continues T (the production behavior that renamed the story)."""

        matches = match_by_shared_items(self.clusters, self.topic, min_overlap=0.2, min_topic_share=0.25, run_id="r2")
        self.assertEqual(self.topic_of(matches, 1), "T")
        self.assertNotEqual(self.topic_of(matches, 2), "T")

    def test_anchor_holder_continues_the_topic(self) -> None:
        """With anchors the part holding 7 of 10 continues T; the other part becomes a new topic."""

        matches = match_by_shared_items(self.clusters, self.topic, min_overlap=0.2, min_topic_share=0.25, run_id="r2",
                                        anchors=self.anchors)
        self.assertEqual(self.topic_of(matches, 2), "T")
        self.assertTrue(next(match for match in matches if match.label == 1).is_new)

    def test_close_anchor_counts_keep_the_count_order(self) -> None:
        """A lead below twice the leader's anchors (or below three more) is noise and changes nothing."""

        anchors = {"T": set(sorted(self.story_a)[:6]) | set(sorted(self.story_b)[:4])}
        matches = match_by_shared_items(self.clusters, self.topic, min_overlap=0.2, min_topic_share=0.25, run_id="r2", anchors=anchors)
        self.assertEqual(self.topic_of(matches, 1), "T")

    def test_small_lead_from_zero_needs_three_anchors(self) -> None:
        """Two anchors against none is not decisive; three are."""

        for held, expected in ((2, 1), (3, 2)):
            with self.subTest(held=held):
                anchors = {"T": set(sorted(self.story_a)[:held])}
                matches = match_by_shared_items(self.clusters, self.topic, min_overlap=0.2, min_topic_share=0.25, run_id="r2",
                                                anchors=anchors)
                self.assertEqual(self.topic_of(matches, expected), "T")

    def test_clear_split_is_not_ambiguous(self) -> None:
        """A part with less than half the leader's shared items never contends, whatever anchors it holds."""

        clusters = {1: self.story_b | items("nb", 32), 2: set(sorted(self.story_a)[:20]) | items("na", 10)}
        anchors = {"T": set(sorted(self.story_a)[:10])}
        pairs = shared_item_pairs(clusters, self.topic, min_overlap=0.2)
        self.assertEqual(prefer_anchor_holders(pairs, clusters, self.topic, anchors), pairs)

    def test_contender_failing_topic_share_is_ignored(self) -> None:
        """A part below `min_topic_share` of the topic cannot take it even with every anchor."""

        clusters = {1: self.story_b | items("nb", 32), 2: set(sorted(self.story_a)[:24])}
        anchors = {"T": set(sorted(self.story_a)[:10])}
        matches = match_by_shared_items(clusters, self.topic, min_overlap=0.2, min_topic_share=0.25, run_id="r2", anchors=anchors)
        self.assertEqual(self.topic_of(matches, 1), "T")

    def test_without_anchors_order_is_unchanged(self) -> None:
        """Topics without stored evidence keep the shared-count order."""

        pairs = shared_item_pairs(self.clusters, self.topic, min_overlap=0.2)
        self.assertEqual(prefer_anchor_holders(pairs, self.clusters, self.topic, {}), pairs)


class AbsorbedTopicTests(unittest.TestCase):
    """A topic no cluster continued, whose items moved into one similar topic, is a duplicate."""

    def setUp(self) -> None:
        """Old topic D (100 items): 61 moved into K this run, the rest into others or nowhere."""

        self.topic_items = {"D": items("d", 100), "K": items("k", 50)}
        self.item_topic = {**dict.fromkeys(sorted(items("d", 100))[:61], "K"), **dict.fromkeys(sorted(items("d", 100))[61:70], "X"),
                           **dict.fromkeys(items("k", 50), "K")}

    def test_absorbed_when_most_items_moved_into_a_similar_topic(self) -> None:
        """D is absorbed into K at the share it moved."""

        self.assertEqual(absorbed_topics(self.topic_items, self.item_topic, {"K", "X"}, cosine=lambda _a, _b: 0.97),
                         {"D": ("K", 0.61)})

    def test_dissimilar_holder_is_no_duplicate(self) -> None:
        """A small event swallowed by an unrelated broad cluster stays as it is."""

        self.assertEqual(absorbed_topics(self.topic_items, self.item_topic, {"K", "X"}, cosine=lambda _a, _b: 0.5), {})

    def test_unknown_similarity_is_no_duplicate(self) -> None:
        """Without both centroids nothing is marked."""

        self.assertEqual(absorbed_topics(self.topic_items, self.item_topic, {"K", "X"}, cosine=lambda _a, _b: None), {})

    def test_topic_written_this_run_is_never_absorbed(self) -> None:
        """A topic the run continued keeps its status."""

        self.assertEqual(absorbed_topics(self.topic_items, self.item_topic, {"D", "K", "X"}, cosine=lambda _a, _b: 1.0), {})

    def test_share_below_threshold_is_no_duplicate(self) -> None:
        """Half the items or fewer scattered over several topics is no absorption."""

        item_topic = {**dict.fromkeys(sorted(items("d", 100))[:40], "K"), **dict.fromkeys(sorted(items("d", 100))[40:80], "X")}
        self.assertEqual(absorbed_topics(self.topic_items, item_topic, {"K", "X"}, cosine=lambda _a, _b: 1.0), {})


if __name__ == "__main__":
    unittest.main()
