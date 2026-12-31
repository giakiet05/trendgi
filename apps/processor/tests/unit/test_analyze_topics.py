"""Pure helpers of ANALYZE_TOPICS and MATCH_TOPICS: when to write, what to read, how the timeline grows."""

from __future__ import annotations

import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone

from trend_processor.processing.event_edits import shown_events, withdrawn_events
from trend_processor.processing.event_filter import EventVerdict, EventVerdicts
from trend_processor.processing.llm_cache import AnalysisCache
from trend_processor.processing.llm_common import OK, REFUSED, CallIdentity
from trend_processor.processing.sampling import pick
from trend_processor.processing.timeline import years_in
from trend_processor.processing.topic_writer import (
    BACKGROUND,
    EvidencePost,
    Identity,
    TopicEvidence,
    Writing,
    clean_name,
)
from trend_processor.steps.analyze_topics import (
    MAX_EVENTS,
    MAX_NEW_POSTS,
    MAX_POSTS,
    AnalyzeTopicsStep,
    Draft,
    choose_posts,
    choose_reading,
    display,
    flaw_rank,
    flaws_of,
    has_wrong_year,
    latest_development,
    merge_events,
    reading_order,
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


def edit(original: str, *, run: str = "old", text: str | None = None, date: str | None = None, deleted: bool = False,
         original_date: str | None = None) -> dict:
    """Build a user's edit of an event as the server stores it."""

    return {"first_seen_run_id": run, "original_text": original, "original_date": original_date, "original_major": False,
            "date": date, "text": text or original, "major": False, "deleted": deleted, "at": T}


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
        """The timeline holds at most 60 events."""

        merged = merge_events([event(str(n), f"2026-{1 + n // 28:02}-{1 + n % 28:02}") for n in range(MAX_EVENTS)], [{"date": None, "text": "mới", "major": False}], run_id="n", evaluated_at=T)
        self.assertEqual((len(merged), merged[0]["text"], merged[-1]["text"]), (MAX_EVENTS, "1", "mới"))

    def test_a_day_holds_five_events_over_all_runs(self) -> None:
        """A full day takes nothing minor; a turning point replaces the oldest minor event. A retry ends the same."""

        day = "2026-12-12"
        held = [event("lớn", day) | {"major": True}, *(event(f"cũ {n}", day) for n in range(4))]
        new = [{"date": day, "text": "phụ", "major": False}, {"date": day, "text": "bước ngoặt", "major": True}, {"date": "2026-12-13", "text": "hôm sau", "major": False}]
        merged = merge_events(held, new, run_id="new", evaluated_at=T)
        self.assertEqual([e["text"] for e in merged], ["lớn", "cũ 1", "cũ 2", "cũ 3", "bước ngoặt", "hôm sau"])
        self.assertEqual(merge_events(merged, new, run_id="new", evaluated_at=T), merged)

    def test_a_full_day_of_turning_points_stays(self) -> None:
        """Nothing major is ever pushed out, and an old day over the limit keeps what it has."""

        major = [event(f"lớn {n}", "2026-12-12") | {"major": True} for n in range(5)]
        extra = [{"date": "2026-12-12", "text": "nữa", "major": True}]
        self.assertEqual(merge_events(major, extra, run_id="new", evaluated_at=T), major)
        old = [event(f"cũ {n}", "2026-12-12") for n in range(9)]
        self.assertEqual([e["text"] for e in merge_events(old, extra, run_id="new", evaluated_at=T)], [*(f"cũ {n}" for n in range(1, 9)), "nữa"])

    def test_undated_events_count_for_the_day_they_were_recorded(self) -> None:
        """Without a date the limit still holds."""

        new = [{"date": None, "text": str(n), "major": False} for n in range(8)]
        self.assertEqual(len(merge_events([], new, run_id="new", evaluated_at=T)), 5)

    def test_a_corrected_event_keeps_its_place_and_a_deleted_one_gives_its_up(self) -> None:
        """What a user touched stays recorded as it was; only a deleted event frees a place in its day."""

        day = "2026-12-12"
        held = [event(f"cũ {n}", day) for n in range(5)]
        fixed = edit("cũ 0", text="đã sửa", date=day)
        minor, major = [{"date": day, "text": "phụ", "major": False}], [{"date": day, "text": "bước ngoặt", "major": True}]
        self.assertEqual([e["text"] for e in merge_events(held, major, run_id="new", evaluated_at=T, edits=[fixed])],
                         ["cũ 0", "cũ 2", "cũ 3", "cũ 4", "bước ngoặt"])
        self.assertEqual(merge_events(held, minor, run_id="new", evaluated_at=T, edits=[fixed]), held)
        gone = merge_events(held, minor, run_id="new", evaluated_at=T, edits=[edit("cũ 1", deleted=True)])
        self.assertEqual([e["text"] for e in gone], [*(f"cũ {n}" for n in range(5)), "phụ"])
        moved = merge_events(held, minor, run_id="new", evaluated_at=T, edits=[edit("cũ 0", text="cũ 0", date="2026-12-01")])
        self.assertEqual(moved[-1]["text"], "phụ")
        self.assertEqual(merge_events(held, [{"date": None, "text": "Đã sửa", "major": False}], run_id="new", evaluated_at=T, edits=[fixed]), held)

    def test_readers_see_the_edited_timeline(self) -> None:
        """Edits name an event by run and text; the recorded versions only come back for the event check."""

        topic = {"events": [event("sai", "2026-12-01"), event("xóa", "2026-12-05"), event("sai", "2026-12-02", run="other")],
                 "event_edits": [edit("sai", text="đúng", date="2026-12-03"), edit("xóa", deleted=True, original_date="2026-12-05")]}
        self.assertEqual([(e["text"], e["date"]) for e in shown_events(topic)], [("đúng", "2026-12-03"), ("sai", "2026-12-02")])
        self.assertEqual(withdrawn_events(topic), [{"date": None, "text": "sai"}, {"date": "2026-12-05", "text": "xóa"}])
        self.assertEqual((shown_events({"events": None}), withdrawn_events({"event_edits": None})), ([], []))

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


class ChooseReadingTests(unittest.TestCase):
    """Three central posts, then only posts the writer never read."""

    SOURCES = ("facebook", "news", "threads", "tiktok", "youtube")

    def read_topic(self, size: int, read: set[str], since: datetime | None = None, seed: int = 42) -> list[tuple[str, str]]:
        """Choose from a topic with `size` posts per platform, one an hour; the first three posts are the central ones."""

        members = [{"document_id": f"{source}-{n:03}", "source": source, "published_at": T - timedelta(hours=n)} for source in self.SOURCES for n in range(size)]
        central, recent, sample = reading_order([row["document_id"] for row in members[:5]], members[::-1], read, since, seed)
        return choose_reading(central, recent, sample, read, {row["document_id"]: "nội dung " * 10 for row in members})

    def test_first_writing(self) -> None:
        """Everything is new: 3 central posts, the newest of the platforms they leave out and a sample, 18 in total."""

        roles = [role for _id, role in self.read_topic(40, set())]
        self.assertEqual((roles.count("representative"), roles.count("recent"), roles.count("sample")), (3, 4, 11))

    def test_nothing_is_read_twice_but_the_central_posts(self) -> None:
        """Over many runs no post comes back as new, and the same run chooses the same posts."""

        read: set[str] = set()
        for _run in range(12):
            chosen = self.read_topic(40, read)
            self.assertEqual(chosen, self.read_topic(40, read))
            fresh = {key for key, role in chosen if role != BACKGROUND}
            self.assertFalse(fresh & read)
            self.assertLessEqual(len(chosen), MAX_POSTS)
            self.assertEqual([key for key, role in chosen if role == BACKGROUND], ["facebook-000", "facebook-001", "facebook-002"] if read else [])
            read |= {key for key, _role in chosen}

    def test_reads_little_when_little_is_new(self) -> None:
        """Two unread posts give two new posts; none gives only the background."""

        everything = {f"{source}-{n:03}" for source in self.SOURCES for n in range(4)}
        chosen = self.read_topic(4, everything - {"news-003", "tiktok-001"})
        self.assertEqual({key for key, role in chosen if role != BACKGROUND}, {"news-003", "tiktok-001"})
        self.assertEqual({role for _id, role in self.read_topic(4, everything)}, {BACKGROUND})

    def test_posts_since_the_last_writing_come_first(self) -> None:
        """Unread posts of the last hours are read before the older ones nobody read either."""

        chosen = self.read_topic(40, {"facebook-000"}, since=T - timedelta(hours=6))
        hours = [int(key.split("-")[1]) for key, role in chosen if role in ("recent", "sample")]
        self.assertEqual((len(hours), max(hours) < 6), (MAX_NEW_POSTS, True))

    def test_blank_and_short_posts(self) -> None:
        """A post without text is never read; a short one only when nothing better is left."""

        texts = {"blank": " ", "short": "ngắn", "long": "dài " * 30, "other": "dài " * 30}
        chosen = choose_reading(["blank"], [("news", "short"), ("news", "long")], ["other"], set(), texts)
        self.assertEqual(chosen, [("long", "recent"), ("other", "sample"), ("short", "sample")])


USAGE = {"input_tokens": 1, "cached_tokens": 0, "output_tokens": 1, "reasoning_tokens": 0}


class MemoryStore:
    """In-memory stand-in for the cache collection."""

    def __init__(self) -> None:
        """Start empty."""

        self.rows: dict[str, dict] = {}

    def find_one(self, query: dict) -> dict | None:
        """Return a stored row."""

        return self.rows.get(query["_id"])

    def replace_one(self, query: dict, row: dict, *, upsert: bool) -> None:
        """Store a row."""

        self.rows[query["_id"]] = row


class ScriptedModel:
    """Writer and event check that play back prepared answers.

    Attributes:
        answers: One entry per writing: an error to raise, a status, or `(missing, actions, events)`.
        calls: Writings and checks made.
        summaries: What each check was given as the summary.
    """

    identity = CallIdentity("fake", "fake", "", "v1")

    def __init__(self, *answers: Exception | str | tuple[float, int, int]) -> None:
        """Set the answers."""

        self.answers, self.calls, self.summaries = list(answers), Counter(), []

    def write(self, _evidence: TopicEvidence) -> Writing:
        """Play the next answer; the summary carries its number and what the check will say."""

        answer = self.answers[self.calls["write"]]
        self.calls["write"] += 1
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, Writing):
            return answer
        if isinstance(answer, str):
            return Writing(answer, usage=USAGE)
        missing, actions, events = answer
        advice = {"actions": [f"Làm việc {n}" for n in range(actions)]}
        return Writing(OK, identity=Identity("s", "m", "n", "NEWS"), usage=USAGE, content={
            "summary": f"{self.calls['write']} {missing}", "new_events": [{"date": None, "text": f"Việc {n}", "major": False} for n in range(events)],
            "marketing": advice, "social_management": {"actions": [f"Làm việc {n}" for n in range(5)]}})

    def check(self, _subject: str, _matter: str, _recorded: list, new: list, summary: str) -> EventVerdicts:
        """Return the probability the newest summary names."""

        self.calls["check"] += 1
        self.summaries.append(summary)
        return EventVerdicts(tuple(EventVerdict(0.0, 0.0) for _event in new), float(summary.split()[-1]), USAGE)


