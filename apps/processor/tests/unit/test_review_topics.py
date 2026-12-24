"""REVIEW_TOPICS without a database: when to ask, what an answer means, which pairs to compare, how events merge."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

import numpy as np
from test_llm_calls import FakeDecisions, client
from trend_processor.config import LLMSettings
from trend_processor.processing.llm_cache import decode_inspection, encode_inspection
from trend_processor.processing.manual import edited_by_user
from trend_processor.processing.review_rules import (
    CLUSTER_DROPPED,
    DIFFERENT,
    FAILED,
    KEPT,
    MERGED,
    PENDING,
    REMOVED,
    SCHEDULED,
    UNSURE,
    WATCH,
    cleared,
    find_pairs,
    judge_matter,
    judge_pair,
    merge_events,
    reasons_to_check,
    settle_matter,
)
from trend_processor.processing.topic_inspector import (
    LLMTopicInspector,
    TopicView,
    render_matter,
    render_pair,
)
from trend_processor.worker.schemas import ReviewParameters

RULES = ReviewParameters()
# Rules of a deployment that asks less often.
RARE = ReviewParameters(recheck_runs=8)
SETTINGS = LLMSettings.from_env({"LLM_PROVIDER": "openai", "LLM_MODEL": "m", "LLM_REASONING_EFFORT": "low", "LLM_MAX_OUTPUT_TOKENS": "1000",
                                 "LLM_TIMEOUT_SECONDS": "10", "LLM_REANALYZE_JACCARD": "0.7"})


class WhenToAskTests(unittest.TestCase):
    """New topics are asked at the first sign, older ones only after a run of signs."""

    def reasons(self, runs: int, *, dropped: bool = False, streak: int = 0, last: str | None = None) -> list[str]:
        """Return the reasons when the schedule is every eight runs."""

        return reasons_to_check(runs_before=runs, dropped_now=dropped, dropped_streak=streak, last_outcome=last, params=RARE)

    def test_dropped_cluster(self) -> None:
        """Seen in three runs: one drop is enough. Seen in four: every fourth drop in a row."""

        self.assertEqual(self.reasons(3, dropped=True, streak=1), [CLUSTER_DROPPED])
        self.assertEqual(self.reasons(4, dropped=True, streak=1), [])
        self.assertEqual([self.reasons(5, dropped=True, streak=streak) for streak in (3, 4, 5, 8)], [[], [CLUSTER_DROPPED], [], [CLUSTER_DROPPED]])
        self.assertEqual(self.reasons(5, dropped=False, streak=4), [])

    def test_second_run_and_then_every_eighth(self) -> None:
        """A topic nobody doubts is still checked on a schedule; by default in every run."""

        self.assertEqual([runs for runs in range(20) if self.reasons(runs) == [SCHEDULED]], [1, 9, 17])
        self.assertTrue(all(reasons_to_check(runs_before=runs, dropped_now=False, dropped_streak=0, last_outcome=KEPT, params=RULES) == [SCHEDULED]
                            for runs in range(1, 20)))

    def test_open_questions_are_asked_again(self) -> None:
        """An unsure or failed check is repeated; a clear one is not."""

        self.assertEqual([self.reasons(5, last=last) for last in (WATCH, FAILED, KEPT, None)], [[PENDING], [PENDING], [], []])


class AnswerTests(unittest.TestCase):
    """Every outcome needs 0.70."""

    def test_matter(self) -> None:
        """Both sides pass at the threshold; in between the topic is watched."""

        cases = [((0.30, 0.70), REMOVED), ((0.31, 0.69), WATCH), ((0.70, 0.30), KEPT), ((0.69, 0.0), WATCH), ((0.0, 0.0), WATCH)]
        for answer, outcome in cases:
            with self.subTest(answer=answer):
                self.assertEqual(judge_matter(*answer, 0.70), outcome)

    def test_pair(self) -> None:
        """A pair is merged, remembered or left open."""

        self.assertEqual([judge_pair(same, 0.70) for same in (0.70, 0.69, 0.31, 0.30)], [MERGED, UNSURE, UNSURE, DIFFERENT])


class SettleTests(unittest.TestCase):
    """One odd answer does not take down a topic that has been sound."""

    def walk(self, *answers: str) -> list[str]:
        """Return the outcome of each check of one topic."""

        check, outcomes = None, []
        for answer in answers:
            verdict = settle_matter(answer, check)
            check = {"outcome": verdict.outcome, "passed": verdict.passed, "low_runs": verdict.low_runs}
            outcomes.append(verdict.outcome)
        return outcomes

    def test_a_topic_that_never_passed_goes_at_once(self) -> None:
        """Also after unsure or failed checks."""

        self.assertEqual(self.walk(REMOVED), [REMOVED])
        self.assertEqual(self.walk(WATCH, FAILED, REMOVED), [WATCH, FAILED, REMOVED])

    def test_a_topic_that_passed_goes_after_two_in_a_row(self) -> None:
        """A better answer starts the count again; a failed call says nothing either way."""

        self.assertEqual(self.walk(KEPT, REMOVED, REMOVED), [KEPT, WATCH, REMOVED])
        self.assertEqual(self.walk(KEPT, REMOVED, KEPT, REMOVED, WATCH, REMOVED, FAILED, REMOVED),
                         [KEPT, WATCH, KEPT, WATCH, WATCH, WATCH, FAILED, REMOVED])

    def test_checks_stored_before_this_rule(self) -> None:
        """A stored KEPT without the new fields counts as passed."""

        self.assertEqual(settle_matter(REMOVED, {"outcome": KEPT}).outcome, WATCH)

    def test_a_returned_topic_must_pass(self) -> None:
        """Anything but a pass takes it down again, whatever it did before."""

        check = {"outcome": REMOVED, "passed": True, "low_runs": 2}
        self.assertEqual([settle_matter(answer, check, returned=True).outcome for answer in (KEPT, WATCH, REMOVED, FAILED)],
                         [KEPT, REMOVED, REMOVED, REMOVED])

    def test_cleared(self) -> None:
        """Only a pass lets a trend open."""

        self.assertEqual([cleared({"check": {"outcome": outcome}}) for outcome in (KEPT, WATCH, FAILED)] + [cleared({})], [True, False, False, False])


class PairTests(unittest.TestCase):
    """Nearness or shared posts propose a pair, never both needed."""

    def pairs(self, cosine: float, shared: int, different: set | None = None) -> list:
        """Compare two topics of 100 and 50 posts."""

        left, right = {f"d{n}" for n in range(100)}, {f"d{n}" for n in range(100 - shared, 150 - shared)}
        vectors = np.array([[1.0, 0.0], [cosine, np.sqrt(1 - cosine**2)]])
        return find_pairs(["old", "young"], vectors, {"old": left, "young": right}, different or set(), RULES)

    def test_thresholds(self) -> None:
        """Either signal passes at its threshold; the older topic is the one to keep."""

        self.assertEqual([len(self.pairs(*case)) for case in ((0.85, 0), (0.849, 14), (0.1, 15))], [1, 0, 1])
        found = self.pairs(0.9, 25)[0]
        self.assertEqual((found.keep, found.drop, found.shared), ("old", "young", 0.5))

    def test_known_answers_are_not_asked_again(self) -> None:
        """A pair the model called different is skipped, whichever way it is written."""

        self.assertEqual(self.pairs(0.99, 50, {frozenset(("young", "old"))}), [])


class MergeEventsTests(unittest.TestCase):
    """The timeline of a merged topic fills gaps instead of repeating days."""

    def test_only_missing_days_move(self) -> None:
        """A day both topics describe is kept once, and moved events can be traced back."""

        seen = datetime(2026, 12, 3, tzinfo=timezone.utc)
        kept = [{"date": "2026-12-02", "text": "A"}, {"date": None, "text": "B", "first_seen_at": seen}]
        merged = merge_events(kept, [{"date": "2026-12-01", "text": "C"}, {"date": "2026-12-02", "text": "A khác"}, {"date": None, "text": "D"}],
                              from_topic="young", check_id="c1")
        self.assertEqual([event["text"] for event in merged], ["C", "A", "B"])
        self.assertEqual((merged[0]["moved_from"], merged[0]["moved_by"]), ("young", "c1"))
        self.assertNotIn("moved_by", kept[0])


class InspectorTests(unittest.TestCase):
    """One question per call, answered with probabilities only."""

    VIEW = TopicView("Harry Kane", "Đoạt Quả bóng Vàng", ["bài  một\nhai", "y" * 500], ["neo 1", "neo 2", "neo 3"])

    def test_rendering(self) -> None:
        """Posts are flattened and clipped; a pair shows two anchors of each topic."""

        text = render_matter(self.VIEW)
        self.assertIn("1. bài một hai", text)
        self.assertLessEqual(max(len(line) for line in text.splitlines()), 404)
        pair = render_pair(self.VIEW, TopicView("Khác", "Chuyện khác", ["z"]))
        self.assertIn("  - neo 2\n  Current posts:", pair)
        self.assertNotIn("neo 3", pair)
        self.assertIn("Topic 2:\n  Subject: Khác", pair)

    def test_answers_and_refusal(self) -> None:
        """A refusal gives no probabilities, which is never cached and counts as a failed call."""

        fake = FakeDecisions({"pair": 0.9})
        answer = LLMTopicInspector(SETTINGS, client(fake)).pair(self.VIEW, self.VIEW)
        self.assertEqual((answer.probabilities["SAME"], [question["name"] for question in fake.calls[0]["questions"]]), (0.9, ["pair"]))
        self.assertEqual(decode_inspection(encode_inspection(answer)).probabilities, answer.probabilities)
        refused = LLMTopicInspector(SETTINGS, client(FakeDecisions({"matter": None}))).matter(self.VIEW)
        self.assertEqual((refused.probabilities, encode_inspection(refused)), ({}, None))


class ManualTests(unittest.TestCase):
    """Any human decision keeps the machine away."""

    def test_edited_topics(self) -> None:
        """Every kind of edit counts; an untouched topic has none."""

        self.assertFalse(edited_by_user({"hidden": None, "name_override": None}))
        for topic_field in ("hidden", "name_override", "domain_override", "review_locked", "trend_blocked_until"):
            self.assertTrue(edited_by_user({topic_field: "x"}), topic_field)


if __name__ == "__main__":
    unittest.main()
