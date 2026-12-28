"""Unit tests for the event-level scorer (standard library only)."""

import json
import re
import unittest
from pathlib import Path

from event_scoring import SeriesTopic, held_events, pick_event_posts, score_events, topic_event, validate_events

SET_DIR = Path(__file__).parent / "sets" / "benchmark-prod-v1"


def posts(prefix: str, count: int, start: int = 0) -> frozenset[str]:
    """Return `count` post IDs with a prefix."""

    return frozenset(f"{prefix}{number}" for number in range(start, start + count))


def event(**changes) -> dict:
    """Return a valid event entry with the given changes."""

    return {"name": "X", "kind": "EVENT", "should_open": True, "posts_from": "all", "post_patterns": "x"} | changes


def document(**events) -> dict:
    """Return a benchmark document where events `a` and `b` must not merge."""

    return {"meta": {"large_posts": 100, "due_trends_min_share": 0.5}, "events": events, "must_not_merge": [{"events": ["a", "b"], "rule": 4, "why": "test"}]}


class PickTests(unittest.TestCase):
    """Choosing the posts that certainly belong to an event."""

    def test_post_needs_every_series_and_the_name(self) -> None:
        """Only a post both series agree on, whose opening names the event, is kept."""

        events = {"a": event(topics={"s": ["t"], "r": ["u"]}, post_patterns="giáng sinh")}
        topics = {"s": {"t": frozenset({"1", "2", "3"})}, "r": {"u": frozenset({"2", "3", "4"})}}
        openings = {"1": "giáng sinh", "2": "Giáng Sinh", "3": "bóng đá", "4": "giáng sinh"}
        self.assertEqual(pick_event_posts(events, topics, openings, 1), {"a": ["2"]})
        events["a"]["posts_from"] = "any"
        self.assertEqual(pick_event_posts(events, topics, openings, 1), {"a": ["1", "2", "4"]})

    def test_shared_excluded_and_rare_posts_are_left_out(self) -> None:
        """A post naming two events belongs to neither, excludes apply, and small events are dropped."""

        events = {"a": event(post_patterns="alpha", post_excludes="ad"), "b": event(post_patterns="beta")}
        openings = {"1": "alpha", "2": "alpha beta", "3": "alpha ad", "4": "alpha", "5": "beta"}
        self.assertEqual(pick_event_posts(events, {}, openings, 2), {"a": ["1", "4"]})


