"""Check CLI composition and selection without contacting external systems."""

import unittest
from contextlib import ExitStack
from unittest.mock import patch

from test_config_parser import CHANNEL
from trend_contracts import HealthStatus
from youtube_scraper.config import ScraperSettings
from youtube_scraper.errors import YouTubeError
from youtube_scraper.main import main


class CliTests(unittest.TestCase):
    """Retain Threads-compatible explicit target and ad-hoc keyword semantics."""

    def test_selection_and_publisher_cleanup(self) -> None:
        """Only run explicit selections; otherwise use every configured target."""

        for args, selected in [
            ([], None), (["--target", CHANNEL], [CHANNEL]),
            (["--keyword", "test topic"], ["keyword:test topic"]),
            (["--target", CHANNEL, "--keyword", "test topic"], [CHANNEL, "keyword:test topic"]),
        ]:
            with self.subTest(args=args), ExitStack() as stack:
                stack.enter_context(patch("sys.argv", ["youtube-scraper", *args]))
                stack.enter_context(patch("youtube_scraper.main.load_settings", return_value=ScraperSettings(api_key="test")))
                stack.enter_context(patch("youtube_scraper.main.load_seeds", return_value={CHANNEL: {"channel_id": CHANNEL}}))
                stack.enter_context(patch("youtube_scraper.main.load_keywords", return_value={"keyword:saved": "saved"}))
                stack.enter_context(patch("youtube_scraper.main.YouTubeApiClient"))
                publisher = stack.enter_context(patch("youtube_scraper.main.KafkaPublisher"))
                service = stack.enter_context(patch("youtube_scraper.main.YouTubeScraperService"))
                service.return_value.run_poll.return_value.status = HealthStatus.HEALTHY
                self.assertEqual(main(), 0)
                service.return_value.run_poll.assert_called_once_with(selected, None)
                publisher.return_value.close.assert_called_once()

    def test_fatal_source_error_returns_failure_and_closes_publisher(self) -> None:
        """Do not report success when the official API rejects the configured key."""

        with ExitStack() as stack:
            stack.enter_context(patch("sys.argv", ["youtube-scraper"]))
            stack.enter_context(patch("youtube_scraper.main.load_settings", return_value=ScraperSettings()))
            stack.enter_context(patch("youtube_scraper.main.load_seeds", return_value={CHANNEL: {"channel_id": CHANNEL}}))
            stack.enter_context(patch("youtube_scraper.main.load_keywords", return_value={}))
            publisher = stack.enter_context(patch("youtube_scraper.main.KafkaPublisher"))
            service = stack.enter_context(patch("youtube_scraper.main.YouTubeScraperService"))
            service.return_value.run_poll.side_effect = YouTubeError("Key missing", code="API_KEY_MISSING")
            self.assertEqual(main(), 1)
            publisher.return_value.close.assert_called_once()
