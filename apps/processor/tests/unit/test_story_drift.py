"""Off-story trend analyses keep the trend's content and end it within the same run (v0.9.1 plan 3.9)."""

from __future__ import annotations

import unittest

from trend_processor.steps.analyze_trends import keep_story_content, story_drift_ends

PREVIOUS = {
    "title": "Ông Thân Nhơn được khen thưởng", "development": "Ông Thân Nhơn được khen thưởng",
    "summary": "Ông Thân Nhơn kéo bạn khỏi đường ray.", "key_events": ["cứu người"],
    "entities": ["Thân Nhơn"], "recommendations": ["r"], "guidance": {"marketing": {"stance": "RIDE"}},
    "description_status": "OK", "incomplete_reason": None, "sentiment": {"positive": 0.9}, "sentiment_choice": "POSITIVE",
    "risk": "LOW", "risk_probabilities": {"LOW": 0.9}, "judgement_status": {"sentiment": "OK", "risk": "OK", "on_story": "OK"},
    "on_story": "ON_STORY", "analyzed_run_id": "run-1",
}


def analysis(on_story: str | None, probabilities: dict[str, float] | None = None) -> dict:
    """A new analysis whose model output describes another story."""

    return {"title": "Ông Thân Nhơn được khen thưởng", "development": "Công an tạm giữ giáo viên",
            "summary": "Công an Sơn La tạm giữ giáo viên.", "key_events": ["tạm giữ"],
            "entities": ["Sơn La"], "recommendations": ["x"], "guidance": {"marketing": {"stance": "AVOID"}},
            "description_status": "OK", "incomplete_reason": None, "sentiment": {"negative": 0.9}, "sentiment_choice": "NEGATIVE",
            "risk": "HIGH", "risk_probabilities": {"HIGH": 0.9},
            "judgement_status": {"sentiment": "OK", "risk": "OK", "on_story": "OK"},
            "on_story": on_story, "on_story_probabilities": probabilities or {}, "analyzed_run_id": "run-2"}


class KeepStoryContentTests(unittest.TestCase):
    """What `trends.analysis` publishes after an analysis."""

    def test_drifted_analysis_keeps_the_last_on_story_content(self) -> None:
        """Title, summary, entities, guidance, sentiment and risk stay; the verdict and run move on; the drift is kept aside."""

        stored = analysis("DRIFTED", {"DRIFTED": 1.0})
        published = keep_story_content(stored, PREVIOUS, run_id="run-2")
        self.assertEqual((published["summary"], published["entities"], published["risk"], published["guidance"]),
                         (PREVIOUS["summary"], PREVIOUS["entities"], "LOW", PREVIOUS["guidance"]))
        self.assertEqual((published["on_story"], published["on_story_probabilities"], published["analyzed_run_id"]),
                         ("DRIFTED", {"DRIFTED": 1.0}, "run-2"))
        self.assertEqual(published["content_run_id"], "run-1")
        self.assertEqual(published["off_story_content"]["development"], "Công an tạm giữ giáo viên")
        self.assertEqual(published["development"], PREVIOUS["development"])
        self.assertEqual(published["off_story_content"]["entities"], ["Sơn La"])

    def test_on_story_analysis_is_published(self) -> None:
        """An on-story analysis replaces the content and names its own run."""

        stored = analysis("ON_STORY")
        published = keep_story_content(stored, PREVIOUS, run_id="run-2")
        self.assertEqual((published["summary"], published["content_run_id"], published["off_story_content"]),
                         (stored["summary"], "run-2", None))

    def test_first_analysis_has_nothing_to_keep(self) -> None:
        """Without a previous analysis the new one is published as it is."""

        stored = analysis("DRIFTED")
        self.assertEqual(keep_story_content(stored, None, run_id="run-2")["summary"], stored["summary"])

    def test_repeated_drift_keeps_the_original_content_run(self) -> None:
        """A second drifted analysis still shows the content of the last on-story run."""

        first = keep_story_content(analysis("DRIFTED"), PREVIOUS, run_id="run-2")
        second = keep_story_content({**analysis("ABSORBED"), "analyzed_run_id": "run-3"}, first, run_id="run-3")
        self.assertEqual((second["summary"], second["content_run_id"], second["on_story"]), (PREVIOUS["summary"], "run-1", "ABSORBED"))


class StoryDriftEndsTests(unittest.TestCase):
    """When a drifted trend ends within the run that found the drift."""

    def test_high_confidence_ends_at_once(self) -> None:
        """P(DRIFTED) + P(ABSORBED) >= 0.85 ends the trend on the first drifted analysis."""

        self.assertTrue(story_drift_ends({"on_story": "DRIFTED", "on_story_probabilities": {"DRIFTED": 0.6, "ABSORBED": 0.3}}, 1))

    def test_weak_drift_needs_a_streak(self) -> None:
        """A 0.75 verdict ends the trend only on the second off-story analysis in a row."""

        weak = {"on_story": "DRIFTED", "on_story_probabilities": {"DRIFTED": 0.75, "ON_STORY": 0.25}}
        self.assertFalse(story_drift_ends(weak, 1))
        self.assertTrue(story_drift_ends(weak, 2))

    def test_on_story_never_ends(self) -> None:
        """An on-story analysis keeps the trend open."""

        self.assertFalse(story_drift_ends({"on_story": "ON_STORY", "on_story_probabilities": {"DRIFTED": 0.9}}, 5))


if __name__ == "__main__":
    unittest.main()
