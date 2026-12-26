"""Exercise one-poll YouTube orchestration without external API calls or Kafka writes."""

import json
import logging
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from uuid import uuid7

from scraper_shared.api.commands import PollCommand
from scraper_shared.control import PollCancelled, PollControl, checkpoint
from scraper_shared.kafka import PublishError
from scraper_shared.outcomes import PollExecutionError
from test_config_parser import CHANNEL, sample_video
from trend_contracts import HealthStatus
from youtube_scraper.config import ScraperSettings
from youtube_scraper.errors import (
    CrawlTimeoutError,
    TargetUnavailableError,
    YouTubeError,
)
from youtube_scraper.parser import utc_now, video_event
from youtube_scraper.service import YouTubeScraperService


class FakePublisher:
    """Capture acknowledged writes for assertions without creating a broker client."""

    def __init__(self) -> None:
        """Initialize raw observations and health outcomes."""

        self.raw = []
        self.health = []

    def publish_raw_posts(self, events) -> int:
        """Store the supplied observations and return their acknowledged count."""

        records = list(events)
        self.raw.extend(records)
        return len(records)

    def publish_source_health(self, event) -> None:
        """Store one source outcome for this poll."""

        self.health.append(event)


class ServiceTests(unittest.TestCase):
    """Verify snapshots, partial outcomes, fatal failures, and poll-local deduplication."""

    def test_cancel_flush_failure_preserves_confirmed_count(self) -> None:
        """Unconfirmed cancellation flush fails the run rather than claiming clean cancellation."""
        control = PollControl()
        control.start()
        event = video_event(sample_video(), CHANNEL, utc_now())
        self.publisher.publish_raw_posts = MagicMock(side_effect=PublishError("delivery failed", acknowledged_count=1))

        def collect(*args, **kwargs):
            """Retain one complete item then stop at the next cooperative boundary."""
            kwargs["on_event"](event)
            control.request("cancel",1)
            checkpoint()

        with control.bind(), patch("youtube_scraper.service.collect_seed",side_effect=collect):
            with self.assertRaises(PollExecutionError) as caught:
                self.service.run_poll([CHANNEL])
        self.assertEqual(caught.exception.code,"PUBLISH_FAILED")
        self.assertEqual(caught.exception.outcome.items_published,1)
        self.assertEqual(caught.exception.outcome.targets_failed,0)
        self.assertEqual(self.publisher.health,[])

    def test_cancel_flushes_completed_item_without_source_down(self) -> None:
        """Cancel inside a target, retaining its completed item and no fabricated health."""
        control = PollControl()
        control.start()
        event = video_event(sample_video(), CHANNEL, utc_now())

        def collect(*args, **kwargs):
            """Stream one complete item before observing cancellation at the next boundary."""
            kwargs["on_event"](event)
            control.request("cancel", 1)
            checkpoint()

        with control.bind(), patch("youtube_scraper.service.collect_seed", side_effect=collect):
            with self.assertRaises(PollCancelled):
                self.service.run_poll([CHANNEL])
        self.assertEqual(self.publisher.raw, [event])
        self.assertEqual(self.publisher.health, [])

    def test_pause_resume_inside_target_does_not_repeat_collection(self) -> None:
        """Resume the same target stack with its item buffer and dedup state intact."""
        control = PollControl()
        control.start()
        event = video_event(sample_video(), CHANNEL, utc_now())
        failures = []

        def resume() -> None:
            """Resume only after the collection owner has confirmed pause."""
            with control.condition:
                if not control.condition.wait_for(lambda: control.state == "PAUSED", timeout=2):
                    failures.append("pause was not acknowledged")
                    control.shutdown()
                    return
                control.request("resume", 2)

        def collect(*args, **kwargs):
            """Keep a completed item on the live collector stack across pause."""
            kwargs["on_event"](event)
            control.request("pause", 1)
            thread = threading.Thread(target=resume)
            thread.start()
            try:
                kwargs["poll_deadline"].remaining()
            finally:
                thread.join(2)
            return [event]

        with control.bind(), patch("youtube_scraper.service.collect_seed", side_effect=collect), patch("youtube_scraper.service.collect_keyword", return_value=[]):
            self.service.run_poll([CHANNEL])
        self.assertEqual(failures, [])
        self.assertEqual(self.publisher.raw, [event])
        self.assertEqual(control.state, "RUNNING")

    def test_backend_targets_and_request_options_are_poll_local(self) -> None:
        """Use backend channel/query definitions and restore environment request budgets."""

        self.client.with_timeout.return_value = self.client
        channel = "UC0000000000000000000000"
        command = PollCommand(command_id=str(uuid7()), targets=[
            {"kind": "SEED", "target_key": channel, "display_name": "New", "channel_config": {"group": "news"}},
            {"kind": "KEYWORD", "query": " NEW TOPIC "},
        ], options={"seed_item_limit": 7, "keyword_item_limit": 9, "request_timeout_seconds": 5})
        with patch("youtube_scraper.service.collect_seed", return_value=[]) as seed, patch("youtube_scraper.service.collect_keyword", return_value=[]) as search:
            self.assertEqual(self.service.run_poll(command=command).targets_requested, 2)
            self.assertEqual(seed.call_args.args[1], channel)
            self.assertEqual(seed.call_args.args[2].seed_limit, 7)
            self.assertEqual(search.call_args.args[1], "new topic")
            self.assertEqual(search.call_args.args[2].keyword_limit, 9)
            self.client.with_timeout.assert_called_with(5)
            self.service.run_poll(command=PollCommand(command_id=str(uuid7()), targets=command.targets))
            self.assertEqual(seed.call_args.args[2].seed_limit, 100)
            self.assertEqual(search.call_args.args[2].keyword_limit, 100)
            self.client.with_timeout.assert_called_with(30)
        self.assertNotIn(channel, self.service.target_names)

    def setUp(self) -> None:
        """Bind fake external dependencies to a real YouTube service."""

        self.publisher = FakePublisher()
        self.client = MagicMock()
        self.service = YouTubeScraperService(
            ScraperSettings(api_key="test-key", delay_seconds=0), {CHANNEL: {"channel_id": CHANNEL}},
            self.client, self.publisher, logging.getLogger("test.youtube.service"), keywords={"keyword:topic": "topic"},
        )

    def test_channels_run_in_parallel_and_all_publish(self) -> None:
        """Several channels are collected at once; every event is published exactly once."""

        channels = [f"UC{index:022d}" for index in range(6)]
        self.service._seeds = {channel: {"channel_id": channel} for channel in channels}
        self.service._keywords = {}
        self.service._settings = ScraperSettings(api_key="test-key", workers=3)
        barrier = threading.Barrier(3, timeout=5)
        active, peak, lock = [0], [0], threading.Lock()

        def collect(client, channel, settings, **kwargs):
            """Hold three channels at the barrier at the same time, then emit one video each."""
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            if channel in channels[:3]:
                barrier.wait()
            event = video_event(sample_video(int(channel[-6:]) + 1, channel), channel, utc_now())
            kwargs["on_event"](event)
            kwargs["on_batch"]()
            with lock:
                active[0] -= 1
            return [event]

        with patch("youtube_scraper.service.collect_seed", side_effect=collect):
            result = self.service.run_poll()
        self.assertEqual(peak[0], 3)
        self.assertEqual((result.status, result.items_published, result.targets_failed), (HealthStatus.HEALTHY, 6, 0))
        self.assertEqual(len({event["external_id"] for event in self.publisher.raw}), 6)

    def test_fatal_error_in_parallel_keeps_partial_items_and_skips_unstarted_channels(self) -> None:
        """A quota failure stops new channels; items already delivered stay published."""

        channels = [f"UC{index:022d}" for index in range(8)]
        self.service._seeds = {channel: {"channel_id": channel} for channel in channels}
        self.service._keywords = {}
        self.service._settings = ScraperSettings(api_key="test-key", workers=2)
        started, failed = [], threading.Event()

        def collect(client, channel, settings, **kwargs):
            """Fail with a quota error on the second channel; the others finish only after it has failed."""
            started.append(channel)
            if channel == channels[1]:
                # Released a moment after the error has propagated, so the stop flag is already set.
                threading.Timer(0.2, failed.set).start()
                error = YouTubeError("Quota exhausted", code="QUOTA_EXCEEDED")
                error.events = []
                raise error
            self.assertTrue(failed.wait(5))
            event = video_event(sample_video(int(channel[-6:]) + 1, channel), channel, utc_now())
            return [event]

        with patch("youtube_scraper.service.collect_seed", side_effect=collect):
            with self.assertRaises(YouTubeError) as caught:
                self.service.run_poll()
        self.assertEqual(caught.exception.code, "QUOTA_EXCEEDED")
        self.assertEqual(started, channels[:2])
        self.assertEqual(self.publisher.health[-1]["status"], HealthStatus.DEGRADED)

    def test_ledger_shortens_known_channels_after_delivery(self) -> None:
        """A completed channel is recorded, and the next poll asks for the shorter ledger window."""

        from scraper_shared.ledger import TargetLedger

        with TemporaryDirectory() as directory:
            ledger = TargetLedger(Path(directory) / "ledger.json", refresh_hours=24)
            self.service._ledger = ledger
            self.service._keywords = {}
            windows = []

            def collect(client, channel, settings, **kwargs):
                """Record the age window each poll asks for."""
                windows.append(settings.max_age_hours)
                return [video_event(sample_video(), channel, utc_now())]

            with patch("youtube_scraper.service.collect_seed", side_effect=collect):
                self.service.run_poll()
                self.service.run_poll()
        self.assertEqual(windows, [168, 24])

    def test_failed_channel_is_not_recorded(self) -> None:
        """A channel that failed keeps the full window next time."""

        from scraper_shared.ledger import TargetLedger

        with TemporaryDirectory() as directory:
            ledger = TargetLedger(Path(directory) / "ledger.json", refresh_hours=24)
            self.service._ledger = ledger
            self.service._keywords = {}
            with patch("youtube_scraper.service.collect_seed", side_effect=TargetUnavailableError("gone")):
                self.service.run_poll()
            self.assertEqual(ledger.max_age_hours(CHANNEL, 168), 168)

    @patch("youtube_scraper.service.collect_keyword")
    @patch("youtube_scraper.service.collect_seed")
    def test_seed_and_search_deduplicate_only_inside_one_poll(self, seed, search) -> None:
        """Mirror/publish one logical video per poll but retain subsequent metric observations."""

        seed.side_effect = [[video_event(sample_video(), CHANNEL, utc_now())] for _ in range(2)]
        search.return_value = [video_event(sample_video(), None, utc_now(), query="topic")]
        with TemporaryDirectory() as directory:
            result = self.service.run_poll(output_root=Path(directory), poll_id="chosen")
            raw = json.loads((result.output_dir / "raw-youtube.jsonl").read_text())
        self.assertEqual(result.status, HealthStatus.HEALTHY)
        self.assertEqual(result.items_published, 1)
        self.assertEqual(raw, self.publisher.raw[0])
        second = self.service.run_poll([CHANNEL])
        self.assertEqual(second.items_published, 1)
        self.assertEqual(len(self.publisher.raw), 2)
        self.assertNotEqual(self.publisher.raw[0]["event_id"], self.publisher.raw[1]["event_id"])
        self.assertEqual(self.publisher.health[0]["status"], HealthStatus.HEALTHY)

    @patch("youtube_scraper.service.collect_keyword", return_value=[])
    @patch("youtube_scraper.service.collect_seed")
    def test_target_timeout_retains_partial_and_continues(self, seed, search) -> None:
        """Keep the timed-out target's observations while reporting incomplete coverage."""

        error = CrawlTimeoutError("TARGET_TIMEOUT")
        error.events = [video_event(sample_video(), CHANNEL, utc_now())]
        seed.side_effect = error
        result = self.service.run_poll()
        self.assertEqual((result.status, result.items_published, result.targets_failed), (HealthStatus.DEGRADED, 1, 1))
        search.assert_called_once()
        self.assertNotIn("last_success_at", self.publisher.health[0])

    @patch("youtube_scraper.service.collect_keyword")
    @patch("youtube_scraper.service.collect_seed")
    def test_quota_and_poll_timeout_stop_remaining_targets_but_publish_partial(self, seed, search) -> None:
        """Expose fatal source errors only after preserving previously observed data."""

        # One worker keeps the sequential order this test is about; parallel stopping is covered separately.
        self.service._settings = ScraperSettings(api_key="test", workers=1)
        for error in (YouTubeError("Quota exhausted", code="QUOTA_EXCEEDED"), CrawlTimeoutError("POLL_TIMEOUT")):
            with self.subTest(code=error.code):
                error.events = [video_event(sample_video(), CHANNEL, utc_now())]
                seed.side_effect = error
                with self.assertRaises(YouTubeError) as caught:
                    self.service.run_poll()
                self.assertEqual(caught.exception.code, error.code)
                self.assertIsNotNone(caught.exception.outcome)
                self.assertEqual(self.publisher.health[-1]["status"], HealthStatus.DEGRADED)
                search.assert_not_called()
        self.assertEqual(len(self.publisher.raw), 2)

    @patch("youtube_scraper.service.collect_seed", side_effect=TargetUnavailableError("Missing channel"))
    def test_all_targets_unavailable_reports_down(self, _seed) -> None:
        """Do not mark a failed source healthy merely because the poll function returned."""

        result = self.service.run_poll([CHANNEL])
        self.assertEqual(result.status, HealthStatus.DOWN)
        self.assertEqual(result.targets_failed, 1)

    @patch("youtube_scraper.service.collect_seed", return_value=[])
    def test_observed_empty_playlist_is_healthy(self, _seed) -> None:
        """Distinguish a real empty API result from failure to observe the source."""

        result = self.service.run_poll([CHANNEL])
        self.assertEqual((result.status, result.items_published), (HealthStatus.HEALTHY, 0))

    def test_unknown_or_empty_selection_never_contacts_api(self) -> None:
        """Reject invalid backend/CLI selections before any external side effects."""

        for selected in ([], ["missing"]):
            with self.assertRaises(ValueError):
                self.service.run_poll(selected)
        self.client.get.assert_not_called()
        self.assertEqual(self.publisher.raw, [])

    @patch("youtube_scraper.service.collect_seed", return_value=[video_event(sample_video(), CHANNEL, utc_now())])
    def test_unconfirmed_kafka_delivery_is_not_success(self, _seed) -> None:
        """Propagate broker acknowledgment failures and do not publish success health."""

        with patch.object(self.publisher, "publish_raw_posts", side_effect=PublishError("Unconfirmed")):
            with self.assertRaises(PollExecutionError):
                self.service.run_poll([CHANNEL])
        self.assertEqual(self.publisher.health, [])

    @patch("youtube_scraper.service.collect_seed")
    def test_global_budget_clips_inter_target_delay(self, seed) -> None:
        """Stop before keyword execution when the configured global budget expires."""

        now = [0.0]

        def advance(seconds: float) -> None:
            """Advance the fake monotonic clock during the inter-target wait."""

            now[0] += seconds

        self.service._settings = ScraperSettings(api_key="test", poll_timeout_seconds=1, delay_seconds=4, workers=1)
        self.service._sleep = advance
        seed.return_value = [video_event(sample_video(), CHANNEL, utc_now())]
        with patch("youtube_scraper.timeouts.time.monotonic", side_effect=lambda: now[0]):
            with self.assertRaises(CrawlTimeoutError):
                self.service.run_poll()
        self.assertEqual(now[0], 1)
        self.assertEqual(len(self.publisher.raw), 1)

    @patch("youtube_scraper.service.collect_keyword")
    @patch("youtube_scraper.service.collect_seed")
    def test_keyword_rate_limit_degrades_poll_when_seeds_succeeded(self, seed, search) -> None:
        """Complete as DEGRADED instead of failing the whole poll when seeds already succeeded."""

        self.service._keywords = {"keyword:first": "first", "keyword:second": "second"}
        seed.return_value = [video_event(sample_video(), CHANNEL, utc_now())]
        search.side_effect = YouTubeError("YouTube API rate limited this poll", code="RATE_LIMITED")
        result = self.service.run_poll([CHANNEL, "keyword:first", "keyword:second"])
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertEqual(result.items_published, 1)
        self.assertEqual(result.targets_failed, 1)
        self.assertEqual([row["state"] for row in result.targets].count("NOT_ATTEMPTED"), 1)
        search.assert_called_once()

    @patch("youtube_scraper.service.collect_keyword")
    def test_keyword_rate_limit_remains_fatal_when_nothing_succeeded(self, search) -> None:
        """Keep RATE_LIMITED fatal when no target in the poll completed."""

        self.service._keywords = {"keyword:only": "only"}
        search.side_effect = YouTubeError("YouTube API rate limited this poll", code="RATE_LIMITED")
        with self.assertRaises(YouTubeError) as caught:
            self.service.run_poll(["keyword:only"])
        self.assertEqual(caught.exception.code, "RATE_LIMITED")


