"""Topic analysis history and the trend's snapshot of its topic at opening (plan v0.7, T3 and T4)."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from trend_processor.steps.analyze_topics import history_record
from trend_processor.steps.analyze_trends import trend_history_record
from trend_processor.steps.evaluate_trends import off_story_streak, topic_at_open

T = datetime(2026, 11, 3, 11, tzinfo=timezone.utc)


class HistoryRecordTests(unittest.TestCase):
    """One `topic_analyses` record per analysis."""

    def test_keeps_scope_name_and_context(self) -> None:
        """The record carries what changes over time plus the run, time, namespace and member count."""

        stored = {"name": "Ra mắt iPhone Duo", "summary": "Tóm tắt.", "scope": "EVENT", "scope_probabilities": {"EVENT": 0.8},
                  "coherence": "COHERENT", "flagged": False, "identity_key": "k", "model": "m", "prompt_version": "v5",
                  "analyzed_at": T, "usage": {"input_tokens": 1}, "search_queries": ["iphone duo"], "key_points": ["a"]}
        record = history_record({"_id": "topic-1", "size": 46}, stored, run_id="run-1", evaluated_at=T,
                                namespace="bt-66k", reason="members changed")
        self.assertEqual({key: record[key] for key in ("topic_id", "run_id", "evaluated_at", "namespace", "reason", "member_count",
                                                       "name", "scope", "coherence")},
                         {"topic_id": "topic-1", "run_id": "run-1", "evaluated_at": T, "namespace": "bt-66k", "reason": "members changed",
                          "member_count": 46, "name": "Ra mắt iPhone Duo", "scope": "EVENT", "coherence": "COHERENT"})
        self.assertNotIn("search_queries", record)
        self.assertNotIn("_id", record)

    def test_keeps_call_statuses(self) -> None:
        """Description and judgement statuses survive, so the compliance rate can be counted per call (plan v0.9 P2)."""

        stored = {"description_status": "INCOMPLETE", "incomplete_reason": "max_output_tokens",
                  "judgement_status": {"coherence": "OK", "scope": "REFUSED"}}
        record = history_record({"_id": "topic-1", "size": 3}, stored, run_id="run-1", evaluated_at=T, namespace=None, reason="new")
        self.assertEqual((record["description_status"], record["incomplete_reason"], record["judgement_status"]),
                         ("INCOMPLETE", "max_output_tokens", {"coherence": "OK", "scope": "REFUSED"}))


class TrendHistoryRecordTests(unittest.TestCase):
    """One `trend_analyses` record per analysis."""

    def test_keeps_call_statuses(self) -> None:
        """The trend record keeps the same statuses as the topic record."""

        stored = {"title": "T", "description_status": "REFUSED", "incomplete_reason": None,
                  "on_story": "DRIFTED", "on_story_probabilities": {"ON_STORY": 0.04, "DRIFTED": 0.76, "ABSORBED": 0.20},
                  "judgement_status": {"sentiment": "OK", "risk": "OK"}}
        record = trend_history_record({"_id": "trend-1", "topic_id": "topic-1", "status": "CANDIDATE"}, stored, model_title="T",
                                      run_id="run-1", evaluated_at=T, namespace=None, reason="new or changed")
        self.assertEqual((record["description_status"], record["incomplete_reason"], record["judgement_status"]),
                         ("REFUSED", None, {"sentiment": "OK", "risk": "OK"}))
        self.assertEqual(record["on_story_probabilities"], {"ON_STORY": 0.04, "DRIFTED": 0.76, "ABSORBED": 0.20})

    def test_off_story_streak_counts_leading_drifted_or_absorbed(self) -> None:
        """Consecutive leading DRIFTED/ABSORBED labels are counted; ON_STORY or None breaks the streak."""

        self.assertEqual(off_story_streak(["DRIFTED", "ABSORBED", "ON_STORY"]), 2)
        self.assertEqual(off_story_streak(["DRIFTED", None, "DRIFTED"]), 1)
        self.assertEqual(off_story_streak(["ON_STORY", "DRIFTED", "DRIFTED"]), 0)
        self.assertEqual(off_story_streak([]), 0)


class TopicAtOpenTests(unittest.TestCase):
    """What the trend remembers of its topic."""

    def test_prefers_llm_name_and_keeps_detection_scope(self) -> None:
        """The LLM name wins over the keyword name; the scope is the one detection used."""

        topic = {"name": "iphone, duo, apple", "analysis": {"name": "Ra mắt iPhone Duo", "summary": "Tóm tắt.", "scope": "GENERAL"}}
        self.assertEqual(topic_at_open(topic, "EVENT"), {"name": "Ra mắt iPhone Duo", "summary": "Tóm tắt.", "scope": "EVENT"})

    def test_unanalyzed_topic(self) -> None:
        """A topic without analysis keeps its keyword name and no scope."""

        self.assertEqual(topic_at_open({"name": "lao động, lương"}, None), {"name": "lao động, lương", "summary": None, "scope": None})


if __name__ == "__main__":
    unittest.main()
