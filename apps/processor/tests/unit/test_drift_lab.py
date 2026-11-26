"""Story signals and closing-rule replay of the TOPIC_DRIFTED lab (plan v0.7 section 3.11 step 3)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

import numpy as np
from trend_processor.drift_lab import (
    StoryPoint,
    TrendStory,
    drift_close_hours,
    story_points,
)

T = datetime(2026, 11, 3, 11, tzinfo=timezone.utc)


def story(scope_before: str | None, points: list[tuple[float, float | None, str | None]]) -> TrendStory:
    """Build a measured trend from `(hours, story_cos, scope)` points."""

    rows = tuple(StoryPoint("t", f"r{index}", T + timedelta(hours=hours), hours, 10, 0.5, cos, scope)
                 for index, (hours, cos, scope) in enumerate(points))
    return TrendStory("t", "ECCO", "PEAKED", T, None, scope_before, rows)


class StoryPointTests(unittest.TestCase):
    """Item share and centred cosine against the members at opening."""

    def test_item_share_and_centred_cosine(self) -> None:
        """Shared items count per content item; the corpus centre is removed before the cosine."""

        centre = np.array([1.0, 1.0, 0.0])
        open_centre = np.array([0.0, 0.0, 1.0])
        share, cos = story_points({"d1": "i1", "d2": "i2", "d3": "i3", "d4": "i3"}, {"d1": "i1", "x": "i9"},
                                  [np.array([1.0, 1.0, 1.0]), np.array([1.0, 1.0, 1.0])], open_centre, centre)
        self.assertAlmostEqual(share, 1 / 3)
        self.assertAlmostEqual(cos, 1.0)
        self.assertEqual(story_points({}, {"d1": "i1"}, [], open_centre), (0.0, None))


class CloseRuleTests(unittest.TestCase):
    """When a rule would have closed a trend."""

    def test_container_closes_at_first_general(self) -> None:
        """A topic GENERAL before opening closes at its first GENERAL after; others never do by scope alone."""

        points = [(0, 0.9, "EVENT"), (6, 0.9, "EVENT"), (12, 0.9, "GENERAL")]
        self.assertEqual(drift_close_hours(story("GENERAL", points), min_cos=None, general_container=True), 12)
        self.assertIsNone(drift_close_hours(story("EVENT", points), min_cos=None, general_container=True))
        self.assertIsNone(drift_close_hours(story("GENERAL", points), min_cos=None, general_container=False))

    def test_cosine_needs_consecutive_runs(self) -> None:
        """A low cosine closes after `confirm` runs in a row; the opening run never counts."""

        points = [(0, 0.1, "EVENT"), (6, 0.3, "EVENT"), (12, 0.8, "EVENT"), (18, 0.3, "EVENT"), (24, 0.2, "EVENT")]
        self.assertEqual(drift_close_hours(story(None, points), min_cos=0.5, general_container=False), 6)
        self.assertEqual(drift_close_hours(story(None, points), min_cos=0.5, general_container=False, confirm=2), 24)


if __name__ == "__main__":
    unittest.main()
