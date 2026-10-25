"""Verify CLI selection without reading credentials, opening browsers, or using Kafka."""

from contextlib import ExitStack
import unittest
from unittest.mock import patch

from trend_contracts import HealthStatus
from threads_scraper.config import ScraperSettings
from threads_scraper.main import main


class CliTests(unittest.TestCase):
    """Check profile-only, keyword-only, and combined command selection."""

    def test_cli_selects_requested_work_and_defaults_to_all_configured_targets(self) -> None:
        """Translate explicit queries into target IDs while retaining configured queries."""

        for arguments, selected in [
            ([], None),
            (["--target", "example"], ["example"]),
            (["--keyword", "new topic"], ["keyword:new topic"]),
            (["--target", "example", "--keyword", "new topic"], ["example", "keyword:new topic"]),
        ]:
            with self.subTest(arguments=arguments), ExitStack() as stack:
                stack.enter_context(patch("sys.argv", ["threads-scraper", *arguments]))
                stack.enter_context(patch("threads_scraper.main.load_settings", return_value=ScraperSettings("", "")))
                stack.enter_context(patch("threads_scraper.main.load_seeds", return_value={"example": "example"}))
                stack.enter_context(patch("threads_scraper.main.load_keywords", return_value={"keyword:saved topic": "saved topic"}))
                stack.enter_context(patch("threads_scraper.main.KafkaPublisher"))
                service = stack.enter_context(patch("threads_scraper.main.ThreadsScraperService"))
                service.return_value.run_poll.return_value.status = HealthStatus.HEALTHY
                self.assertEqual(main(), 0)
                service.return_value.run_poll.assert_called_once_with(selected, None)
                self.assertIn("keyword:saved topic", service.call_args.kwargs["keywords"])
                if "--keyword" in arguments:
                    self.assertEqual(service.call_args.kwargs["keywords"]["keyword:new topic"], "new topic")
