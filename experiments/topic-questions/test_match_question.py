"""Tests for the split and the scorer of the new wording of call 1."""

import json
import pathlib
import tempfile
import unittest

import common
import match_question as mq
import rules
import score
from trend_processor.processing.matching import CREATED, JOINED, Decision


class SplitTest(unittest.TestCase):
    """Halves are by story, balanced and repeatable."""

    def test_neighbours_in_weight_go_to_different_halves(self):
        """The two heaviest stories never share a half, and the same seed gives the same halves."""

        weights = {f"s{number}": number for number in range(9)}
        half = mq.halve(weights, 42)
        self.assertNotEqual(half["s8"], half["s7"])
        self.assertNotEqual(half["s6"], half["s5"])
        self.assertEqual((half, set(half)), (mq.halve(weights, 42), set(weights)))

    def test_topics_of_one_story_stay_together(self):
        """Labelled duplicates and equal names are one story, a pair called different is not."""

        labels = score.load_labels()
        story, apart = mq.stories_of(labels), mq.told_apart(labels)
        for group in labels.duplicates:
            self.assertEqual(len({story[topic_id] for topic_id in group}), 1)
        for row in common.read_json(common.HERE / "labels/pairs.json")["pairs"]:
            if row["label"] == "DIFFERENT":
                self.assertTrue(apart(row["older"], row["newer"]), row["names"])

    def test_the_parts_do_not_overlap(self):
        """The check only reads half A."""

        cases, labels = common.read_json(common.HERE / "cases.json"), score.load_labels()
        parts = [{case["id"] for rows in mq.chosen(cases, labels, part) for case in rows} for part in ("check", "B", "aside")]
        self.assertEqual(len(set.union(*parts)), sum(map(len, parts)))


class ScoreTest(unittest.TestCase):
    """Reading and judging answers."""

    CASE = {"id": "c", "topic_id": "t", "compared": [{"topic_id": "t"}, {"topic_id": "u"}]}

    def test_reads_the_yes_or_no_answers(self):
        """The probability of yes takes the place of `SAME`, and a missing one leaves the case unanswered."""

        answers = {"kind": {"probabilities": {"ONE_STORY": 0.6, "NAMED_OCCASION": 0.3}}, "advertising": {"probabilities": {"ADVERTISING": 0.1}},
                   "same_1": {"noul": 0.8}, "same_2": {"noul": 0.2}}
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder)
            (path / "index.json").write_text(json.dumps({"cluster": {"c": "k"}}))
            (path / "k.json").write_text(json.dumps({"answers": answers}))
            verdict = mq.NewAnswers(folder).cluster(self.CASE)
            self.assertEqual((verdict.same, round(verdict.one_story, 6)), ({"t": 0.8, "u": 0.2}, 0.9))
            del answers["same_2"]
            (path / "k.json").write_text(json.dumps({"answers": answers}))
            self.assertIsNone(mq.NewAnswers(folder).cluster(self.CASE))

    def test_wrong_joins(self):
        """Joining is wrong for a cluster about something else and for a topic of another story."""

        found = [mq.is_wrong(self.CASE, truth, Decision(action, topic_id), lambda first, second: "u" in (first, second))
                 for truth, action, topic_id in ((True, JOINED, "t"), (True, JOINED, "twin"), (True, JOINED, "u"), (False, JOINED, "t"), (False, CREATED, "new"))]
        self.assertEqual(found, [False, False, True, True, False])

    def test_criteria_at_their_limits(self):
        """Exactly a third, one more wrong join, 2 percent and 30 percent still pass; one step further fails."""

        def found(after, wrong, births, mistakes, tokens):
            """Build a tally with 9 lost joins and 100 cases."""

            return {"counts": {f"right joins {common.PROD}": [20, after], f"right clusters {common.PROD}": [29, 29], "wrong joins": [1, wrong],
                               "one-story mistakes": [5, mistakes]}, "flips": {"cases": 100, "advertising": 0, "one_story": 0},
                    "lists": {"births wrong old": ["x"], "births wrong new": births}, "tokens": [100, tokens]}

        self.assertEqual([row[-1] for row in mq.judge(found(23, 2, ["x"], 7, 130)).values()], [True] * 5)
        self.assertEqual([row[-1] for row in mq.judge(found(22, 3, ["x", "y"], 8, 131)).values()], [False] * 5)


if __name__ == "__main__":
    unittest.main()
