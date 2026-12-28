"""Verify bounded page recycling and allowlisted navigation without network access."""

import logging
import unittest
from dataclasses import replace
from unittest.mock import MagicMock, patch

from tiktok_scraper.browsing import (
    BrowsingController,
    browse_between_targets,
    sample_integer,
)
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import ChallengeRequiredError, CrawlTimeoutError
from tiktok_scraper.timeouts import Deadline


class BrowsingTests(unittest.TestCase):
    """Keep pacing deterministic and all browser activity within explicit limits."""

    def setUp(self) -> None:
        """Create detached page/runtime fixtures and a recording sleeper."""

        self.page, self.runtime = MagicMock(), MagicMock()
        self.runtime.replace_page.return_value = MagicMock()
        self.logger = logging.getLogger("test.browsing")
        self.settings = ScraperSettings(pacing_enabled=True, browsing_enabled=False, batch_target_count=2,
            pause_min_seconds=2, pause_max_seconds=2,
            target_delay_min_seconds=0, target_delay_max_seconds=0,
            batch_pause_min_seconds=3, batch_pause_max_seconds=3)
        self.waits = []

    def controller(self, **overrides) -> BrowsingController:
        """Build a controller with reproducible randomness and pauses."""

        return BrowsingController(self.page, self.runtime, replace(self.settings, **overrides),
            Deadline.after(100), self.logger, lambda minimum, maximum: minimum, self.waits.append)

    @patch("tiktok_scraper.browsing.check_page_access")
    def test_target_count_boundary_recycles_only_after_rest(self, access: MagicMock) -> None:
        """Use a replacement page after two targets and preserve command delay floors."""

        controller = self.controller()
        controller.before_target()
        self.assertEqual(self.waits, [])
        controller.before_target()
        self.assertEqual(sum(self.waits), 2)
        controller.before_target()
        self.assertEqual(sum(self.waits), 5)
        self.runtime.replace_page.assert_called_once_with(self.page, controller.budget, discard_challenge=False)
        self.assertIs(controller.page, self.runtime.replace_page.return_value)
        self.page.context.close.assert_not_called()

    def test_command_cannot_shorten_policy_pause(self) -> None:
        """Apply the larger of command and policy pauses while allowing a larger command."""

        controller = self.controller(target_delay_min_seconds=4, target_delay_max_seconds=4)
        controller.before_target()
        controller.before_target()
        self.assertEqual(sum(self.waits), 4)

    @patch("tiktok_scraper.browsing.check_page_access")
    def test_time_boundary_recycles_before_count_threshold(self, access: MagicMock) -> None:
        """Honor elapsed batch time at a target boundary without interrupting a target."""

        controller = self.controller(batch_target_count=100, batch_active_seconds=1)
        controller.before_target()
        controller.batch_started -= 2
        controller.before_target()
        self.runtime.replace_page.assert_called_once()

    @patch("tiktok_scraper.browsing.check_page_access", side_effect=ChallengeRequiredError("Verify"))
    def test_active_challenge_prevents_page_replacement(self, access: MagicMock) -> None:
        """Leave a page needing manual verification open rather than discarding it."""

        with self.assertRaises(ChallengeRequiredError):
            self.controller().fresh_page()
        self.runtime.replace_page.assert_not_called()

    def test_pause_cannot_fit_is_not_shortened_to_retry_early(self) -> None:
        """Reject a wait that would exhaust the poll rather than proceeding immediately."""

        controller = self.controller()
        with self.assertRaises(CrawlTimeoutError):
            controller.pause(200, "FIXTURE")
        self.assertEqual(self.waits, [])

    @patch("tiktok_scraper.browsing.browse_between_targets")
    @patch("tiktok_scraper.browsing.check_page_access")
    def test_recovery_avoids_extra_feed_requests(self, access: MagicMock, browse: MagicMock) -> None:
        """Probe the failed target directly after a recovery rest and page replacement."""

        self.controller().fresh_page(recovery=True)
        browse.assert_not_called()

    @patch("tiktok_scraper.browsing.check_page_access", side_effect=ChallengeRequiredError("Verify"))
    def test_recovery_drops_a_page_whose_challenge_expired(self, access: MagicMock) -> None:
        """Replace the page after a rest without checking it: its challenge ran out in the meantime."""

        controller = self.controller()
        controller.fresh_page(recovery=True)
        access.assert_not_called()
        self.runtime.replace_page.assert_called_once_with(self.page, controller.budget, discard_challenge=True)
        self.assertIs(controller.page, self.runtime.replace_page.return_value)

    @patch("tiktok_scraper.browsing.check_page_access")
    @patch("tiktok_scraper.browsing.navigate")
    def test_random_navigation_clicks_only_allowed_links(self, navigate: MagicMock, access: MagicMock) -> None:
        """Limit navigation to Home/Explore and bounded scrolls without installing collectors."""

        self.page.url = "https://www.tiktok.com/"
        self.page.locator.return_value.first.count.return_value = 1
        settings = replace(self.settings, browsing_enabled=True, browsing_action_min=2, browsing_action_max=2,
                           browsing_scroll_min=3, browsing_scroll_max=3)
        browse_between_targets(self.page, settings, Deadline.after(100), self.logger,
                               lambda minimum, maximum: minimum)
        self.assertEqual(self.page.locator.return_value.first.click.call_count, 2)
        self.assertEqual(self.page.mouse.wheel.call_count, 6)
        self.page.on.assert_not_called()
        self.assertTrue(all('a[href="/"]' in call.args[0] for call in self.page.locator.call_args_list))

    @patch("tiktok_scraper.browsing.check_page_access")
    @patch("tiktok_scraper.browsing.navigate")
    def test_missing_navigation_is_skipped_without_random_clicks(self, navigate: MagicMock, access: MagicMock) -> None:
        """Skip unavailable navigation instead of selecting an arbitrary control."""

        self.page.locator.return_value.first.count.return_value = 0
        browse_between_targets(self.page, replace(self.settings, browsing_enabled=True),
                               Deadline.after(100), self.logger, lambda minimum, maximum: minimum)
        self.page.locator.return_value.first.click.assert_not_called()
        self.page.mouse.wheel.assert_not_called()

    def test_disabled_browsing_has_no_browser_side_effects(self) -> None:
        """Support a clean pacing-only experiment without feed navigation."""

        browse_between_targets(self.page, self.settings, Deadline.after(10), self.logger)
        self.assertEqual(self.page.mock_calls, [])

    def test_integer_sampling_is_inclusive_and_bounded(self) -> None:
        """Keep counts inside bounds even at the sampler's inclusive upper edge."""

        self.assertEqual(sample_integer(1, 3, lambda minimum, maximum: minimum), 1)
        self.assertEqual(sample_integer(1, 3, lambda minimum, maximum: maximum), 3)