class StreamingMediaTests(unittest.TestCase):
    """Cover the complete source-to-shared-batch boundary without external APIs."""

    def test_page_is_published_before_collection_returns(self) -> None:
        """Confirm the first batch before the collector finishes the selected target."""

        import time
        publisher = FakePublisher()
        event = video_event(sample_video(), CHANNEL, utc_now())
        service = YouTubeScraperService(ScraperSettings(api_key="test"), {CHANNEL: {}}, MagicMock(), publisher, logging.getLogger("test.streaming"))

        def collect(*args, on_event=None, on_batch=None, **kwargs):
            """Simulate a page boundary before the remaining collection completes."""

            on_event(event, time.monotonic() + 5)
            on_batch()
            self.assertEqual(len(publisher.raw), 1)
            return [event]

        with patch("youtube_scraper.service.collect_seed", side_effect=collect):
            result = service.run_poll([CHANNEL])
        self.assertEqual(result.items_published, 1)
        self.assertEqual(len(publisher.raw), 1)

    def test_failed_thumbnail_preserves_item_and_degrades_health(self) -> None:
        """Keep source target success separate from an archival failure."""

        from scraper_shared.media import MediaArchiver, MediaError
        downloader = MagicMock()
        downloader.download.side_effect = MediaError("MEDIA_TOO_LARGE")
        publisher = FakePublisher()
        video = sample_video()
        video["snippet"]["thumbnails"] = {"high": {"url": "https://cdn.example/image"}}
        event = video_event(video, CHANNEL, utc_now())
        service = YouTubeScraperService(ScraperSettings(api_key="test"), {CHANNEL: {}}, MagicMock(), publisher, logging.getLogger("test.streaming"), archiver=MediaArchiver(MagicMock(), downloader))
        with patch("youtube_scraper.service.collect_seed", return_value=[event]):
            result = service.run_poll([CHANNEL])
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertEqual(result.targets_failed, 0)
        self.assertEqual(result.items_published, 1)
        self.assertEqual(result.media_counts["media_failed"], 1)
