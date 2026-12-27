"""Verify that broken profiles are told apart from a blocked session, offline."""

import json
import logging
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from playwright.sync_api import Error, sync_playwright
from test_parser_config import sample_item
from test_recovery import ReplacingRuntime
from test_service import FakePublisher
from tiktok_scraper.collector import collect_profile
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import (
    ChallengeRequiredError,
    CrawlTimeoutError,
    RateLimitedError,
    TargetUnavailableError,
)
from tiktok_scraper.parser import utc_now, video_event
from tiktok_scraper.profiles import ProfileObservation, observe_profile
from tiktok_scraper.responses import TikTokItemCapture
from tiktok_scraper.service import TikTokScraperService


def profile_html(detail: dict) -> str:
    """Return a page carrying the account data TikTok embeds in its profile pages."""

    data = json.dumps({"__DEFAULT_SCOPE__": {"webapp.user-detail": detail}})
    return f'<html><body><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">{data}</script></body></html>'


class ProfileObservationTests(unittest.TestCase):
    """Read account states from controlled pages in a real browser."""

    @classmethod
    def setUpClass(cls) -> None:
        """Launch one isolated headless Chromium."""

        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls) -> None:
        """Close the fixture browser."""

        cls.browser.close()
        cls.playwright.stop()

    def setUp(self) -> None:
        """Open a blank page."""

        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)

    def test_account_states(self) -> None:
        """Only a missing or private account explains the missing videos; an empty one stays unproven."""

        user = {"user": {"uniqueId": "example", "privateAccount": False}, "stats": {"videoCount": 0}}
        private = {"user": {"uniqueId": "example", "privateAccount": True}, "stats": {"videoCount": 5}}
        for detail, unavailable in (({"statusCode": 10202}, True), ({"statusCode": 10221}, True), ({"statusCode": 10222}, True),
                                    ({"statusCode": 0, "userInfo": private}, True), ({"statusCode": 0, "userInfo": user}, False),
                                    ({"statusCode": 10101}, False), ({"statusCode": "10221"}, False), ({}, False)):
            with self.subTest(detail=detail):
                self.page.set_content(profile_html(detail))
                self.assertEqual(observe_profile(self.page, "example", []).unavailable, unavailable)
        self.page.set_content(profile_html({"statusCode": 0, "userInfo": user}))
        self.assertEqual(observe_profile(self.page, "example", []).diagnostic(),
                         {"status_code": 0, "private": False, "video_count": 0, "renamed": False})

    def test_unreadable_page_proves_nothing(self) -> None:
        """Keep a page without account data, or a closed one, as a possible block."""

        self.page.set_content("<html><body>Something went wrong</body></html>")
        self.assertEqual(observe_profile(self.page, "example", []), ProfileObservation())
        page = MagicMock()
        page.locator.return_value.evaluate.side_effect = Error("closed")
        self.assertEqual(observe_profile(page, "example", []), ProfileObservation())

    def test_renamed_only_when_every_video_has_another_handle(self) -> None:
        """Compare handles without case and require all of them to differ."""

        for handles, renamed in ((["new.name", "new.name"], True), (["new.name", "Example"], False), ([], False)):
            with self.subTest(handles=handles):
                items = [sample_item(str(index), handle) for index, handle in enumerate(handles, 1)]
                self.assertEqual(observe_profile(self.page, "example", items).renamed, renamed)


class ProfileCollectionTests(unittest.TestCase):
    """Check which failures the collector reclassifies."""

    def collect(self, code: str, items: list[dict]) -> TargetUnavailableError:
        """Fail discovery with one code while the given items were captured, and return the public error."""

        capture = TikTokItemCapture("/expected")
        capture.items = {item["id"]: item for item in items}
        with patch("tiktok_scraper.collector.TikTokItemCapture", return_value=capture), \
                patch("tiktok_scraper.collector.discover_links", side_effect=TargetUnavailableError("none", code=code)), \
                self.assertLogs("scraper.tiktok", "WARNING") as logs, self.assertRaises(TargetUnavailableError) as raised:
            collect_profile(MagicMock(), "example", ScraperSettings())
        self.diagnostic = logs.records[0].browser_diagnostic
        return raised.exception

    def test_renamed_profile_is_reported_as_unavailable_content(self) -> None:
        """Expose the cause in the code and keep the observation in the diagnostic."""

        self.assertEqual(self.collect("TARGET_UNAVAILABLE", [sample_item("1", "new.name")]).code, "CONTENT_UNAVAILABLE")
        self.assertTrue(self.diagnostic["profile"]["renamed"])

    def test_other_failures_keep_their_code(self) -> None:
        """Leave a profile without evidence, and every other failure, unchanged."""

        self.assertEqual(self.collect("TARGET_UNAVAILABLE", []).code, "TARGET_UNAVAILABLE")
        self.assertEqual(self.collect("RESULTS_LOADING_TIMEOUT", [sample_item("1", "new.name")]).code, "RESULTS_LOADING_TIMEOUT")
        self.assertNotIn("profile", self.diagnostic)


