"""Verify deterministic bounded pacing without contacting TikTok."""

import unittest
from unittest.mock import MagicMock

from tiktok_scraper.pacing import sample_between, wait_with_jitter
from tiktok_scraper.timeouts import Deadline


class PacingTests(unittest.TestCase):
    """Keep injected random values inside configuration and deadline bounds."""

    def test_injected_sampler_drives_exact_wait(self) -> None:
        """Use the injected value so tests and live pacing share one code path."""

        page = MagicMock()
        wait_with_jitter(page, Deadline.after(10), 2, 6, lambda minimum, maximum: 4)
        page.wait_for_timeout.assert_called_once_with(4000)

    def test_invalid_sampler_output_is_rejected(self) -> None:
        """Reject a broken sampler rather than silently exceeding configured limits."""

        for value in (0.9, 2.1):
            with self.assertRaises(ValueError):
                sample_between(1, 2, lambda minimum, maximum, result=value: result)

    def test_zero_interval_does_not_wait(self) -> None:
        """Allow deterministic no-delay fixtures without consuming the deadline."""

        page = MagicMock()
        wait_with_jitter(page, Deadline.after(10), 0, 0)
        page.wait_for_timeout.assert_not_called()
