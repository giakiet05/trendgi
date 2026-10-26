"""Check CLI composition and manual recovery without real browser or broker access."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from trend_contracts import HealthStatus

from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import ChallengeRequiredError
from tiktok_scraper.main import main


class MainTests(unittest.TestCase):
    """Keep ad-hoc query selection and session recovery inside the existing CLI."""

    @patch("tiktok_scraper.main.TikTokScraperService")
    @patch("tiktok_scraper.main.KafkaPublisher")
    def test_query_only_does_not_implicitly_run_all_seeds(self, publisher, service) -> None:
        """Execute only selected seed/query targets and close the publisher on success."""

        service.return_value.run_poll.return_value = SimpleNamespace(status=HealthStatus.HEALTHY)
        with patch("sys.argv", ["tiktok", "--keyword", "iphone duo"]):
            self.assertEqual(main(), 0)
        self.assertEqual(service.return_value.run_poll.call_args.args[0], ["keyword:iphone duo"])
        service.return_value.start.assert_called_once()
        service.return_value.close.assert_called_once()
        publisher.return_value.close.assert_called_once()

    @patch("tiktok_scraper.main.TikTokScraperService")
    @patch("tiktok_scraper.main.KafkaPublisher")
    def test_challenge_returns_nonzero_and_closes_publisher(self, publisher, service) -> None:
        """Do not report a blocked run as completed ingestion."""

        service.return_value.run_poll.side_effect = ChallengeRequiredError("Manual verification required")
        with patch("sys.argv", ["tiktok", "--target", "vtv24news"]):
            self.assertEqual(main(), 1)
        service.return_value.close.assert_called_once()
        publisher.return_value.close.assert_called_once()

    @patch("tiktok_scraper.main.KafkaPublisher")
    @patch("tiktok_scraper.main.setup_session")
    @patch("tiktok_scraper.main.load_settings", return_value=ScraperSettings(headless=False))
    def test_manual_session_setup_does_not_connect_to_kafka(self, settings, setup, publisher) -> None:
        """Keep human login/verification independent of a crawl or broker publication."""

        with patch("sys.argv", ["tiktok", "--setup-session"]):
            self.assertEqual(main(), 0)
        setup.assert_called_once()
        publisher.assert_not_called()
