"""Tests for the rules under test and the replay of package B."""

import unittest

import common  # noqa: F401  (puts the pipeline on the import path)
import rules
from trend_processor.processing.matching import DROPPED, JOINED, ClusterVerdict
from trend_processor.processing.review_rules import DIFFERENT, KEPT, MERGED, REMOVED, UNSURE, WATCH


def answer(same, part, different):
    """Build the probabilities of one pair question."""

    return {"SAME": same, "PART": part, "DIFFERENT": different}


def row(run, keep, drop, **fields):
    """Build one pair row."""

    return {"id": f"{run}{keep}{drop}", "run": run, "keep": keep, "drop": drop, "shared": 0.9, "near": True, "sound": True, **fields}


class PairRuleTest(unittest.TestCase):
    """The table in README.md, line by line."""

    def test_same_merges_whatever_is_shared(self):
        """70% is enough, with or without common posts."""

        self.assertEqual(rules.pair_new(answer(0.7, 0.1, 0.2), 0.0), MERGED)
        self.assertEqual(rules.pair_new(answer(0.69, 0.1, 0.21), 0.0), rules.APART)

    def test_part_counts_only_from_half_of_the_posts(self):
        """The limit itself belongs to the merging side."""

        self.assertEqual(rules.pair_new(answer(0.2, 0.5, 0.3), 0.5), MERGED)
        self.assertEqual(rules.pair_new(answer(0.2, 0.5, 0.3), 0.49), rules.APART)

    def test_different_and_unsure(self):
        """Different is settled for good; anything else is asked again."""

        self.assertEqual(rules.pair_new(answer(0.0, 0.3, 0.7), 0.9), DIFFERENT)
        self.assertEqual(rules.pair_new(answer(0.3, 0.2, 0.5), 0.9), UNSURE)

    def test_old_rule_reads_a_part_as_different(self):
        """This is why duplicates of a watched event stayed."""

        self.assertEqual(rules.pair_old(answer(0.1, 0.9, 0.0), 1.0), DIFFERENT)
        self.assertEqual(rules.pair_old(answer(0.7, 0.3, 0.0), 0.0), MERGED)


class ReplayTest(unittest.TestCase):
    """What one run's answers change in the next."""

    def test_merged_topic_is_gone_and_different_is_remembered(self):
        """Neither pair is asked about a second time."""

        rows = [row(1, "a", "b"), row(1, "a", "c"), row(2, "a", "b"), row(2, "a", "c"), row(2, "b", "c")]
        answers = {"1ab": answer(1, 0, 0), "1ac": answer(0, 0, 1)}
        asked, merges = rules.replay_pairs(rows, answers, rules.pair_new)
        self.assertEqual((asked, [entry["id"] for entry in merges]), (["1ab", "1ac"], ["1ab"]))

    def test_a_topic_changed_in_this_run_waits_for_the_next(self):
        """The model read the topic as it was before the merge."""

        rows = [row(1, "a", "b"), row(1, "a", "c"), row(2, "a", "c")]
        answers = {key: answer(1, 0, 0) for key in ("1ab", "1ac", "2ac")}
        self.assertEqual([entry["id"] for entry in rules.replay_pairs(rows, answers, rules.pair_new)[1]], ["1ab", "2ac"])

    def test_filters_and_missing_answers(self):
        """Watched topics, same names and joined births are left out on request; an unanswered pair is asked again."""

        rows = [row(1, "a", "b", sound=False), row(1, "c", "d", near=False), row(1, "e", "f"), row(2, "e", "f"), row(2, "g", "h")]
        asked, merges = rules.replay_pairs(rows, {}, rules.pair_new, watched=False, same_name=False, gone={"h"})
        self.assertEqual((asked, merges), (["1ef", "2ef"], []))


class ClusterAndMatterTest(unittest.TestCase):
    """Package C."""

    compared = [{"topic_id": "t", "shared": 9, "cluster_share": 0.9, "topic_share": 0.9, "similarity": 0.9}]

    def test_only_the_first_clustering_waits(self):
        """A cluster that is not one story still joins in the second clustering."""

        verdict = ClusterVerdict(0.2, 0.0, {"t": 0.9})
        self.assertEqual(rules.cluster_old(verdict, self.compared).action, JOINED)
        self.assertEqual(rules.cluster_new(verdict, self.compared, regrouped=False).action, DROPPED)
        self.assertEqual(rules.cluster_new(verdict, self.compared, regrouped=True).action, JOINED)
        self.assertEqual(rules.cluster_new(ClusterVerdict(0.7, 0.0, {"t": 0.9}), self.compared, regrouped=False).action, JOINED)

    def test_outcomes_at_the_limits(self):
        """Exactly half is watched, exactly one third is watched, less is removed."""

        self.assertEqual([rules.outcome_of(value) for value in (0.51, 1 / 2, 1 / 3, 0.33)], [KEPT, WATCH, WATCH, REMOVED])
        self.assertEqual(rules.matter_new([0.5, 0.9, 0.49]), (KEPT, 2 / 3))

    def test_truth_is_unclear_only_when_unclear_posts_decide(self):
        """Half or less is not enough even if every unclear post counted."""

        self.assertIs(rules.truth_of([True, True, None]), True)
        self.assertIsNone(rules.truth_of([True, None, False]))
        self.assertIs(rules.truth_of([True, None, False, False]), False)


if __name__ == "__main__":
    unittest.main()