class DraftTests(unittest.TestCase):
    """A flawed writing is written again, at most twice."""

    def draft(self, model: ScriptedModel, cache: AnalysisCache | None = None) -> Draft:
        """Write one new topic with the prepared answers."""

        step = AnalyzeTopicsStep(None)
        step._writer = step._filter = model
        evidence = TopicEvidence(1, {"news": 1}, [EvidencePost("d1", "bài", "news", "01/12", "recent")])
        return step._draft(evidence, cache or AnalysisCache(None, enabled=False), 0.7, "r1", "t1", fresh=False)

    def test_attempts(self) -> None:
        """Writing stops at the first clean answer; otherwise the first answer with the fewest flaws is kept."""

        good, missing, few = (0.69, 5, 1), (0.7, 5, 1), (0.0, 4, 1)
        for name, answers, kept, rewrites, flaws in (
            ("clean", [good], 1, 0, ()),
            ("missing event", [missing, good], 2, 1, ()),
            ("few suggestions", [few, good], 2, 1, ()),
            ("no opening event", [(0.0, 5, 0), good], 2, 1, ()),
            ("a missing event is worse", [missing, few, missing], 2, 2, ("FEW_ACTIONS",)),
            ("equal flaws keep the first", [missing, missing, missing], 1, 2, ("MISSING_EVENT",)),
            ("a rewrite without events repairs nothing", [missing, (0.0, 5, 0), good], 3, 2, ()),
            ("failed rewrite", [missing, RuntimeError("down")], 1, 1, ("MISSING_EVENT",)),
            ("refused rewrite", [missing, REFUSED], 1, 1, ("MISSING_EVENT",)),
        ):
            with self.subTest(name):
                draft = self.draft(ScriptedModel(*answers))
                self.assertEqual((draft.result.content["summary"].split()[0], draft.rewrites, draft.flaws), (str(kept), rewrites, flaws))

    def test_a_rewrite_answers_for_what_was_left_out(self) -> None:
        """Later attempts are checked against the summary that told the missing event, so dropping it there does not count."""

        model = ScriptedModel((0.9, 5, 1), (0.8, 5, 1), (0.0, 5, 1))
        self.draft(model)
        self.assertEqual(model.summaries, ["1 0.9", "1 0.9 2 0.8", "1 0.9 3 0.0"])

    def test_an_update_after_a_flagged_answer_needs_an_event(self) -> None:
        """The same holds for a topic that already has its identity, where an empty list is normally fine."""

        evidence = TopicEvidence(1, {"news": 1}, [EvidencePost("d1", "bài", "news", "01/12", "recent")], identity=Identity("s", "m", "n", "NEWS"))
        empty = ScriptedModel((0.0, 5, 0)).write(evidence)
        self.assertEqual((flaws_of(evidence, empty, None, 0.7), flaws_of(evidence, empty, None, 0.7, needs_event=True)), ((), ("MISSING_EVENT",)))

    def test_a_year_nothing_gives_is_a_flaw(self) -> None:
        """An identity may name a year of the posts or of the newest post, seasons included; any other one is wrong."""

        def flawed(name: str, *posts: str) -> bool:
            """Tell whether a name is flawed after reading some posts published in December 2026."""

            evidence = TopicEvidence(1, {"news": 1}, [EvidencePost(str(n), post, "news", "24/12", "recent") for n, post in enumerate(posts)], latest_day="2026-12-24")
            return has_wrong_year(evidence, Identity(name, "Chuyện", name, "NEWS"))

        self.assertTrue(flawed("Giáng sinh 2025", "Noel năm nay vui quá"))
        self.assertFalse(flawed("Giáng sinh 2026", "Noel năm nay vui quá"))
        self.assertFalse(flawed("Giáng sinh", "Noel năm nay vui quá"))
        self.assertFalse(flawed("Ngoại hạng Anh 2026/27", "Vòng 17 Ngoại hạng Anh 2026-2027"))
        self.assertTrue(flawed("Ngoại hạng Anh 2024/25", "Vòng 17 Ngoại hạng Anh"))
        self.assertFalse(flawed("SEA Games 2027", "Hướng tới SEA Games 2027"))
        self.assertFalse(flawed("Kỷ niệm 1954", "70 năm ngày 10/10/1954"))
        self.assertEqual((years_in("2026-12-24"), years_in("tháng 12/2026"), years_in("mã 120265")), ({2026}, {2026}, set()))
        self.assertEqual(flaw_rank(("MISSING_EVENT", "FEW_ACTIONS")) < flaw_rank(("WRONG_YEAR",)), True)

    def test_first_writing_failed(self) -> None:
        """Without any answer the error goes up; a refusal is not asked again."""

        with self.assertRaises(RuntimeError):
            self.draft(ScriptedModel(RuntimeError("down")))
        self.assertEqual((self.draft(ScriptedModel(REFUSED)).result.status, self.draft(ScriptedModel(REFUSED)).rewrites), (REFUSED, 0))

    def test_max_output_tokens_retries_once(self) -> None:
        """Retry once when the first writing hits max_output_tokens, and stop if the retry also truncates."""

        truncated = Writing("INCOMPLETE", "max_output_tokens", usage=USAGE)
        recovered = self.draft(ScriptedModel(truncated, (0.0, 5, 1)))
        self.assertEqual((recovered.result.status, recovered.rewrites, len(recovered.calls)), (OK, 1, 3))

        model = ScriptedModel(truncated, truncated, (0.0, 5, 1))
        failed = self.draft(model)
        self.assertEqual((failed.result.status, failed.result.incomplete_reason, model.calls["write"]), ("INCOMPLETE", "max_output_tokens", 2))

        empty_model = ScriptedModel(Writing("INCOMPLETE", "empty_field", usage=USAGE), (0.0, 5, 1))
        empty = self.draft(empty_model)
        self.assertEqual((empty.result.status, empty_model.calls["write"]), ("INCOMPLETE", 1))

    def test_max_output_tokens_with_reasoning_tokens_skips_retry(self) -> None:
        """Skip retrying max_output_tokens when reasoning tokens consumed the output budget."""

        reasoning_usage = {**USAGE, "output_tokens": 4000, "reasoning_tokens": 3950}
        truncated = Writing("INCOMPLETE", "max_output_tokens", usage=reasoning_usage)
        model = ScriptedModel(truncated, (0.0, 5, 1))
        with self.assertLogs("trend_processor.steps.analyze_topics", level="WARNING") as logs:
            failed = self.draft(model)
        self.assertEqual((failed.result.status, failed.result.incomplete_reason, model.calls["write"]), ("INCOMPLETE", "max_output_tokens", 1))
        self.assertTrue(any("skipping retry" in line and "reasoning_tokens=3950" in line for line in logs.output))

    def test_add_usage_counts_unexpected_reasoning_only_on_live_calls(self) -> None:
        """Count reasoning violations only for live calls when no reasoning was expected."""

        from collections import Counter

        from trend_processor.steps.matter_check import add_usage

        counts: Counter[str] = Counter()
        usage = {**USAGE, "reasoning_tokens": 250}
        add_usage(counts, usage, hit=False, expect_no_reasoning=True)
        add_usage(counts, usage, hit=True, expect_no_reasoning=True)
        add_usage(counts, usage, hit=False, expect_no_reasoning=False)
        add_usage(counts, {**USAGE, "reasoning_tokens": 0}, hit=False, expect_no_reasoning=True)
        self.assertEqual(counts["llm_unexpected_reasoning_calls"], 1)
        self.assertEqual(counts["llm_cache_hits"], 1)

    def test_fatal_llm_errors_fail_fast_with_step_error(self) -> None:
        """HTTP 402 and 401 raise StepError immediately instead of being swallowed or retried."""

        from trend_processor.processing.llm_common import fatal_llm_error
        from trend_processor.steps.base import StepError

        class _StatusError(RuntimeError):
            def __init__(self, code: int) -> None:
                super().__init__(f"HTTP {code}")
                self.status_code = code

        self.assertEqual(fatal_llm_error(_StatusError(402))[0], "LLM_CREDIT_EXHAUSTED")
        self.assertEqual(fatal_llm_error(_StatusError(401))[0], "LLM_AUTH_FAILED")
        self.assertIsNone(fatal_llm_error(_StatusError(429)))
        self.assertIsNone(fatal_llm_error(RuntimeError("boom")))

        # Even after a first OK writing, a rewrite hitting HTTP 402 must abort with StepError.
        model = ScriptedModel((0.8, 5, 1), _StatusError(402))
        with self.assertRaises(StepError) as ctx:
            self.draft(model)
        self.assertEqual(ctx.exception.code, "LLM_CREDIT_EXHAUSTED")

        # FacetUpdater._call must also raise StepError instead of returning None on 402.
        from types import SimpleNamespace

        from trend_processor.processing.llm_cache import AnalysisCache
        from trend_processor.steps.facets import FacetUpdater

        updater = FacetUpdater.__new__(FacetUpdater)
        updater._cache = AnalysisCache(None, enabled=False)
        updater._context = SimpleNamespace(run_id="r1")
        with self.assertRaises(StepError) as fctx:
            updater._call("facet_plan", "k", "ev", lambda: (_ for _ in ()).throw(_StatusError(402)), lambda x: x, lambda x: x, "t1")
        self.assertEqual(fctx.exception.code, "LLM_CREDIT_EXHAUSTED")

    def test_job_result_accepts_peak_rss_mb(self) -> None:
        """JobResult keeps peak_rss_mb optional and preserves integer readings."""

        from trend_processor.worker.schemas import JobResult

        self.assertIsNone(JobResult(counts={}, output={}, preprocessing_version="v1").peak_rss_mb)
        self.assertEqual(JobResult(counts={}, output={}, preprocessing_version="v1", peak_rss_mb=2594).peak_rss_mb, 2594)

    def test_every_attempt_is_paid_for_and_replayed_for_free(self) -> None:
        """Dropped attempts count as usage; running the same evidence again answers from the cache with the same result."""

        store = MemoryStore()
        model = ScriptedModel((0.9, 5, 1), (0.0, 5, 1))
        first = self.draft(model, AnalysisCache(store, enabled=True))
        self.assertEqual([hit for _usage, hit in first.calls], [False] * 4)
        again = self.draft(model, AnalysisCache(store, enabled=True))
        self.assertEqual((again.result.content, again.rewrites, model.calls["write"], model.calls["check"]), (first.result.content, 1, 2, 2))
        self.assertEqual([hit for _usage, hit in again.calls], [True] * 4)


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
