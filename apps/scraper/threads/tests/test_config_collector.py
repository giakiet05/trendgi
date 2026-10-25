"""Validate environment budgets, per-target deduplication, and bounded collection."""

import json
import os
from dataclasses import replace
from itertools import chain, repeat
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from threads_scraper.collector import collect_keyword, collect_profile
from threads_scraper.config import ScraperSettings, keyword_target, load_keywords, load_seeds, load_settings
from threads_scraper.errors import CrawlTimeoutError, RateLimitedError, TargetUnavailableError
from threads_scraper.timeouts import Deadline
from test_parser import sample_card


class ConfigTests(unittest.TestCase):
    """Validate safe handles, bounded runtime values, and credential handling."""

    def test_loads_verified_seed_list(self) -> None:
        """Retain the original verified profiles when expanding the seed configuration."""

        seeds = load_seeds(Path("/app/config/seeds.json"))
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
            ("THREADS_SCROLL_WAIT_SECONDS", "0"),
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
        self.assertEqual((settings.seed_limit, settings.keyword_limit), (100, 1000))
        self.assertEqual((settings.seed_timeout_seconds, settings.keyword_timeout_seconds, settings.poll_timeout_seconds), (180, 300, 3600))

    def test_independent_limits_and_timeouts_are_environment_configurable(self) -> None:
        """Resolve every collection control from its own environment variable."""

        values = {
            "THREADS_SEED_LIMIT": "42", "THREADS_KEYWORD_LIMIT": "250",
            "THREADS_SEED_TIMEOUT_SECONDS": "12", "THREADS_KEYWORD_TIMEOUT_SECONDS": "45",
            "THREADS_POLL_TIMEOUT_SECONDS": "120", "THREADS_NO_PROGRESS_CHECKS": "3",
            "THREADS_SCROLL_WAIT_SECONDS": "0.25",
        }
        with patch.dict(os.environ, values, clear=True):
            settings = load_settings()
        self.assertEqual((settings.seed_limit, settings.keyword_limit), (42, 250))
        self.assertEqual((settings.seed_timeout_seconds, settings.keyword_timeout_seconds, settings.poll_timeout_seconds), (12, 45, 120))
        self.assertEqual((settings.no_progress_checks, settings.scroll_wait_seconds), (3, 0.25))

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


class CollectorTests(unittest.TestCase):
    """Check inactivity termination, ownership filtering, and continued scrolling."""

    def setUp(self) -> None:
        """Provide an offline page double without volume controls."""

        self.settings = ScraperSettings("account", "private", delay_seconds=0)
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
        self.links.evaluate_all.side_effect = chain([[first]] * self.settings.no_progress_checks, repeat([first, second]))
        events = collect_profile(self.page, "example", self.settings)
        self.assertEqual([event["external_id"] for event in events], ["abc", "def"])
        self.assertEqual(self.page.evaluate.call_count, self.settings.no_progress_checks * 2)

    def test_limits_can_be_raised_without_a_hardcoded_scroll_ceiling(self) -> None:
        """Honor explicitly raised limits beyond 1,000 posts and 200 scrolls."""

        batches = [[sample_card(f"post{index * 5 + offset}") for offset in range(5)] for index in range(205)]
        for collector in (collect_profile, collect_keyword):
            with self.subTest(collector=collector.__name__):
                self.page.evaluate.reset_mock()
                self.links.evaluate_all.side_effect = chain(batches, repeat(batches[-1]))
                events = collector(self.page, "example", replace(self.settings, seed_limit=1100, keyword_limit=1100))
                self.assertEqual(len(events), 1025)
                self.assertEqual(self.page.evaluate.call_count, 204 + self.settings.no_progress_checks)

    def test_seed_and_keyword_limits_are_independent(self) -> None:
        """Stop at the correct item ceiling even when a DOM batch contains more cards."""

        self.links.evaluate_all.return_value = [sample_card(f"post{index}") for index in range(4)]
        settings = replace(self.settings, seed_limit=1, keyword_limit=3)
        self.assertEqual(len(collect_profile(self.page, "example", settings)), 1)
        self.assertEqual(len(collect_keyword(self.page, "sample", settings)), 3)
        self.page.evaluate.assert_not_called()

    def test_stops_after_repeated_inactivity_and_logs_reason(self) -> None:
        """Terminate duplicate-only pages without claiming complete source coverage."""

        self.links.evaluate_all.return_value = [sample_card(), sample_card("def")]
        with self.assertLogs("scraper.threads", level="INFO") as logs:
            events = collect_profile(self.page, "example", self.settings)
        self.assertEqual(len(events), 2)
        self.assertEqual(self.page.evaluate.call_count, self.settings.no_progress_checks)
        self.assertEqual(logs.records[-1].error_code, "NO_NEW_POSTS_OBSERVED")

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
                self.assertEqual(self.page.wait_for_timeout.call_args.args[0], 500)

    def test_poll_deadline_takes_precedence_over_target_deadline(self) -> None:
        """Honor the remaining global budget instead of resetting it for a new target."""

        now = [0.0]

        def advance(milliseconds: float) -> None:
            """Advance only when the browser is asked to wait."""

            now[0] += milliseconds / 1000

        self.page.wait_for_timeout.side_effect = advance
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
