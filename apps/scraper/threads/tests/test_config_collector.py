"""Validate environment budgets, per-target deduplication, and bounded collection."""

import json
import math
import os
import unicodedata
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from itertools import chain, repeat
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from test_parser import sample_card
from threads_scraper.collector import (
    CARD_POLL_SECONDS,
    CARD_SETTLE_SECONDS,
    CARD_STATE_JS,
    OLD_CARD_STREAK,
    _is_vietnamese_text,
    _wait_for_cards,
    collect_feed,
    collect_keyword,
    collect_profile,
)
from threads_scraper.config import (
    ScraperSettings,
    keyword_target,
    load_keywords,
    load_seeds,
    load_settings,
)
from threads_scraper.errors import (
    BrowserOperationTimeoutError,
    CrawlTimeoutError,
    RateLimitedError,
    TargetUnavailableError,
)
from threads_scraper.timeouts import Deadline


def committed_config(name: str) -> Path:
    """Return a committed target file: next to the package in a checkout, under /app/config in the image."""

    local = Path(__file__).resolve().parents[1] / name
    return local if local.exists() else Path("/app/config") / name


class ConfigTests(unittest.TestCase):
    """Validate safe handles, bounded runtime values, and credential handling."""

    def test_loads_verified_seed_list(self) -> None:
        """Retain the original verified profiles when expanding the seed configuration."""

        seeds = load_seeds(committed_config("seeds.json"))
        self.assertGreaterEqual(len(seeds), 12)
        self.assertIn("theanh28entertainment", seeds)

    def test_normalizes_seeds_and_rejects_unsafe_handles(self) -> None:
        """Deduplicate exact handles and reject URLs or path traversal."""

        with TemporaryDirectory() as directory:
            path = Path(directory) / "seeds.json"
            path.write_text(json.dumps(["@Example", "example"]), encoding="utf-8")
            self.assertEqual(load_seeds(path), {"example": "example"})
            path.write_text(json.dumps(["../escape"]), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_seeds(path)

    def test_settings_keep_password_literal_and_hide_credentials(self) -> None:
        """Read process credentials without stripping password whitespace or exposing repr."""

        with patch.dict(os.environ, {"THREADS_USERNAME": "@Example", "THREADS_PASSWORD": " private password "}, clear=True):
            settings = load_settings()
        self.assertEqual(settings.username, "example")
        self.assertEqual(settings.password, " private password ")
        self.assertNotIn("private password", repr(settings))
        self.assertNotIn("username=", repr(settings))

    def test_rejects_invalid_bounds_and_boolean(self) -> None:
        """Reject invalid controls before opening a browser."""

        for name, value in [
            ("THREADS_DELAY_SECONDS", "nan"), ("THREADS_HEADLESS", "maybe"),
            ("THREADS_SEARCH_SORT", "invalid"),
            ("THREADS_SEED_LIMIT", "0"), ("THREADS_KEYWORD_LIMIT", "1.5"),
            ("THREADS_SEED_TIMEOUT_SECONDS", "0"), ("THREADS_KEYWORD_TIMEOUT_SECONDS", "inf"),
            ("THREADS_POLL_TIMEOUT_SECONDS", "nan"), ("THREADS_NO_PROGRESS_CHECKS", "0"),
            ("THREADS_SCROLL_WAIT_SECONDS", "0"), ("THREADS_TARGET_IDLE_SECONDS", "0"),
            ("THREADS_FEED_INTERVAL_MINUTES", "-1"),
        ]:
            with self.subTest(name=name), patch.dict(os.environ, {name: value}, clear=True):
                with self.assertRaises(ValueError):
                    load_settings()

    def test_legacy_volume_limits_are_not_loaded(self) -> None:
        """Do not let stale dotenv volume settings restore old crawl ceilings."""

        with patch.dict(os.environ, {"THREADS_MAX_SCROLLS": "50", "THREADS_LIMIT_PER_TARGET": "100"}, clear=True):
            settings = load_settings()
        self.assertFalse(hasattr(settings, "max_scrolls"))
        self.assertFalse(hasattr(settings, "limit_per_target"))
        self.assertEqual((settings.seed_limit, settings.keyword_limit), (100, 100))
        self.assertEqual((settings.max_age_hours, settings.relevance_window), (168, 30))
        self.assertEqual((settings.seed_timeout_seconds, settings.keyword_timeout_seconds, settings.poll_timeout_seconds), (180, 300, 3600))

    def test_independent_limits_and_timeouts_are_environment_configurable(self) -> None:
        """Resolve every collection control from its own environment variable."""

        values = {
            "THREADS_SEED_LIMIT": "42", "THREADS_KEYWORD_LIMIT": "250",
            "THREADS_SEED_TIMEOUT_SECONDS": "12", "THREADS_KEYWORD_TIMEOUT_SECONDS": "45",
            "THREADS_POLL_TIMEOUT_SECONDS": "120", "THREADS_NO_PROGRESS_CHECKS": "3",
            "THREADS_SCROLL_WAIT_SECONDS": "0.25", "THREADS_MAX_AGE_HOURS": "0", "THREADS_RELEVANCE_WINDOW": "12",
            "THREADS_TARGET_IDLE_SECONDS": "7.5", "THREADS_FEED_INTERVAL_MINUTES": "30",
        }
        with patch.dict(os.environ, values, clear=True):
            settings = load_settings()
        self.assertEqual((settings.seed_limit, settings.keyword_limit), (42, 250))
        self.assertEqual((settings.seed_timeout_seconds, settings.keyword_timeout_seconds, settings.poll_timeout_seconds), (12, 45, 120))
        self.assertEqual((settings.no_progress_checks, settings.scroll_wait_seconds), (3, 0.25))
        self.assertEqual((settings.target_idle_seconds, settings.feed_interval_minutes), (7.5, 30))
        self.assertEqual((settings.max_age_hours, settings.relevance_window), (0, 12))

    def test_keyword_configuration_normalizes_and_validates_queries(self) -> None:
        """Allow empty configuration, normalize whitespace, and reject invalid queries."""

        with TemporaryDirectory() as directory:
            path = Path(directory) / "keywords.json"
            path.write_text(json.dumps(["  sample   topic ", "sample topic"]), encoding="utf-8")
            self.assertEqual(load_keywords(path), {"keyword:sample topic": "sample topic"})
            path.write_text("[]", encoding="utf-8")
            self.assertEqual(load_keywords(path), {})
            for raw in ['[""]', '[42]', '{}']:
                path.write_text(raw, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_keywords(path)
        with self.assertRaises(ValueError):
            keyword_target("x" * 201)


def scroll_count(page: MagicMock) -> int:
    """Count scrolls only; card-state looks also go through `page.evaluate`."""

    return sum("scrollTo" in call.args[0] for call in page.evaluate.call_args_list)


def idle_scrolls(settings: ScraperSettings) -> int:
    """Return how many full scroll waits a seed or keyword sits idle before it stops."""

    return math.ceil(settings.target_idle_seconds / settings.scroll_wait_seconds)


class CollectorTests(unittest.TestCase):
    """Check inactivity termination, ownership filtering, and continued scrolling."""

    def test_operation_timeout_is_local_to_profile_or_keyword(self) -> None:
        """A driver timeout must not terminate all remaining targets."""

        self.page.goto.side_effect = PlaywrightTimeoutError("Page.goto: Timeout 30000ms exceeded. private-sentinel")
        for collector in (collect_profile, collect_keyword):
            with self.subTest(collector=collector.__name__), self.assertRaises(BrowserOperationTimeoutError) as raised:
                collector(self.page, "example", self.settings)
            self.assertEqual(raised.exception.code, "BROWSER_OPERATION_TIMEOUT")
            self.assertEqual(raised.exception.events, [])
            self.assertTrue(raised.exception.__suppress_context__)

    def setUp(self) -> None:
        """Provide an offline page double; age and relevance stops are covered by their own tests."""

        self.settings = ScraperSettings("account", "private", delay_seconds=0, max_age_hours=0, relevance_window=0)
        self.page = MagicMock()
        self.page.url = "https://www.threads.com/@example"
        self.page.goto.return_value.status = 200
        self.page.title.return_value = "Example (@example) • Threads"
        self.body = MagicMock()
        self.body.inner_text.return_value = "42 followers"
        self.links = MagicMock()
        self.page.locator.side_effect = lambda selector: (
            self.body if selector == "body" else self.links if selector == 'a[href*="/post/"]' else MagicMock(count=lambda: 0)
        )

    def test_continues_through_unchanged_scrolls_and_deduplicates(self) -> None:
        """Keep scrolling through pauses observed during experiment collection."""

        first, second = sample_card(), sample_card("def")
        self.links.evaluate_all.side_effect = chain([[first]] * idle_scrolls(self.settings), repeat([first, second]))
        events = collect_profile(self.page, "example", self.settings)
        self.assertEqual([event["external_id"] for event in events], ["abc", "def"])
        self.assertEqual(scroll_count(self.page), idle_scrolls(self.settings) * 2)

    def test_limits_can_be_raised_without_a_hardcoded_scroll_ceiling(self) -> None:
        """Honor explicitly raised limits beyond 1,000 posts and 200 scrolls."""

        batches = [[sample_card(f"post{index * 5 + offset}") for offset in range(5)] for index in range(205)]
        for collector in (collect_profile, collect_keyword):
            with self.subTest(collector=collector.__name__):
                self.page.evaluate.reset_mock()
                self.links.evaluate_all.side_effect = chain(batches, repeat(batches[-1]))
                events = collector(self.page, "example", replace(self.settings, seed_limit=1100, keyword_limit=1100))
                self.assertEqual(len(events), 1025)
                self.assertEqual(scroll_count(self.page), 204 + idle_scrolls(self.settings))

    def test_seed_and_keyword_limits_are_independent(self) -> None:
        """Stop at the correct item ceiling even when a DOM batch contains more cards."""

        self.links.evaluate_all.return_value = [sample_card(f"post{index}") for index in range(4)]
        settings = replace(self.settings, seed_limit=1, keyword_limit=3)
        self.assertEqual(len(collect_profile(self.page, "example", settings)), 1)
        self.assertEqual(len(collect_keyword(self.page, "sample", settings)), 3)
        self.assertEqual(scroll_count(self.page), 0)

    def test_stops_after_repeated_inactivity_and_logs_reason(self) -> None:
        """Terminate duplicate-only pages without claiming complete source coverage."""

        self.links.evaluate_all.return_value = [sample_card(), sample_card("def")]
        with self.assertLogs("scraper.threads", level="INFO") as logs:
            events = collect_profile(self.page, "example", self.settings)
        self.assertEqual(len(events), 2)
        self.assertEqual(scroll_count(self.page), idle_scrolls(self.settings))
        self.assertEqual(logs.records[-1].error_code, "NO_NEW_POSTS_OBSERVED")

    def test_stop_reason_log_carries_poll_id_for_both_collectors(self) -> None:
        """Tag collection_stopped with the poll ID so per-poll log filters include the stop reason."""

        self.links.evaluate_all.return_value = [sample_card()]
        for collector in (collect_profile, collect_keyword):
            with self.subTest(collector=collector.__name__):
                with self.assertLogs("scraper.threads", level="INFO") as logs:
                    collector(self.page, "example", self.settings, poll_id="poll-123")
                stopped = [record for record in logs.records if record.getMessage() == "collection_stopped"]
                self.assertEqual(len(stopped), 1)
                self.assertEqual(stopped[0].poll_id, "poll-123")
                self.assertEqual(stopped[0].target_id, "example" if collector is collect_profile else "keyword:example")
                self.assertEqual(stopped[0].error_code, "NO_NEW_POSTS_OBSERVED")

    def test_dom_timeout_preserves_partial_cards_and_original_diagnostic(self) -> None:
        """Retain streamed cards and the driver cause before continuing another target."""

        self.links.evaluate_all.side_effect = [[sample_card()], PlaywrightTimeoutError("Locator.evaluate_all: Timeout 30000ms exceeded. private-sentinel")]
        observed = MagicMock()
        with self.assertLogs("scraper.threads", "WARNING") as logs, self.assertRaises(BrowserOperationTimeoutError) as raised:
            collect_profile(self.page, "example", self.settings, on_event=observed, poll_id="poll-timeout")
        self.assertEqual([event["external_id"] for event in raised.exception.events], ["abc"])
        observed.assert_called_once()
        diagnostics = [record.failure_diagnostic for record in logs.records]
        self.assertTrue(any(value["driver_operation"] == "Locator.evaluate_all" for value in diagnostics))
        self.assertNotIn("private-sentinel", str(diagnostics))

    def test_target_timeout_preserves_partial_cards_and_clips_wait(self) -> None:
        """Stop in the active call, retaining observations collected before expiration."""

        for collector in (collect_profile, collect_keyword):
            with self.subTest(collector=collector.__name__):
                now = [0.0]

                def advance(milliseconds: float) -> None:
                    """Advance the fake monotonic clock by the requested browser wait."""

                    now[0] += milliseconds / 1000

                self.page.wait_for_timeout.side_effect = advance
                self.links.evaluate_all.return_value = [sample_card()]
                settings = replace(self.settings, seed_timeout_seconds=3, keyword_timeout_seconds=3)
                with patch("threads_scraper.timeouts.time.monotonic", side_effect=lambda: now[0]):
                    with self.assertRaises(CrawlTimeoutError) as caught:
                        collector(self.page, "example", settings)
                self.assertEqual(caught.exception.code, "TARGET_TIMEOUT")
                self.assertEqual([event["external_id"] for event in caught.exception.events], ["abc"])
                self.assertEqual(sum(call.args[0] for call in self.page.wait_for_timeout.call_args_list), 3000)
                self.page.wait_for_timeout.reset_mock()

    def test_poll_deadline_takes_precedence_over_target_deadline(self) -> None:
        """Honor the remaining global budget instead of resetting it for a new target."""

        now = [0.0]

        def advance(milliseconds: float) -> None:
            """Advance only when the browser is asked to wait."""

            now[0] += milliseconds / 1000

        self.page.wait_for_timeout.side_effect = advance
        self.page.evaluate.return_value = ["", 0]
        with patch("threads_scraper.timeouts.time.monotonic", side_effect=lambda: now[0]):
            with self.assertRaises(CrawlTimeoutError) as caught:
                collect_keyword(self.page, "sample", self.settings, poll_deadline=Deadline.after(1))
        self.assertEqual(caught.exception.code, "POLL_TIMEOUT")
        self.links.evaluate_all.assert_not_called()

    def test_rate_limit_stops_before_dom_collection(self) -> None:
        """Expose HTTP 429 explicitly rather than interpreting it as empty data."""

        self.page.goto.return_value.status = 429
        with self.assertRaises(RateLimitedError):
            collect_profile(self.page, "example", self.settings)
        self.links.evaluate_all.assert_not_called()

    def test_no_visible_cards_is_explicit_failure(self) -> None:
        """Distinguish unavailable profile data from observed zero metrics."""

        self.links.evaluate_all.return_value = []
        with self.assertRaises(TargetUnavailableError):
            collect_profile(self.page, "example", self.settings)

    def test_search_uses_recent_and_accepts_multiple_authors(self) -> None:
        """URL-encode Vietnamese queries and collect beyond the configured seeds."""

        self.page.url = "https://www.threads.com/search"
        self.links.evaluate_all.return_value = [sample_card(username="first"), sample_card("def", "other")]
        events = collect_keyword(self.page, "bão & mưa", self.settings)
        self.assertEqual({event["author"]["username"] for event in events}, {"first", "other"})
        self.assertIn("filter=recent", self.page.goto.call_args.args[0])
        self.assertIn("q=b%C3%A3o+%26+m%C6%B0a", self.page.goto.call_args.args[0])
        self.assertEqual(self.links.evaluate_all.call_args.args[1], {"expectedUsername": None})
        self.assertTrue(all(event["discovery"]["scope"] == "expanded" for event in events))
        self.page.title.assert_not_called()

    def test_top_search_does_not_request_recent_filter(self) -> None:
        """Keep the alternative experiment search tab selectable by configuration."""

        self.links.evaluate_all.return_value = [sample_card()]
        collect_keyword(self.page, "sample", replace(self.settings, search_sort="top"))
        self.assertNotIn("filter=recent", self.page.goto.call_args.args[0])


def dated_card(shortcode: str, age_hours: float, text: str = "A visible post", username: str = "example") -> dict:
    """Return a sample card published `age_hours` before now."""

    published = datetime.now(timezone.utc) - timedelta(hours=age_hours)
    return {**sample_card(shortcode, username), "timestamp": published.isoformat().replace("+00:00", "Z"), "text": text}


class StopRuleTests(unittest.TestCase):
    """Check the seed age cutoff and the keyword relevance stop."""

    def setUp(self) -> None:
        """Reuse the collector page double with a 7-day cutoff and a 3-card relevance window."""

        CollectorTests.setUp(self)
        self.settings = replace(self.settings, max_age_hours=168, relevance_window=3)

    def test_seed_skips_old_cards_and_stops_after_an_old_streak(self) -> None:
        """Keep a recent card below old pinned posts, then stop at five consecutive old cards."""

        cards = [dated_card("pinned", 400), dated_card("new", 2)] + [dated_card(f"old{index}", 200) for index in range(OLD_CARD_STREAK)]
        self.links.evaluate_all.return_value = cards
        with self.assertLogs("scraper.threads", level="INFO") as logs:
            events = collect_profile(self.page, "example", self.settings)
        self.assertEqual([event["external_id"] for event in events], ["new"])
        self.assertEqual(logs.records[-1].error_code, "OLDER_THAN_SINCE")
        self.assertEqual(scroll_count(self.page), 0)

    def test_seed_with_only_old_cards_is_not_a_failure(self) -> None:
        """Return no events instead of TARGET_UNAVAILABLE when every visible post is too old."""

        self.links.evaluate_all.return_value = [dated_card(f"old{index}", 300) for index in range(OLD_CARD_STREAK)]
        self.assertEqual(collect_profile(self.page, "example", self.settings), [])

    def test_keyword_ignores_age_but_stops_when_results_stop_matching(self) -> None:
        """Keep old search results and stop after three cards without the query's subject word."""

        self.links.evaluate_all.return_value = [
            dated_card("a", 300, "Đêm diễn BIGBANG tại Hà Nội"), dated_card("b", 1, "bigbang comeback"),
            dated_card("c", 1, "trời mưa"), dated_card("d", 1, "ăn gì tối nay"), dated_card("e", 1, "xem phim"),
            dated_card("f", 1, "bigbang lần nữa"),
        ]
        with self.assertLogs("scraper.threads", level="INFO") as logs:
            events = collect_keyword(self.page, "đêm diễn bigbang", self.settings)
        self.assertEqual([event["external_id"] for event in events], ["a", "b", "c", "d", "e"])
        self.assertEqual(logs.records[-1].error_code, "RELEVANCE_EXHAUSTED")

    def test_feed_skips_old_cards_without_stopping_on_old_streak(self) -> None:
        """Algorithmic Home Feed skips cards older than feed_max_age_hours and non-Vietnamese cards without stopping early."""

        settings = replace(self.settings, feed_enabled=True, feed_limit=10, feed_max_age_hours=48)
        cards = [
            *[dated_card(f"old{i}", 200, "bài viết cũ") for i in range(OLD_CARD_STREAK + 1)],
            dated_card("en1", 2, "English post without Vietnamese diacritics"),
            dated_card("fresh", 4, "Bài viết mới đang viral tại Việt Nam"),
        ]
        self.links.evaluate_all.return_value = cards
        events = collect_feed(self.page, settings, feed="for_you")
        self.assertEqual([event["external_id"] for event in events], ["fresh"])
        self.assertEqual(events[0]["discovery"]["scope"], "expanded")
        self.assertEqual(events[0]["discovery"]["target"], "feed:for_you")
        self.assertEqual(events[0]["source_specific"]["threads"]["collection_method"], "threads_authenticated_feed_web")


class CardWaitTests(unittest.TestCase):
    """Check that waits follow the page instead of a fixed clock, without cutting slow pages short."""

    def setUp(self) -> None:
        """Provide a page whose card state follows a scripted sequence."""

        self.page = MagicMock()
        self.budget = Deadline.after(60)

    def waited(self) -> float:
        """Return the total browser wait in seconds."""

        return sum(call.args[0] for call in self.page.wait_for_timeout.call_args_list) / 1000

    def test_returns_once_new_cards_are_stable(self) -> None:
        """Stop at the second equal look after the list changed."""

        self.page.evaluate.side_effect = [["", 0], ["3|c", 90], ["3|c", 90]]
        self.assertEqual(_wait_for_cards(self.page, self.budget, 2.5), CARD_POLL_SECONDS * 3)
        self.assertEqual(self.waited(), CARD_POLL_SECONDS * 3)

    def test_keeps_waiting_while_the_list_is_still_growing(self) -> None:
        """Do not read a list that changed between two looks."""

        self.page.evaluate.side_effect = [["3|c", 90], ["5|e", 150], ["8|h", 240], ["8|h", 240]]
        self.assertEqual(_wait_for_cards(self.page, self.budget, 2.5), CARD_POLL_SECONDS * 4)

    def test_waits_for_counters_that_render_after_their_card(self) -> None:
        """Do not read a card while its text is still changing, or a late reply counter becomes zero."""

        self.page.evaluate.side_effect = [["3|c", 90], ["3|c", 96], ["3|c", 96]]
        self.assertEqual(_wait_for_cards(self.page, self.budget, 2.5), CARD_POLL_SECONDS * 3)

    def test_unchanged_page_uses_the_whole_wait(self) -> None:
        """Give a slow page the same time as the former fixed wait."""

        self.page.evaluate.return_value = ["3|c", 90]
        self.assertEqual(_wait_for_cards(self.page, self.budget, 1.5, ["3|c", 90]), 1.5)
        self.assertEqual(self.waited(), 1.5)

    def test_cards_at_the_end_of_the_wait_get_time_to_settle(self) -> None:
        """Extend the wait briefly when cards turn up in the last look, but never without a bound."""

        self.page.evaluate.side_effect = [["", 0], ["3|c", 90], ["3|c", 96], ["3|c", 96]]
        self.assertEqual(_wait_for_cards(self.page, self.budget, CARD_POLL_SECONDS * 2), CARD_POLL_SECONDS * 4)
        self.page.evaluate.side_effect = ([f"{index}|x", index] for index in range(100))
        self.assertEqual(_wait_for_cards(self.page, self.budget, 1), 1 + CARD_SETTLE_SECONDS)

    def test_recycled_nodes_with_the_same_count_are_a_change(self) -> None:
        """Notice new posts when the feed replaces nodes and keeps the link count."""

        self.page.evaluate.side_effect = [["9|z", 300], ["9|z", 300]]
        self.assertEqual(_wait_for_cards(self.page, self.budget, 1.5, ["9|a", 300]), CARD_POLL_SECONDS * 2)

    def test_redirect_during_the_wait_is_not_a_failure(self) -> None:
        """Keep waiting when a client-side redirect destroys the script context."""

        self.page.evaluate.side_effect = [PlaywrightError("Execution context was destroyed"), ["3|c", 90], ["3|c", 90]]
        self.assertEqual(_wait_for_cards(self.page, self.budget, 2.5), CARD_POLL_SECONDS * 3)

    def test_feed_keeps_its_longer_idle_allowance(self) -> None:
        """Seeds and keywords stop after the short idle limit; the feed still waits its full allowance."""

        CollectorTests.setUp(self)
        self.links.evaluate_all.return_value = [dated_card("one", 1, "Bài viết đang viral")]
        collected = {}
        for name, run in {
            "seed": lambda: collect_profile(self.page, "example", self.settings),
            "keyword": lambda: collect_keyword(self.page, "sample", self.settings),
            "feed": lambda: collect_feed(self.page, self.settings),
        }.items():
            self.page.evaluate.reset_mock()
            self.assertEqual(len(run()), 1)
            collected[name] = scroll_count(self.page)
        self.assertEqual(collected, {"seed": 8, "keyword": 8, "feed": self.settings.no_progress_checks})

    def test_quick_scrolls_do_not_shorten_the_idle_time(self) -> None:
        """Count idle time in seconds waited, so a page that changes without new posts is not dropped early."""

        CollectorTests.setUp(self)
        self.links.evaluate_all.return_value = [sample_card()]
        looks = [0]

        def evaluate(script: str) -> list | None:
            """Return a list identity that changes every second look, so each wait ends early."""

            if script != CARD_STATE_JS:
                return None
            looks[0] += 1
            return [f"1|{looks[0] // 2}", 90]

        self.page.evaluate.side_effect = evaluate
        collect_profile(self.page, "example", self.settings)
        self.assertGreater(scroll_count(self.page), idle_scrolls(self.settings))
        self.assertGreaterEqual(self.waited(), self.settings.target_idle_seconds)


class VietnameseFilterTests(unittest.TestCase):
    """Check which feed posts count as Vietnamese and that the dropped ones are counted."""

    def test_short_vietnamese_posts_pass(self) -> None:
        """Accept posts whose only distinctive letter carries a grave or acute tone mark."""

        for text in ("Bài viết mới", "Cùng thắc mắc :v", "Còn thiếu gì không ta?", "Mình cần mua", "Chung kết", "Thế à",
                     "Cố lên", "Trời ơi", "SỨC KHỎE", "Từ từ", "ăn gì", "đi chơi", "NGỦ NGON"):
            with self.subTest(text=text):
                self.assertTrue(_is_vietnamese_text(text))

    def test_every_vietnamese_tone_letter_is_covered(self) -> None:
        """Accept each letter that only Vietnamese spelling produces, in both cases."""

        letters = "ấầẩẫậắằẳẵặếềểễệốồổỗộớờởỡợứừửữựảạẻẽẹỉịỏọủụỳỷỹỵăâđơư"
        for letter in letters + letters.upper():
            with self.subTest(letter=letter):
                self.assertTrue(_is_vietnamese_text(letter))

    def test_decomposed_vietnamese_passes(self) -> None:
        """Accept text whose marks arrive as separate code points."""

        self.assertTrue(_is_vietnamese_text(unicodedata.normalize("NFD", "Bài viết mới")))

    def test_french_spanish_and_plain_text_do_not_pass(self) -> None:
        """Reject accents that Vietnamese shares with French and Spanish, composed or not."""

        for text in ("Voilà, c'est très bien, ça a été une fête à l'hôtel où naît Noël",
                     "¡Feliz Navidad! El niño comió piñata, qué emoción, así está aquí tú", "Merry Christmas everyone",
                     "Chung ket", "", None):
            with self.subTest(text=text):
                self.assertFalse(_is_vietnamese_text(text))
                self.assertFalse(_is_vietnamese_text(unicodedata.normalize("NFD", text) if text else text))

    def test_feed_logs_how_many_posts_each_filter_dropped(self) -> None:
        """Report both filters on a normal stop and on a timeout, and stay silent for other targets."""

        CollectorTests.setUp(self)
        self.links.evaluate_all.return_value = [
            dated_card("en1", 1, "Merry Christmas"), dated_card("en2", 1, "Feliz Navidad"),
            dated_card("old", 200, "Bài viết mới"), dated_card("new", 1, "Bài viết mới"),
        ]
        now = [0.0]

        def advance(milliseconds: float) -> None:
            """Advance the fake monotonic clock by the requested browser wait."""

            now[0] += milliseconds / 1000

        def skipped(records: list) -> dict[str, int]:
            """Map each filter to the number of posts it reported."""

            return {record.error_code: record.item_count for record in records if record.getMessage() == "posts_skipped"}

        with self.assertLogs("scraper.threads", level="INFO") as logs:
            self.assertEqual([event["external_id"] for event in collect_feed(self.page, self.settings)], ["new"])
        self.assertEqual(skipped(logs.records), {"NOT_VIETNAMESE": 2, "OLDER_THAN_SINCE": 1})

        self.page.wait_for_timeout.side_effect = advance
        with patch("threads_scraper.timeouts.time.monotonic", side_effect=lambda: now[0]):
            with self.assertLogs("scraper.threads", level="INFO") as logs, self.assertRaises(CrawlTimeoutError):
                collect_feed(self.page, replace(self.settings, feed_timeout_seconds=5))
        self.assertEqual(skipped(logs.records), {"NOT_VIETNAMESE": 2, "OLDER_THAN_SINCE": 1})

        self.page.wait_for_timeout.side_effect = None
        with self.assertLogs("scraper.threads", level="INFO") as logs:
            collect_profile(self.page, "example", self.settings)
        self.assertEqual(skipped(logs.records), {})
