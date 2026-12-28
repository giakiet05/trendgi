"""Matching rules at their exact thresholds: proposals, verdicts, and the rule without a model."""

from __future__ import annotations

import unittest

import numpy as np
from trend_processor.processing.matching import (
    ADVERTISING,
    CREATED,
    DROPPED,
    JOINED,
    LLM_FAILED,
    NOT_ONE_STORY,
    SKIPPED,
    STICKY,
    CandidateTopic,
    ClusterVerdict,
    Proposal,
    decide_after_failure,
    decide_with_llm,
    decide_without_llm,
    holds_two_topics,
    main_clusters,
    new_topic_id,
    propose,
)
from trend_processor.worker.schemas import MatchingParameters

RULES = MatchingParameters()


def ids(prefix: str, count: int, start: int = 0) -> frozenset[str]:
    """Return `count` document IDs."""

    return frozenset(f"{prefix}{n}" for n in range(start, start + count))


def unit(*values: float) -> np.ndarray:
    """Return a normalized float32 vector."""

    array = np.asarray(values, dtype=np.float32)
    return array / np.linalg.norm(array)


def proposal(topic: str = "t", cluster: float = 0.0, topic_share: float = 0.0, shared: int = 0, similarity: float = 0.9) -> Proposal:
    """Return a proposal with chosen shares."""

    return Proposal(topic, shared, cluster, topic_share, similarity)


class ProposeTests(unittest.TestCase):
    """Overlap first, then nearness in meaning."""

    def test_largest_overlap_comes_first_even_when_far(self) -> None:
        """The topic sharing most posts leads; the nearest ones follow, up to the limit."""

        topics = [CandidateTopic("far", unit(0, 1), ids("a", 50)), CandidateTopic("near", unit(1, 0.1)), CandidateTopic("mid", unit(1, 1)),
                  CandidateTopic("other", unit(-1, 0))]
        found = propose(unit(1, 0), ids("a", 60), topics, 3)
        self.assertEqual([entry.topic_id for entry in found], ["far", "near", "mid"])
        self.assertEqual((found[0].shared, round(found[0].cluster_share, 3), found[0].topic_share), (50, 0.833, 1.0))

    def test_returning_story_is_found_by_meaning_alone(self) -> None:
        """A topic whose posts all left the window is still proposed."""

        self.assertEqual(propose(unit(1, 0), ids("n", 5), [CandidateTopic("old", unit(1, 0.05))], 3)[0].topic_id, "old")
        self.assertEqual(propose(unit(1, 0), ids("n", 5), [], 3), [])


class WithoutLlmTests(unittest.TestCase):
    """At least 70% of the cluster and 25% of the topic."""

    def test_both_shares_are_required(self) -> None:
        """Each share passes at its threshold and fails just below."""

        cases = [(0.70, 0.25, JOINED), (0.699, 0.25, CREATED), (0.70, 0.249, CREATED), (1.0, 0.1, CREATED), (0.3, 1.0, CREATED)]
        for cluster, topic, action in cases:
            with self.subTest(cluster=cluster, topic=topic):
                decision = decide_without_llm([proposal(cluster=cluster, topic_share=topic, shared=70)], "new", RULES)
                self.assertEqual((decision.action, decision.confirmed), (action, False))

    def test_nearness_alone_never_joins(self) -> None:
        """Two storms are as near as one storm twice; without shared posts a topic is new."""

        self.assertEqual(decide_without_llm([proposal(similarity=0.999)], "new", RULES).topic_id, "new")

    def test_failed_call_joins_or_waits(self) -> None:
        """After a failed call the cluster joins by the same rule, otherwise waits for the next run."""

        sure = [proposal(cluster=0.7, topic_share=0.25, shared=70)]
        self.assertEqual(decide_after_failure(sure, RULES).action, JOINED)
        waiting = decide_after_failure([], RULES)
        self.assertEqual((waiting.action, waiting.reason, waiting.topic_id), (SKIPPED, LLM_FAILED, None))


