"""Tests of the prompt edit, the free-model guard, the blind order and the scoring. Run: python3 test_writer_prompt.py"""

import json
import unittest

from prompt import EDITS, revise
from run_writer import request_body
from score import narrow, order, tally, verdict, written

RUNNING = "head\n" + "".join(old for old, _new in EDITS) + "tail"


def grade(**changes):
    """Return a clean grade with some fields changed."""

    return {"subject_wrong": False, "matter_wrong": False, "subject_extra": False, "missed": [], "one_step": False,
            "broad": False, "matter_one_step": False} | changes


def answer(**changes):
    """Return a stored record whose JSON has every field."""

    fields = dict.fromkeys(("domain", "summary", "search_queries", "new_events", "entities", "selected_posts", "marketing",
                            "social_management"), "x") | {"subject": "S", "matter": "M", "name": "N"} | changes
    return {"response": {"choices": [{"message": {"content": json.dumps(fields)}}]}}


class PromptTest(unittest.TestCase):
    """The proposed prompt only adds text to the running one."""

    def test_adds_and_keeps_everything(self):
        """Removing the added passages gives the running prompt back."""

        revised = revise(RUNNING)
        self.assertNotEqual(revised, RUNNING)
        for old, new in EDITS:
            revised = revised.replace(new, old)
        self.assertEqual(revised, RUNNING)

    def test_refuses_another_prompt(self):
        """A missing or repeated passage stops the experiment."""

        for text in ("something else", RUNNING + EDITS[0][0]):
            with self.assertRaises(ValueError):
                revise(text)


class RequestTest(unittest.TestCase):
    """Requests stay free and differ only in the prompt."""

    data = {"instructions": RUNNING, "schema": {}}

    def test_free_model_only(self):
        """A paid model is refused before anything is sent."""

        with self.assertRaises(ValueError):
            request_body(self.data, {"input": "i"}, "old", model="deepseek/deepseek-v4.1-flash")

    def test_only_the_prompt_differs(self):
        """Both versions send the same input and settings."""

        old, new = (request_body(self.data, {"input": "i"}, version) for version in ("old", "new"))
        self.assertNotEqual(old["messages"][0], new["messages"][0])
        old["messages"][0] = new["messages"][0]
        self.assertEqual(old, new)


class ScoreTest(unittest.TestCase):
    """Reading, blinding and counting."""

    def test_written(self):
        """Broken, incomplete and empty answers are unreadable; the filler word goes as in the pipeline."""

        self.assertEqual(written(answer(name="Vụ án  sàn X"))["name"], "Sàn X")
        self.assertEqual(written(answer(name="Vụ mùa ở B"))["name"], "Vụ mùa ở B")
        self.assertIsNone(written(answer(subject="")))
        self.assertIsNone(written({"response": {"choices": [{"message": {"content": "{"}}]}}))

    def test_order_is_a_stable_shuffle(self):
        """Every variant appears once, the order repeats, and it is not the same for every topic."""

        self.assertEqual(order("a"), order("a"))
        self.assertEqual(len(set(order("a").values())), 4)
        self.assertGreater(len({tuple(order(str(n)).values()) for n in range(20)}), 5)

    def test_narrow(self):
        """Three missed posts or a single step make a name narrow."""

        self.assertFalse(narrow(grade(missed=[1, 2])))
        self.assertTrue(narrow(grade(missed=[1, 2, 3])))
        self.assertTrue(narrow(grade(one_step=True)))

    def test_verdict(self):
        """The three outcomes for names, the subject rule, and the breadth warning."""

        def count(narrow_names, **changes):
            """Tally ten answers of which some are narrow."""

            return tally([grade(one_step=n < narrow_names) for n in range(10)]) | changes

        self.assertEqual(verdict(count(4), count(2))["names"], "pass")
        self.assertEqual(verdict(count(5), count(3))["names"], "fail")
        self.assertEqual(verdict(count(2), count(0))["names"], "inconclusive")
        self.assertEqual(verdict(count(4), count(2, subject_wrong=1))["subjects"], "fail")
        self.assertTrue(verdict(count(4), count(2, broad=2))["too_broad"])
        self.assertEqual(tally([None, grade()])["unreadable"], 1)


if __name__ == "__main__":
    unittest.main()
