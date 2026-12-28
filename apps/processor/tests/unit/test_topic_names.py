"""Topic names without a database: which pairs to compare, who takes in whom, and what the model is sent."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from test_llm_calls import SETTINGS, FakeDecisions, FakeResponses, client
from trend_processor.processing.llm_cache import (
    decode_groups,
    decode_matter,
    encode_groups,
    encode_matter,
)
from trend_processor.processing.topic_names import (
    COVERS,
    COVERS_QUESTION,
    LLMNameChecker,
    NamedTopic,
    NameGroups,
    WiderMatter,
    pairs_to_compare,
    plan_merges,
    render_names,
    same_name,
)

SAME = {"SAME": 0.9, "FIRST_IN_SECOND": 0.0, "SECOND_IN_FIRST": 0.0, "DIFFERENT": 0.1}
OLDER_INSIDE = {**SAME, "SAME": 0.0, "FIRST_IN_SECOND": 0.9}
DIFFERENT = {**SAME, "SAME": 0.1, "DIFFERENT": 0.9}
TOPIC = NamedTopic("Giá vàng", "giá vàng", "Giá vàng trong nước", ["Bài neo"], ["Bài mới"])


class PairTests(unittest.TestCase):
    """Which names are worth a decision."""

    def test_same_name(self) -> None:
        """Case and spacing do not make another name; one more word does."""

        self.assertTrue(same_name("Giá  vàng ", "GIÁ VÀNG"))
        self.assertFalse(same_name("Giá vàng", "Giá vàng SJC"))

    def test_pairs(self) -> None:
        """A pair needs a new topic; numbers that do not exist are ignored and equal names are found without the search."""

        names = [("A", False), ("B", False), ("C", True), ("a", True)]
        self.assertEqual(pairs_to_compare(names, [(2, 0, 1, 9, -1), (1,)]), [(0, 2), (0, 3), (1, 2)])
        self.assertEqual(pairs_to_compare([("A", False), ("A", False)], [(0, 1)]), [])


class PlanTests(unittest.TestCase):
    """Who takes in whom."""

    def test_direction(self) -> None:
        """The wider topic stays, else the older one; an answer below the limit merges nothing."""

        for answer, plan in ((None, [("a", "b")]), (SAME, [("a", "b")]), (OLDER_INSIDE, [("b", "a")]), (DIFFERENT, []), ({}, [])):
            with self.subTest(answer=answer):
                self.assertEqual(plan_merges({("a", "b"): answer}, ["a", "b"], 0.7), plan)
        self.assertEqual(plan_merges({("a", "b"): SAME}, ["a", "b"], 0.95), [])

    def test_no_chains(self) -> None:
        """A group ends in one topic; what would need a chain waits for the next run."""

        group = {("a", "b"): SAME, ("a", "c"): None, ("b", "c"): SAME}
        self.assertEqual(plan_merges(group, ["a", "b", "c"], 0.7), [("a", "b"), ("a", "c")])
        self.assertEqual(plan_merges({("a", "b"): SAME, ("b", "c"): SAME}, ["a", "b", "c"], 0.7), [("a", "b")])


class CallTests(unittest.TestCase):
    """What is sent and how an answer is read."""

    def test_search(self) -> None:
        """Numbers start at 1 in the text and at 0 in the result; new topics are marked."""

        names = [("Giá vàng", False), ("Vàng SJC", True)]
        self.assertEqual(render_names(names), "1. Giá vàng\n2. MỚI: Vàng SJC")
        fake = FakeResponses(SimpleNamespace(groups=[SimpleNamespace(numbers=[1, 2])]))
        self.assertEqual(LLMNameChecker(SETTINGS, client(responses=fake)).search(names).groups, ((0, 1),))
        self.assertEqual(fake.calls[0]["input"], render_names(names))
        self.assertEqual(LLMNameChecker(SETTINGS, client(responses=FakeResponses(None, refusal=True))).search(names).status, "REFUSED")

    def test_scores(self) -> None:
        """The pair question returns all four answers, the matter question the share of yes; a refusal is empty."""

        fake = FakeDecisions({COVERS_QUESTION["name"]: 0.2})
        checker = LLMNameChecker(SETTINGS, client(fake))
        self.assertAlmostEqual(checker.covers(TOPIC).probabilities[COVERS], 0.2)
        self.assertEqual(set(checker.same_story(TOPIC, TOPIC).probabilities), set(SAME))
        self.assertIn("Name: Giá vàng", fake.calls[0]["input"])
        self.assertEqual(LLMNameChecker(SETTINGS, client(FakeDecisions({COVERS_QUESTION["name"]: None}))).covers(TOPIC).probabilities, {})

    def test_widen(self) -> None:
        """An empty matter is not an answer."""

        for text, status in (("Rộng hơn", "OK"), ("  ", "INCOMPLETE")):
            answer = LLMNameChecker(SETTINGS, client(responses=FakeResponses(SimpleNamespace(matter=text)))).widen(TOPIC)
            self.assertEqual((answer.status, answer.matter), (status, text.strip()))

    def test_cache(self) -> None:
        """Only complete answers are kept, and they come back equal."""

        self.assertEqual(decode_groups(encode_groups(NameGroups("OK", ((0, 2),)))).groups, ((0, 2),))
        self.assertEqual(decode_matter(encode_matter(WiderMatter("OK", "m"))).matter, "m")
        self.assertEqual((encode_groups(NameGroups("REFUSED")), encode_matter(WiderMatter("INCOMPLETE"))), (None, None))


if __name__ == "__main__":
    unittest.main()