class ScoreTests(unittest.TestCase):
    """Scoring the topics of a series."""

    def setUp(self) -> None:
        """Two events: `a` is large and `b` is small."""

        self.event_posts = {"a": sorted(posts("a", 100)), "b": sorted(posts("b", 40))}
        self.event_of = {post: key for key, members in self.event_posts.items() for post in members}

    def score(self, *topics: SeriesTopic, **events) -> dict:
        """Score topics against events `a` and `b`."""

        return score_events(document(**{"a": event(), "b": event(should_open="optional")} | events), self.event_posts, topics)

    def test_topic_event_and_held_events(self) -> None:
        """Unknown posts do not count, a majority decides, and a few stray posts are not a merge."""

        self.assertEqual(topic_event(posts("a", 20) | posts("b", 5) | posts("z", 500), self.event_of), "a")
        self.assertIsNone(topic_event(posts("a", 7), self.event_of))
        self.assertEqual(held_events(posts("a", 30) | posts("b", 9), self.event_posts), ["a"])
        self.assertEqual(held_events(posts("a", 30) | posts("b", 10), self.event_posts), ["a", "b"])

    def test_split_event_and_duplicate_trends(self) -> None:
        """Extra live topics and extra trends are counted; a removed topic only counts as created."""

        report = self.score(SeriesTopic("1", "A", False, posts("a", 50), trends=1), SeriesTopic("2", "A2", False, posts("a", 20, 50), trends=1),
                            SeriesTopic("3", "A3", True, posts("a", 10, 80)))
        row = next(row for row in report["events"] if row["event"] == "a")
        self.assertEqual((row["state"], row["live_topics"], row["topics_created"], row["trend_topics"], row["found"]), ("several", 2, 3, 2, 0.8))
        self.assertEqual((report["all"]["extra_topics"], report["all"]["duplicate_trends"], report["all"]["missing"]), (1, 1, 1))
        self.assertEqual(report["large"]["events"], 1)

    def test_due_trends_pass_on_their_share(self) -> None:
        """One due event without a trend is listed but does not fail the series while the share is reached."""

        topics = SeriesTopic("1", "A", False, posts("a", 50), trends=1), SeriesTopic("2", "B", False, posts("b", 20))
        due = self.score(*topics, b=event())["due_trends"]
        self.assertEqual((due["opened"], due["events"], due["share"], due["met"], due["not_opened"]), (1, 2, 0.5, True, ["b"]))
        self.assertFalse(self.score(topics[1], b=event())["due_trends"]["met"])
        with self.assertRaises(ValueError):
            validate_events(document(a=event(), b=event()) | {"meta": {"due_trends_min_share": 1.5}})

    def test_forbidden_pair_counts_once_and_only_when_live(self) -> None:
        """Two live topics holding the same wrong pair are one wrong pair; a removed one is listed but not counted."""

        both = posts("a", 60) | posts("b", 20)
        self.assertEqual(self.score(SeriesTopic("1", "AB", False, both), SeriesTopic("2", "AB", False, both))["forbidden_pairs_merged"], 1)
        removed = self.score(SeriesTopic("1", "AB", True, both))
        self.assertEqual((removed["forbidden_pairs_merged"], len(removed["merged_events"])), (0, 1))
        row = next(row for row in self.score(SeriesTopic("1", "AB", False, both))["events"] if row["event"] == "b")
        self.assertEqual(row["state"], "merged")

    def test_events_that_may_merge_score_the_same_either_way(self) -> None:
        """One shared topic or one topic each gives both events a topic and a trend, and other events stay unaffected."""

        self.event_posts = {key: sorted(posts(key, 40)) for key in "abc"}
        doc = document(a=event(), b=event(), c=event()) | {"must_not_merge": [], "may_merge": [{"events": ["a", "b"], "why": "test"}]}
        score = lambda *topics: score_events(doc, self.event_posts, topics)
        split = score(SeriesTopic("1", "A", False, posts("a", 40), trends=1), SeriesTopic("2", "B", False, posts("b", 40), trends=1))
        # The nine stray posts push both events under half of the topic, which must not turn it into a mixed topic.
        merged = score(SeriesTopic("1", "AB", False, posts("a", 40) | posts("b", 40) | posts("c", 9), trends=1))
        for report in split, merged:
            self.assertEqual((report["all"]["one"], report["all"]["extra_topics"], report["all"]["duplicate_trends"], report["mixed_topics"]), (2, 0, 0, []))
            self.assertEqual((report["due_trends"]["not_opened"], report["forbidden_pairs_merged"]), (["c"], 0))
        self.assertEqual(score(SeriesTopic("1", "AC", False, posts("a", 40) | posts("c", 39)))["all"]["merged"], 1)
        with self.assertRaises(ValueError):
            validate_events(doc | {"must_not_merge": [{"events": ["a", "b"], "rule": 4, "why": "test"}]})

    def test_mixed_topic_is_not_a_new_story(self) -> None:
        """A topic with many event posts but no majority is mixed; one without event posts is unlisted."""

        self.event_posts["c"] = sorted(posts("c", 40))
        topics = SeriesTopic("1", "M", False, posts("a", 10) | posts("b", 10) | posts("c", 10)), SeriesTopic("2", "N", False, posts("z", 50))
        report = self.score(*topics, c=event())
        self.assertEqual(([topic["name"] for topic in report["mixed_topics"]], report["live_topics_outside_list"]), (["M"], 1))

    def test_facets(self) -> None:
        """An event needs its parts, an incident must have none, and a series without facets is not checked."""

        parts = event(facets=[{"name": "Cờ", "patterns": "cờ"}, {"name": "Võ", "patterns": "võ"}])
        met = lambda names, entry: self.score(SeriesTopic("1", "A", False, posts("a", 50), names), a=entry)["events"][0]["facets"]
        self.assertEqual(met(("Cờ vua",), parts), {"met": False, "missing": ["Võ"], "unexpected": []})
        self.assertTrue(met((), event(kind="INCIDENT"))["met"])
        self.assertFalse(met(("Phản ứng",), event(kind="INCIDENT"))["met"])
        self.assertIsNone(met(None, parts))


class BenchmarkFileTests(unittest.TestCase):
    """The committed `benchmark-prod-v1` files."""

    def test_files_are_valid_and_hold_no_text(self) -> None:
        """Events validate, no post belongs to two events, and post files carry IDs only."""

        doc = json.loads((SET_DIR / "events.json").read_text(encoding="utf-8"))
        events, stored = validate_events(doc), json.loads((SET_DIR / "posts.json").read_text(encoding="utf-8"))
        self.assertEqual(set(events), set(stored["events"]) | set(stored["too_few_posts"]))
        ids = [post for entry in stored["events"].values() for post in entry["content_item_ids"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(re.fullmatch(r"[\w:.\-]{1,120}", post) for post in ids))
        self.assertTrue(all(len(entry["content_item_ids"]) >= doc["meta"]["min_posts"] for entry in stored["events"].values()))

    def test_bad_documents_are_rejected(self) -> None:
        """Broken patterns, incidents with facets and unknown pairs fail loudly."""

        for changes in ({"post_patterns": "("}, {"kind": "INCIDENT", "facets": [{"name": "x", "patterns": "x"}]}, {"kind": "NOPE"}):
            with self.assertRaises(ValueError):
                validate_events(document(a=event(**changes), b=event()))
        with self.assertRaises(ValueError):
            validate_events(document(a=event()))


if __name__ == "__main__":
    unittest.main()
