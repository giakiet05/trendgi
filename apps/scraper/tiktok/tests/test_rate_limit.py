"""Verify that a 429 on a list request keeps the items before it and slows the poll in proportion."""

import logging
import time
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from test_parser_config import sample_item
from test_recovery import ReplacingRuntime
from test_responses import FakeResponse
from test_service import FakePublisher
from tiktok_scraper.collector import collect_keyword, collect_profile
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import AccessDeniedError, RateLimitedError
from tiktok_scraper.parser import utc_now, video_event
from tiktok_scraper.responses import GENERAL_SEARCH_ITEMS_PATH, PROFILE_ITEMS_PATH
from tiktok_scraper.service import TikTokScraperService

USERNAME = "vtv24news"


def videos(first_id: int, recent: int, old: int) -> list[dict]:
    """Build one list page, newest first: videos from an hour ago, then videos far past any cutoff."""

    now = str(int(time.time()) - 3600)
    page = [{**sample_item(str(first_id + index), USERNAME), "createTime": now} for index in range(recent)]
    return page + [sample_item(str(first_id + recent + index), USERNAME) for index in range(old)]


class CollectionTests(unittest.TestCase):
    """Run the real discovery and capture code against scripted list responses."""

    def setUp(self) -> None:
        """Bind a fake page whose waits take no time and a one-day window."""

        self.settings = ScraperSettings(initial_wait_min_seconds=0, initial_wait_max_seconds=0,
                                        scroll_wait_min_seconds=0.01, scroll_wait_max_seconds=0.01, max_age_hours=24)
        self.page = MagicMock()
        self.limits: list[RateLimitedError] = []

    def collect(self, first: list[object], after_scroll: list[object] = (), *, links: bool = True,
                query: str | None = None, **settings) -> list[dict]:
        """Collect one target whose page receives `first` on load and `after_scroll` after the first scroll.

        Args:
            first: List pages in arrival order; an int is a failed response with that status.
            after_scroll: The same, delivered by the first scroll.
            links: False when the page shows no video links although items arrived.
            query: Search this keyword instead of reading the profile.
        """

        path = GENERAL_SEARCH_ITEMS_PATH if query else PROFILE_ITEMS_PATH
        shown: list[tuple[str, str]] = []
        self.page.reset_mock()

        def deliver(responses: list[object]) -> None:
            """Pass each response to the collector's listener and show its videos as links."""

            observe = next(call.args[1] for call in self.page.on.call_args_list if call.args[0] == "response")
            for response in responses:
                status = response if isinstance(response, int) else 200
                items = [] if isinstance(response, int) else response
                observe(FakeResponse("https://www.tiktok.com" + path, status, {"itemList": items}))
                shown.extend((USERNAME, item["id"]) for item in items if links)

        pending = [after_scroll]
        self.page.mouse.wheel.side_effect = lambda *_: deliver(pending.pop() if pending else [])
        with (patch("tiktok_scraper.discovery.navigate", side_effect=lambda *_: deliver(first)),
              patch("tiktok_scraper.discovery.check_page_access"),
              patch("tiktok_scraper.discovery.page_has_empty_results", return_value=False),
              patch("tiktok_scraper.discovery.read_video_links", side_effect=lambda *_, **__: list(shown)),
              patch("tiktok_scraper.collector.log_browser_failure")):
            options = replace(self.settings, **settings)
            if query:
                return collect_keyword(self.page, query, options, on_rate_limit=self.limits.append)
            return collect_profile(self.page, USERNAME, options, on_rate_limit=self.limits.append)

    def test_limit_after_a_covering_first_page_completes(self) -> None:
        """Keep the recent videos, report the 429 and send no further request."""

        with self.assertLogs("scraper.tiktok", "WARNING") as logs:
            events = self.collect([videos(100, 3, 21), 429])
        self.assertEqual([event["external_id"] for event in events], ["100", "101", "102"])
        self.assertEqual(len(self.limits), 1)
        self.assertEqual([(log.getMessage(), log.error_code, log.item_count) for log in logs.records],
                         [("rate_limit_absorbed", "ENOUGH_ITEMS", 3)])
        self.page.mouse.wheel.assert_not_called()

    def test_first_page_that_covers_the_window_never_scrolls(self) -> None:
        """Stop before our own scroll, so a second list request can only come from the page."""

        self.assertEqual(len(self.collect([videos(100, 3, 21)])), 3)
        self.page.mouse.wheel.assert_not_called()
        self.assertEqual(self.limits, [])

    def test_limit_before_the_cutoff_keeps_posts_but_fails(self) -> None:
        """Hand over what arrived and stop scrolling; the target itself stays unfinished."""

        with self.assertRaises(RateLimitedError) as raised:
            self.collect([videos(100, 24, 0), 429])
        self.assertEqual(len(raised.exception.events), 24)
        self.assertEqual(self.limits, [])
        self.page.mouse.wheel.assert_not_called()

    def test_limit_after_a_scroll_keeps_posts(self) -> None:
        """Treat a 429 caused by our own scroll the same way, and do not scroll again."""

        with self.assertRaises(RateLimitedError) as raised:
            self.collect([videos(100, 24, 0)], [429])
        self.assertEqual(len(raised.exception.events), 24)
        self.page.mouse.wheel.assert_called_once()

    def test_later_success_recovers_the_target(self) -> None:
        """Complete from both pages when the page retried the limited request itself."""

        with self.assertLogs("scraper.tiktok", "WARNING") as logs:
            events = self.collect([videos(100, 24, 0), 429, videos(200, 2, 22)])
        self.assertEqual(len(events), 26)
        self.assertEqual([log.error_code for log in logs.records], ["LATER_RESPONSE_SUCCEEDED"])
        self.assertEqual(len(self.limits), 1)

    def test_empty_answer_after_a_limit_is_no_recovery(self) -> None:
        """Keep the 429 in force when the response after it brought no videos."""

        with self.assertRaises(RateLimitedError):
            self.collect([videos(100, 24, 0), 429, []])

    def test_limit_without_items_fails(self) -> None:
        """Report a rate limit, not an empty profile, when nothing arrived."""

        with self.assertRaises(RateLimitedError) as raised:
            self.collect([429])
        self.assertEqual(raised.exception.events, [])

    def test_items_are_kept_when_the_page_shows_no_links(self) -> None:
        """Use the captured items when the page replaced its video grid, complete or not."""

        self.assertEqual(len(self.collect([videos(100, 3, 21), 429], links=False)), 3)
        with self.assertRaises(RateLimitedError) as raised:
            self.collect([videos(300, 24, 0), 429], links=False)
        self.assertEqual(len(raised.exception.events), 24)

    def test_reached_item_limit_completes(self) -> None:
        """Need nothing more once the target has as many items as it may collect."""

        self.assertEqual(len(self.collect([videos(100, 24, 0), 429], seed_limit=24)), 24)

    def test_keyword_keeps_items_too(self) -> None:
        """A search has no age window, so it stays partial below its item limit."""

        with self.assertRaises(RateLimitedError) as raised:
            self.collect([videos(100, 3, 21), 429], query="topic")
        self.assertEqual(len(raised.exception.events), 24)

    def test_denial_still_stops_at_once(self) -> None:
        """Raise a 403 before reading any item, also when a 429 or a success follows it."""

        for responses in ([videos(100, 3, 21), 403], [videos(100, 3, 21), 403, 429], [403, videos(100, 3, 21)]):
            with self.subTest(statuses=len(responses)):
                with self.assertRaises(AccessDeniedError) as raised:
                    self.collect(responses)
                self.assertEqual(raised.exception.events, [])


