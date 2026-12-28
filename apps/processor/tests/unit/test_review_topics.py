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
    seen_from_other_side,
    younger_is_wider,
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
    """What an answer does to a topic or a pair, at the exact limits."""

    def test_matter(self) -> None:
        """More than half passes, a third to half is watched, less goes."""

        self.assertEqual([judge_matter(count / 30) for count in (30, 16, 15, 10, 9, 0)], [KEPT, KEPT, WATCH, WATCH, REMOVED, REMOVED])

    def test_pair(self) -> None:
        """A part is merged like the same story, whichever way round; only a sure "different" is remembered."""

        cases = [((0.7, 0.0, 0.3), MERGED), ((0.2, 0.5, 0.3), MERGED), ((0.0, 0.7, 0.3), MERGED), ((0.3, 0.39, 0.31), UNSURE),
                 ((0.1, 0.2, 0.7), DIFFERENT), ((0.1, 0.25, 0.65), UNSURE)]
        for (same, part, different), outcome in cases:
            with self.subTest(same=same, part=part):
                for inner, outer in (("FIRST_IN_SECOND", "SECOND_IN_FIRST"), ("SECOND_IN_FIRST", "FIRST_IN_SECOND")):
                    self.assertEqual(judge_pair({"SAME": same, inner: part, outer: 0.0, "DIFFERENT": different}, 0.70), outcome)

    def test_the_wider_topic_stays(self) -> None:
        """The younger topic survives only when the older one is most likely a part of it."""

        cases = [((0.1, 0.8, 0.0), True), ((0.1, 0.0, 0.8), False), ((0.6, 0.3, 0.0), False), ((0.4, 0.4, 0.0), False), ((0.0, 0.4, 0.4), False)]
        for (same, first, second), wider in cases:
            with self.subTest(same=same, first=first, second=second):
                answer = {"SAME": same, "FIRST_IN_SECOND": first, "SECOND_IN_FIRST": second, "DIFFERENT": 0.1}
                self.assertEqual(younger_is_wider(answer), wider)
                self.assertEqual(seen_from_other_side(answer), {"SAME": same, "FIRST_IN_SECOND": second, "SECOND_IN_FIRST": first, "DIFFERENT": 0.1})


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

        self.assertEqual([len(self.pairs(*case)) for case in ((0.70, 0), (0.699, 14), (0.1, 15))], [1, 0, 1])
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


    def test_a_day_takes_five_and_nothing_is_pushed_out(self) -> None:
        """Turning points go first, and the surviving topic keeps all of its own events so the merge can be undone."""

        added = [{"date": "2026-12-01", "text": str(n), "major": n == 7} for n in range(8)]
        merged = merge_events([{"date": "2026-12-02", "text": "A"}], added, from_topic="young", check_id="c1")
        self.assertEqual([event["text"] for event in merged], ["0", "1", "2", "3", "7", "A"])


class InspectorTests(unittest.TestCase):
    """One call per topic or pair, answered with probabilities only."""

    VIEW = TopicView("Harry Kane", "Đoạt Quả bóng Vàng", ["bài  một\nhai", "y" * 500], ["neo 1", "neo 2", "neo 3"])

    def test_rendering(self) -> None:
        """Posts are flattened and clipped; a pair shows two anchors of each topic."""

        text = render_matter(self.VIEW)
        self.assertIn("1. bài một hai", text)
        self.assertLessEqual(max(len(line) for line in text.split("Posts:\n")[1].splitlines()), 404)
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
        refused = LLMTopicInspector(SETTINGS, client(FakeDecisions({"post_2": None}))).matter(self.VIEW)
        self.assertEqual((refused.probabilities, encode_inspection(refused)), ({}, None))

    def test_posts_are_judged_one_by_one_and_counted_here(self) -> None:
        """A post counts from one half on; the share is what the rule reads."""

        fake = FakeDecisions({"post_1": 0.5, "post_2": 0.49, "post_3": 0.9})
        answer = LLMTopicInspector(SETTINGS, client(fake)).matter(TopicView("A", "B", ["x", "y", "z"]))
        self.assertAlmostEqual(answer.probabilities["ON_MATTER"], 2 / 3)
        self.assertEqual([question["name"] for question in fake.calls[0]["questions"]], ["post_1", "post_2", "post_3"])
        self.assertEqual(len(fake.calls), 1)


class ManualTests(unittest.TestCase):
    """Any human decision keeps the machine away."""

    def test_edited_topics(self) -> None:
        """Every kind of edit counts; an untouched topic has none."""

        self.assertFalse(edited_by_user({"hidden": None, "name_override": None}))
        for topic_field in ("hidden", "name_override", "domain_override", "event_edits", "review_locked", "trend_blocked_until"):
            self.assertTrue(edited_by_user({topic_field: "x"}), topic_field)


if __name__ == "__main__":
    unittest.main()
