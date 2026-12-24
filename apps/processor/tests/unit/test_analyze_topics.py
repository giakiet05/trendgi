"""Pure helpers of ANALYZE_TOPICS and MATCH_TOPICS: when to write, what to read, how the timeline grows."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.sampling import pick
from trend_processor.processing.topic_writer import clean_name
from trend_processor.steps.analyze_topics import (
    MAX_EVENTS,
    MAX_POSTS,
    choose_posts,
    display,
    latest_development,
    merge_events,
    writing_reason,
)
from trend_processor.steps.match_topics import provisional_name

T = datetime(2026, 12, 10, tzinfo=timezone.utc)


def event(text: str, date: str | None = None, run: str = "old") -> dict:
    """Return one stored event."""

    return {"date": date, "text": text, "major": False, "first_seen_run_id": run, "first_seen_at": T}


class WritingReasonTests(unittest.TestCase):
    """Content is rewritten only when something changed."""

    TOPIC = {"_id": "t", "matter": "m", "analysis": {"identity_key": "k", "analyzed_run_id": "r1"}}

    def reason(self, topic: dict, runs: dict[str, set[str]], key: str = "k") -> str | None:
        """Judge a topic in run r2 with a member similarity threshold of 0.7."""

        return writing_reason(topic, key, "r2", lambda run: runs.get(run, set()), 0.7)

    def test_member_change_threshold(self) -> None:
        """Seven of ten shared members keep the content; fewer rewrite it."""

        ten = {f"d{n}" for n in range(10)}
        self.assertIsNone(self.reason(self.TOPIC, {"r1": set(sorted(ten)[:7]), "r2": ten}))
        self.assertEqual(self.reason(self.TOPIC, {"r1": set(sorted(ten)[:6]), "r2": ten}), "members changed")

    def test_other_reasons(self) -> None:
        """A topic without identity, a request and another model rewrite whatever the members."""

        same = {"r1": {"a"}, "r2": {"a"}}
        self.assertEqual(self.reason({"_id": "t", "analysis": None}, same), "new")
        self.assertEqual(self.reason({**self.TOPIC, "reanalyze_requested_at": T}, same), "requested")
        self.assertEqual(self.reason(self.TOPIC, same, key="other"), "model changed")

    def test_retry_and_expired_run(self) -> None:
        """A retry of the run that wrote it changes nothing; members of an expired run count as changed."""

        done = {**self.TOPIC, "analysis": {"identity_key": "k", "analyzed_run_id": "r2"}}
        self.assertIsNone(self.reason(done, {}))
        self.assertEqual(self.reason(self.TOPIC, {"r2": {"a"}}), "members changed")


class EventTests(unittest.TestCase):
    """The timeline only grows."""

    def test_recorded_events_are_kept_and_repeats_dropped(self) -> None:
        """An event with the same text is not recorded twice, and the first record wins."""

        merged = merge_events([event("Ly hôn", "2026-12-01")], [{"date": "2026-12-05", "text": "ly hôn", "major": True},
                                                               {"date": None, "text": "Kiện", "major": True}], run_id="new", evaluated_at=T)
        self.assertEqual([(e["text"], e["date"], e["first_seen_run_id"]) for e in merged], [("Ly hôn", "2026-12-01", "old"), ("Kiện", None, "new")])

    def test_retry_replaces_its_own_events(self) -> None:
        """Events the same run added before are replaced, not doubled."""

        merged = merge_events([event("A"), event("B", run="new")], [{"date": None, "text": "C", "major": False}], run_id="new", evaluated_at=T)
        self.assertEqual([e["text"] for e in merged], ["A", "C"])

    def test_oldest_are_dropped_first(self) -> None:
        """The timeline holds at most 40 events."""

        merged = merge_events([event(str(n)) for n in range(MAX_EVENTS)], [{"date": None, "text": "mới", "major": False}], run_id="n", evaluated_at=T)
        self.assertEqual((len(merged), merged[0]["text"], merged[-1]["text"]), (MAX_EVENTS, "1", "mới"))

    def test_latest_development(self) -> None:
        """The latest date wins over the recording order; undated events only count among themselves."""

        self.assertEqual(latest_development([event("B", "2026-12-09"), event("A", "2026-12-01"), event("?")]), "B")
        self.assertEqual(latest_development([event("x"), event("y")]), "y")
        self.assertIsNone(latest_development([]))


class ChoosePostsTests(unittest.TestCase):
    """Central posts, then one recent post per platform, then a random sample."""

    def test_roles_and_limits(self) -> None:
        """Five central, five recent from five platforms and the rest sampled, 18 in total."""

        sources = ("facebook", "news", "threads", "tiktok", "youtube")
        members = [{"document_id": f"m-{s}-{n}", "source": s, "published_at": T - timedelta(minutes=n)} for s in sources for n in range(5)]
        central, sample = [f"c{n}" for n in range(10)], [f"s{n}" for n in range(20)]
        texts = {key: "nội dung " * 10 for key in [*central, *sample, *(m["document_id"] for m in members)]}
        chosen = choose_posts(central, sample, members, texts)
        roles = [role for _id, role in chosen]
        self.assertEqual((len(chosen), roles.count("representative"), roles.count("recent"), roles.count("sample")), (MAX_POSTS, 5, 5, 8))
        self.assertEqual({key for key, role in chosen if role == "recent"}, {f"m-{s}-0" for s in sources})

    def test_prefers_substance_and_skips_blank_posts(self) -> None:
        """A longer recent post beats a newer empty one; a short one is used when nothing else exists."""

        members = [{"document_id": "new", "source": "news", "published_at": T}, {"document_id": "long", "source": "news", "published_at": T - timedelta(hours=1)},
                   {"document_id": "short", "source": "tiktok", "published_at": T}]
        texts = {"new": "ngắn", "long": "dài " * 30, "short": "ngắn", "blank": "  "}
        chosen = dict(choose_posts(["blank", "missing"], [], members, texts))
        self.assertEqual(list(chosen)[:2], ["long", "short"])
        self.assertNotIn("blank", chosen)


class NameTests(unittest.TestCase):
    """Names before and after a human or the model wrote one."""

    def test_provisional_name(self) -> None:
        """The title of the central post, else its first sentence, else a short ID."""

        self.assertEqual(provisional_name({"parts": {"title": " Bão số 9 "}, "analysis_text": "x"}, "t"), "Bão số 9")
        self.assertEqual(provisional_name({"parts": {}, "analysis_text": "\nCâu đầu. Câu sau"}, "t"), "Câu đầu")
        self.assertEqual(provisional_name(None, "abcdefghij"), "topic abcdefgh")
        self.assertLessEqual(len(provisional_name({"analysis_text": "a" * 500}, "t")), 120)

    def test_overrides_win(self) -> None:
        """A user's name and domain replace the model's."""

        topic = {"_id": "t", "name": "Máy", "domain": "NEWS"}
        self.assertEqual(display(topic), ("Máy", "NEWS"))
        self.assertEqual(display({**topic, "name_override": "Người", "domain_override": {"value": "DRAMA"}}), ("Người", "DRAMA"))

    def test_sample_is_reproducible(self) -> None:
        """The same seed samples the same posts in member order."""

        members = [str(n) for n in range(100)]
        self.assertEqual(pick(members, 30, 7), pick(members, 30, 7))
        self.assertEqual(pick(members, 30, 7), sorted(pick(members, 30, 7), key=int))
        self.assertEqual(pick(members[:5], 30, 7), members[:5])

    def test_sample_barely_moves_with_the_cluster(self) -> None:
        """Each post keeps its place in the draw, so a cluster that changed a little shows the model almost the same posts."""

        members = [str(number) for number in range(200)]
        before, after = set(pick(members, 20, 7)), set(pick([*members[10:], *(f"new-{number}" for number in range(10))], 20, 7))
        self.assertGreaterEqual(len(before & after), 16)
        self.assertNotEqual(before, set(pick(members, 20, 8)))


class CleanNameTest(unittest.TestCase):
    """The filler word before a story name is dropped even when the model keeps writing it."""

    def test_drops_the_filler_and_keeps_real_words(self) -> None:
        """Only the filler goes; a crop season and an empty rest stay as written."""

        for raw, expected in (("Vụ tấn công sàn Binance", "Tấn công sàn Binance"), ("Vụ án lừa đảo của A", "Lừa đảo của A"),
                              ("vụ việc cháy chợ", "Cháy chợ"), ("Binance bị hack", "Binance bị hack"),
                              ("Vụ mùa 2026 ở miền Bắc", "Vụ mùa 2026 ở miền Bắc"), ("Vụ", "Vụ")):
            with self.subTest(raw):
                self.assertEqual(clean_name(raw), expected)


if __name__ == "__main__":
    unittest.main()