class WithLlmTests(unittest.TestCase):
    """Every question passes at 0.70."""

    def decide(self, one: float, ads: float, same: float = 0.0):
        """Decide a cluster compared with one topic."""

        return decide_with_llm(ClusterVerdict(one, ads, {"t": same}), [proposal()], "new", RULES)

    def test_thresholds(self) -> None:
        """0.70 passes and 0.69 fails for each question."""

        self.assertEqual(self.decide(0.69, 0).reason, NOT_ONE_STORY)
        self.assertEqual(self.decide(0.70, 0).action, CREATED)
        self.assertEqual((self.decide(0.9, 0.70).action, self.decide(0.9, 0.70).reason), (DROPPED, ADVERTISING))
        self.assertEqual(self.decide(0.9, 0.69).action, CREATED)
        self.assertEqual(self.decide(0.9, 0, 0.70).topic_id, "t")
        self.assertEqual(self.decide(0.9, 0, 0.69).topic_id, "new")
        # A known story is continued even when its cluster looks broad or commercial this time.
        self.assertEqual((self.decide(0.1, 0, 0.70).topic_id, self.decide(0.9, 0.9, 0.70).topic_id), ("t", "t"))
        self.assertEqual((self.decide(0.69, 0, 0.9).confirmed, self.decide(0.1, 0, 0.69).reason), (False, NOT_ONE_STORY))
        self.assertTrue(self.decide(0.9, 0).confirmed and self.decide(0.9, 0, 0.9).confirmed)

    def test_overlap_does_not_override_the_model(self) -> None:
        """A cluster holding most of a topic still becomes a new one when the model says it is another matter."""

        overlap = [proposal(cluster=0.9, topic_share=0.9, shared=90)]
        self.assertEqual(decide_with_llm(ClusterVerdict(0.9, 0, {"t": 0.1}), overlap, "new", RULES).topic_id, "new")

    def test_a_cluster_stays_with_the_topic_its_posts_came_from(self) -> None:
        """Half the posts and a probability of 0.40 keep a cluster that would become a topic; nothing else does."""

        cases = [(0.50, 0.40, "t", STICKY), (0.49, 0.40, "new", None), (0.50, 0.39, "new", None), (0.50, 0.70, "t", None)]
        for share, same, topic_id, reason in cases:
            with self.subTest(share=share, same=same):
                decision = decide_with_llm(ClusterVerdict(0.9, 0, {"t": same}), [proposal(cluster=share, shared=50)], "new", RULES)
                self.assertEqual((decision.topic_id, decision.reason, decision.confirmed), (topic_id, reason, True))
        held = [proposal(cluster=0.9, shared=90)]
        self.assertEqual(decide_with_llm(ClusterVerdict(0.1, 0, {"t": 0.6}), held, "new", RULES).reason, NOT_ONE_STORY)
        self.assertEqual(decide_with_llm(ClusterVerdict(0.9, 0.9, {"t": 0.6}), held, "new", RULES).reason, ADVERTISING)
        self.assertEqual(decide_with_llm(ClusterVerdict(0.9, 0, {"t": 0.6}), held, "new", RULES, sticky=False).topic_id, "new")

    def test_ties_between_topics(self) -> None:
        """The higher probability wins, then the larger overlap."""

        pair = [proposal("a", shared=5), proposal("b", shared=9)]
        self.assertEqual(decide_with_llm(ClusterVerdict(0.9, 0, {"a": 0.9, "b": 0.8}), pair, "new", RULES).topic_id, "a")
        self.assertEqual(decide_with_llm(ClusterVerdict(0.9, 0, {"a": 0.8, "b": 0.8}), pair, "new", RULES).topic_id, "b")


class IdentityTests(unittest.TestCase):
    """IDs and the two-story counter."""

    def test_new_ids_are_reproducible(self) -> None:
        """Retrying a run creates the same topics."""

        self.assertEqual(new_topic_id("run", 1), new_topic_id("run", 1))
        self.assertNotEqual(new_topic_id("run", 1), new_topic_id("run", 2))

    def test_main_cluster_of_each_topic(self) -> None:
        """Every topic is traced to the cluster holding most of its posts, also when two topics share one cluster."""

        clusters = {0: ids("a", 30) | ids("b", 8), 1: ids("b", 12, start=8), 2: ids("c", 5)}
        found = main_clusters(clusters, [CandidateTopic("a", unit(1, 0), ids("a", 40)), CandidateTopic("b", unit(1, 0), ids("b", 20)),
                                         CandidateTopic("gone", unit(1, 0), ids("z", 9))])
        self.assertEqual(found, {"a": (0, 0.75), "b": (1, 0.6)})
        self.assertEqual(main_clusters({}, [CandidateTopic("a", unit(1, 0), ids("a", 4))]), {})

    def test_two_topics_in_one_cluster(self) -> None:
        """Two topics must each make up a quarter of the cluster."""

        topics = [CandidateTopic("a", unit(1, 0), ids("a", 75)), CandidateTopic("b", unit(0, 1), ids("b", 25))]
        self.assertTrue(holds_two_topics(ids("a", 75) | ids("b", 25), topics, 0.25))
        self.assertFalse(holds_two_topics(ids("a", 76) | ids("b", 24), topics, 0.25))
        self.assertFalse(holds_two_topics(frozenset(), topics, 0.25))


if __name__ == "__main__":
    unittest.main()
