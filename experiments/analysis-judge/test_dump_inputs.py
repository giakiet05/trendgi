"""Tests of the pure parts of the replay dump (plan v0.9 3.4 step 6); the MongoDB part runs in the processor container."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

# The dump imports the ground-truth scorer, which lives next door.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ground-truth"))

from dump_inputs import card_label, label_item, load_labels, stored_output, to_json  # noqa: E402


@dataclass(frozen=True)
class Post:
    """Stand-in for an evidence post dataclass."""

    published_at: datetime | None
    text: str


class ToJsonTests(unittest.TestCase):
    """Inputs become JSON-safe."""

    def test_nested_dataclass_tuple_and_datetime(self) -> None:
        """Dataclasses become dicts, tuples lists, datetimes ISO strings."""

        value = {"posts": (Post(datetime(2026, 11, 3, 5, tzinfo=timezone.utc), "a"), Post(None, "b")), "keywords": (("ecco", 0.5),)}
        encoded = to_json(value)
        self.assertEqual(encoded, {"posts": [{"published_at": "2026-11-03T05:00:00+00:00", "text": "a"},
                                             {"published_at": None, "text": "b"}], "keywords": [["ecco", 0.5]]})
        json.dumps(encoded)


class LabelItemTests(unittest.TestCase):
    """Topic labeling follows the ground-truth scorer's tracked label."""

    LABELS = {f"e{i}": "ecco" for i in range(4)} | {f"n{i}": "noise" for i in range(20)} | {"b0": "bigbang"}

    def test_container_topic_tracks_small_story_by_recall(self) -> None:
        """Four ECCO posts in a noisy topic still track `ecco`: they are all of the label's posts in the run."""

        members = ["e0", "e1", "e2", "e3", *[f"n{i}" for i in range(16)]]
        result = label_item(members, list(self.LABELS), self.LABELS)
        self.assertEqual(result["label"], "ecco")
        self.assertEqual(result["majority"], "noise")
        self.assertEqual(result["noise_share"], 0.8)
        self.assertEqual(result["labeled"], 20)

    def test_noise_topic_has_no_label(self) -> None:
        """A topic of noise posts tracks no label."""

        result = label_item(["n0", "n1", "b0"], list(self.LABELS), self.LABELS)
        self.assertIsNone(result["label"])

    def test_unlabeled_members_are_ignored(self) -> None:
        """Members missing from the label set do not count."""

        result = label_item(["x1", "x2"], ["x1", "x2"], self.LABELS)
        self.assertEqual((result["label"], result["labeled"], result["noise_share"], result["majority"]), (None, 0, None, None))


class CardLabelTests(unittest.TestCase):
    """Which reference card an output is held to."""

    def test_trend_keeps_minority_story(self) -> None:
        """The ECCO trend is held to its card although ECCO is a small share of its topic."""

        self.assertEqual(card_label("trend", {"label": "ecco", "majority": "noise"}), "ecco")

    def test_container_topic_gets_no_card(self) -> None:
        """A noise-majority topic tracking a story by recall is not held to the story's card."""

        self.assertIsNone(card_label("topic", {"label": "a2_prison_escape", "majority": "noise"}))

    def test_majority_topic_keeps_card(self) -> None:
        """A topic mostly about the story is held to its card."""

        self.assertEqual(card_label("topic", {"label": "olympia", "majority": "olympia"}), "olympia")


class LoadLabelsTests(unittest.TestCase):
    """Reading the label file."""

    def test_skips_unsure_rows_and_blank_lines(self) -> None:
        """Unsure labels are left out, as the scorer does."""

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "labels.jsonl"
            path.write_text('{"content_item_id": "a", "label": "ecco", "unsure": false}\n\n'
                            '{"content_item_id": "b", "label": "noise", "unsure": true}\n', encoding="utf-8")
            self.assertEqual(load_labels(str(path)), {"a": "ecco"})

    def test_invalid_line_raises_with_line_number(self) -> None:
        """A broken line is reported, not skipped."""

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "labels.jsonl"
            path.write_text("{oops\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, ":1:"):
                load_labels(str(path))


class StoredOutputTests(unittest.TestCase):
    """Baseline output extraction."""

    def test_missing_analysis_is_none(self) -> None:
        """An unanalyzed item has no baseline."""

        self.assertIsNone(stored_output(None, ("title",)))

    def test_picks_fields(self) -> None:
        """Only the requested fields are kept; absent ones become None."""

        self.assertEqual(stored_output({"title": "t", "extra": 1}, ("title", "summary")), {"title": "t", "summary": None})


if __name__ == "__main__":
    unittest.main()