class BrokenProfileRecoveryTests(unittest.TestCase):
    """Check when failed profiles start the long recovery rest."""

    def setUp(self) -> None:
        """Script outcomes per profile and record every pause."""

        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = ScraperSettings(target_delay_min_seconds=0, target_delay_max_seconds=0, recovery_pause_min_seconds=0.5,
                                   recovery_pause_max_seconds=0.5, rate_limit_pause_seconds=0.25, report_root=Path(directory.name))
        patch("tiktok_scraper.browsing.check_page_access").start()
        self.addCleanup(patch.stopall)
        self.waits: list[float] = []
        self.outcomes: dict[str, object] = {}
        self.visits: list[str] = []
        patch("tiktok_scraper.service.collect_profile", side_effect=self.collect).start()
        self.service = TikTokScraperService(settings, {name: name for name in "abcdefgh"}, FakePublisher(), logging.getLogger("test.profiles"),
                                            browser_runtime=ReplacingRuntime(), sleep=self.waits.append, sampler=lambda low, high: low)

    def collect(self, _page, name, *_args, **_options):
        """Return one video, or raise the error scripted for this profile."""

        self.visits.append(name)
        outcome = self.outcomes.get(name)
        if isinstance(outcome, list):
            outcome = outcome.pop(0) if outcome else None
        if outcome is not None:
            raise outcome() if callable(outcome) else TargetUnavailableError("scripted", code=outcome)
        return [video_event(sample_item(str(ord(name)), name), name, 1, utc_now())]

    def rests(self, names: str) -> int:
        """Run one poll and return how many recovery rests it took."""

        self.waits.clear()
        self.visits.clear()
        self.service.run_poll(list(names))
        return self.waits.count(0.5)

    def test_gone_or_private_profiles_never_rest(self) -> None:
        """Continue past any number of profiles whose page says why there are no videos."""

        self.outcomes = dict.fromkeys("abcd", "CONTENT_UNAVAILABLE")
        self.assertEqual(self.rests("abcde"), 0)
        self.assertEqual(self.visits, list("abcde"))

    def test_unexplained_failures_still_rest(self) -> None:
        """Keep the rest for a first chain of unexplained failures, also around a gone profile."""

        self.outcomes = {**dict.fromkeys("acd", "TARGET_UNAVAILABLE"), "b": "CONTENT_UNAVAILABLE"}
        self.assertEqual(self.rests("abcde"), 1)

    def test_profiles_failing_while_others_work_rest_only_once(self) -> None:
        """Learn broken profiles from a working session, and forget one that works again."""

        self.outcomes = dict.fromkeys("abc", "TARGET_UNAVAILABLE")
        self.assertEqual(self.rests("abcd"), 1)
        self.assertEqual(self.rests("abcd"), 0)
        self.outcomes = {}
        self.assertEqual(self.rests("abc"), 0)
        self.outcomes = dict.fromkeys("abc", "TARGET_UNAVAILABLE")
        self.assertEqual(self.rests("abcd"), 1)

    def test_a_blocked_session_teaches_nothing(self) -> None:
        """Rest again when no profile worked after the failures, even if one worked before them."""

        self.outcomes = dict.fromkeys("bcde", "TARGET_UNAVAILABLE")
        self.assertEqual(self.rests("abcde"), 1)
        self.assertEqual(self.rests("abcde"), 1)

    def test_known_broken_profiles_do_not_hide_a_block(self) -> None:
        """Count the healthy profiles that fail between broken ones."""

        self.outcomes = {"a": "TARGET_UNAVAILABLE"}
        self.rests("ab")
        self.outcomes = dict.fromkeys("abcd", "TARGET_UNAVAILABLE")
        self.assertEqual(self.rests("bacde"), 1)

    def test_other_failures_of_a_broken_profile_still_count(self) -> None:
        """Treat a timeout as suspicious, a 429 as a rate limit and a challenge as the end of the poll."""

        self.outcomes = dict.fromkeys("abc", "TARGET_UNAVAILABLE")
        self.rests("abcd")
        self.outcomes = dict.fromkeys("abc", lambda: CrawlTimeoutError("TARGET_TIMEOUT"))
        self.assertEqual(self.rests("abcd"), 1)
        self.outcomes = {"a": [lambda: RateLimitedError("scripted")]}
        self.assertEqual(self.rests("abcd"), 0)
        self.assertIn(0.225, self.waits)  # 0.9 of the configured pause
        self.outcomes = {"a": lambda: ChallengeRequiredError("scripted")}
        with self.assertRaises(ChallengeRequiredError):
            self.service.run_poll(list("abcd"))


if __name__ == "__main__":
    unittest.main()