class PollPaceTests(unittest.TestCase):
    """Check how long a poll waits after 429s, with recorded instead of real pauses."""

    def setUp(self) -> None:
        """Use a 100-second full rest, so a slowdown is 10 seconds."""

        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings = ScraperSettings(pacing_enabled=False, browsing_enabled=False, target_delay_min_seconds=0,
                                        target_delay_max_seconds=0, rate_limit_pause_seconds=100,
                                        report_root=Path(directory.name))
        patch("tiktok_scraper.browsing.check_page_access").start()
        self.addCleanup(patch.stopall)
        self.waits: list[float] = []

    def poll(self, outcomes: list[str], retry_after: float | None = None, **settings) -> object:
        """Run one poll of three profiles and return its result.

        Args:
            outcomes: One word per attempt: "ok", "absorbed" (complete despite a 429) or "limited".
            retry_after: Server wait carried by every 429.
        """

        script = iter(outcomes)
        self.attempts: list[str] = []

        def collect(page, username, options, *, on_rate_limit, **_) -> list[dict]:
            """Play the next outcome."""

            self.attempts.append(username)
            outcome = next(script)
            error = RateLimitedError("Limited", retry_after_seconds=retry_after)
            if outcome == "limited":
                raise error
            if outcome == "absorbed":
                on_rate_limit(error)
            return [video_event(sample_item(str(len(self.attempts)), username), username, 1, utc_now())]

        self.runtime = ReplacingRuntime()
        service = TikTokScraperService(replace(self.settings, **settings), {name: name for name in ("one", "two", "three")},
                                       FakePublisher(), logging.getLogger("test.rate_limit"), browser_runtime=self.runtime,
                                       sleep=self.waits.append, sampler=lambda minimum, maximum: (minimum + maximum) / 2)
        with patch("tiktok_scraper.service.collect_profile", side_effect=collect):
            return service.run_poll()

    def test_single_absorbed_limit_only_slows_down(self) -> None:
        """Wait a tenth of a rest, keep the page and the target, and tell the server about it."""

        result = self.poll(["absorbed", "ok", "ok"])
        self.assertAlmostEqual(sum(self.waits), 10)
        self.assertEqual((result.status, result.targets_failed, result.items_published), ("HEALTHY", 0, 3))
        self.assertEqual((result.rate_limit_pauses, self.runtime.replaced), (1, []))
        self.assertEqual(self.attempts, ["one", "two", "three"])

    def test_separated_limits_never_rest(self) -> None:
        """Reset the count when a target in between met no 429."""

        self.poll(["absorbed", "ok", "absorbed"])
        self.assertAlmostEqual(sum(self.waits), 20)

    def test_consecutive_absorbed_limits_rest(self) -> None:
        """Take the full rest on the second in a row, without collecting the completed target again."""

        result = self.poll(["absorbed", "absorbed", "ok"])
        self.assertAlmostEqual(sum(self.waits), 10 + 100)
        self.assertEqual((result.targets_failed, result.rate_limit_pauses, len(self.runtime.replaced)), (0, 2, 1))
        self.assertEqual(self.attempts, ["one", "two", "three"])

    def test_unfinished_target_rests_and_retries_as_before(self) -> None:
        """Rest fully at the first 429 that left a target unfinished, then collect it again."""

        self.poll(["limited", "ok", "ok", "ok"])
        self.assertAlmostEqual(sum(self.waits), 100)
        self.assertEqual(self.attempts, ["one", "one", "two", "three"])

    def test_exhausted_rests_still_stop_the_poll(self) -> None:
        """Stop once consecutive 429s have used up the rests, although their targets completed."""

        with self.assertRaises(RateLimitedError) as raised:
            self.poll(["absorbed", "absorbed", "absorbed"], rate_limit_max_pauses=1)
        self.assertAlmostEqual(sum(self.waits), 10 + 100)
        self.assertEqual((raised.exception.outcome.items_published, raised.exception.outcome.targets_failed), (3, 0))

    def test_server_wait_is_honored(self) -> None:
        """Wait as long as Retry-After asks when that is longer than the slowdown."""

        self.poll(["absorbed", "ok", "ok"], retry_after=45)
        self.assertAlmostEqual(sum(self.waits), 45)

    def test_pause_beyond_the_poll_deadline(self) -> None:
        """Skip our own slowdown when it no longer fits, but never ignore a wait the server asked for."""

        self.assertEqual(self.poll(["absorbed", "ok", "ok"], poll_timeout_seconds=5).items_published, 3)
        with self.assertRaises(RateLimitedError):
            self.poll(["absorbed"], retry_after=45, poll_timeout_seconds=30)
        self.assertEqual((self.waits, self.attempts), ([], ["one"]))


if __name__ == "__main__":
    unittest.main()
