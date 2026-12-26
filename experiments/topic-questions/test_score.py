"""Tests for the scorer, the request runner, and the label files."""

import collections
import json
import pathlib
import tempfile
import unittest

import common
import run_jev
import score


class ScorerTest(unittest.TestCase):
    """The parts of the scorer that count."""

    def test_left_over_counts_all_but_one_topic_of_a_story(self):
        """A story whose topics are all gone leaves nothing over."""

        self.assertEqual(score.left_over([["a", "b", "c"], ["d", "e"], ["f", "g"]], {"b", "d", "e"}), 2)

    def test_weigh_lets_a_sampled_cluster_stand_for_many(self):
        """One lost loose cluster among 1 loose and 2 sampled clusters that stand for 10 is 1 of 11."""

        rows = [({"group": "loose", "regrouped": False}, True, True, False), ({"group": "clean", "regrouped": False}, True, True, True),
                ({"group": "clean", "regrouped": False}, True, True, True)]
        self.assertEqual(score.weigh(rows, [{"regrouped": False, "one_story": 10}]), round(1 / 11, 4))

    def test_stored_answers_are_read_and_incomplete_ones_are_not(self):
        """A missing choice or post makes the whole question unanswered."""

        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder)
            (path / "index.json").write_text(json.dumps({"pair": {"p": "k1", "q": "k2"}, "matter_new": {"m": "k3"}}))
            (path / "k1.json").write_text(json.dumps({"answers": {"pair": {"probabilities": {"SAME": 0.8, "PART": 0.2, "DIFFERENT": 0}}}}))
            (path / "k2.json").write_text(json.dumps({"answers": {"pair": {"probabilities": {"SAME": 0.8}}}}))
            (path / "k3.json").write_text(json.dumps({"answers": {"post_1": {"noul": 0.9}, "post_2": {"noul": 0.1}}}))
            answers = score.JevAnswers(folder)
            self.assertEqual(answers.pair({"id": "p"}), {"SAME": 0.8, "PART": 0.2, "DIFFERENT": 0})
            self.assertIsNone(answers.pair({"id": "q"}))
            self.assertEqual(answers.matter_new({"id": "m", "posts": ["a", "b"]}), [0.9, 0.1])
            self.assertIsNone(answers.matter_new({"id": "m", "posts": ["a", "b", "c"]}))

    def test_the_stored_series_gives_the_known_starting_point(self):
        """With the answers Gemma's merges imply, the old rule must leave the ten topics the plan starts from."""

        cases, labels = common.read_json(common.HERE / "cases.json"), score.load_labels()
        merged = {("7aabc4", "f1c706"), ("7aabc4", "9147d4"), ("427a16", "654eb3"), ("36638b", "61eedf"), ("a57c2a", "e1e45b")}

        class Stored:
            """Says "same" exactly for the pairs the stored series merged."""

            def pair(self, case, kind="pair"):
                """Return certainty."""

                same = (case["keep"][:6], case["drop"][:6]) in merged
                return {"SAME": float(same), "PART": 0.0, "DIFFERENT": float(not same)}

        found = score.replay(common.PROD, cases, labels, Stored(), score.rules.pair_old, ask_births=False, watched=False, same_name=False)
        self.assertEqual(found["left_over"], 10)


class RunnerTest(unittest.TestCase):
    """Money and resuming, with a fake endpoint."""

    @staticmethod
    def _body(number):
        """Build a request."""

        return {"model": "m", "state": "x" * 2800, "questions": number}

    def test_stops_before_the_limit(self):
        """Each request is priced at its estimate first, so the limit holds even with several under way."""

        with tempfile.TemporaryDirectory() as folder:
            price = run_jev.usd(run_jev.tokens_of(self._body(0)))
            budget = run_jev.Budget(price * 3.5)
            count = run_jev.ask_all({f"k{number}": self._body(number) for number in range(8)}, pathlib.Path(folder), budget, lambda body: (200, {"answers": {}}))
            self.assertEqual((count["asked"], count["skipped"], len(list(pathlib.Path(folder).glob("*.json")))), (3, 5, 3))
            self.assertLessEqual(budget.spent, price * 3.5)

    def test_failures_are_not_stored_and_end_the_run(self):
        """A dead endpoint must not be hammered with every request."""

        with tempfile.TemporaryDirectory() as folder:
            budget = run_jev.Budget(1.0)
            count = run_jev.ask_all({f"k{number}": self._body(number) for number in range(200)}, pathlib.Path(folder), budget, lambda body: (400, "no"))
            self.assertLess(count["failed"], run_jev.MAX_FAILURES + run_jev.WORKERS)
            self.assertEqual((list(pathlib.Path(folder).iterdir()), budget.spent), ([], 0.0))

    def test_billed_tokens_replace_the_estimate(self):
        """Both spellings of the usage field are read."""

        self.assertEqual([run_jev.input_tokens({"usage": usage}) for usage in ({"input_tokens": 5}, {"total_input_tokens": 7}, None)], [5, 7, 0])


class LabelsTest(unittest.TestCase):
    """The label files cover the cases."""

    def setUp(self):
        """Load cases and labels."""

        self.cases, self.labels = common.read_json(common.HERE / "cases.json"), score.load_labels()

    def test_every_case_that_is_scored_has_a_label(self):
        """A missing label would silently shrink the test."""

        for case in self.cases["pairs"]:
            self.labels.pair(case["keep"], case["drop"])
        for case in self.cases["births"]:
            self.labels.pair(case["older"], case["topic_id"])
        for case in [case for case in self.cases["clusters"] if case["group"] in ("loose", "clean", "mixed_trend")] + self.cases["topics"]:
            if case["series"] == common.PROD:
                self.assertIsNotNone(self.labels.posts(case), case["id"])

    def test_different_pairs_are_at_least_as_many_as_same_pairs(self):
        """The task asks for it, so that merging everything cannot look good."""

        count = collections.Counter(row["label"] for row in common.read_json(common.HERE / "labels/pairs.json")["pairs"])
        self.assertGreaterEqual(count["DIFFERENT"], count["SAME"] + count["PART"])

    def test_no_document_has_two_labels(self):
        """The three lists of a topic must not overlap."""

        for topic_id, groups in common.read_json(common.HERE / "labels/posts.json").items():
            documents = [document for group in groups.values() for document in group]
            self.assertEqual(len(documents), len(set(documents)), topic_id)


if __name__ == "__main__":
    unittest.main()
