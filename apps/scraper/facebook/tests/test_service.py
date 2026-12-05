"""Verify poll orchestration: ordering, failure isolation, poll-stopping errors and health."""

import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from uuid import uuid7

from facebook_scraper.config import ScraperSettings
from facebook_scraper.errors import (
    CrawlTimeoutError,
    RateLimitedError,
    TargetUnavailableError,
)
from facebook_scraper.parser import story_event
from facebook_scraper.service import FacebookScraperService
from scraper_shared.api.commands import (
    KeywordTarget,
    PollCommand,
    RuntimeOptions,
    SeedTarget,
)
from trend_contracts import HealthStatus

SETTINGS = ScraperSettings(target_delay_min_seconds=0, target_delay_max_seconds=0)
LOGGER = logging.getLogger("test.facebook")
LOGGER.addHandler(logging.NullHandler())
LOGGER.propagate = False


def pid(label: str) -> str:
    """Map a readable label to a deterministic numeric post ID."""

    return str(int.from_bytes(label.encode()[:8], "big"))


def event(label: str, *, seed: str | None = "thanhnien", query: str | None = None) -> dict:
    """Build a valid raw event for one synthetic post identified by a readable label."""

    post_id = pid(label)
    story = {"__typename": "Story", "post_id": post_id, "url": f"https://www.facebook.com/x/posts/{post_id}"}
    return story_event(story, "2026-11-26T00:00:00Z", 1, salt="s", seed=None if query else seed, query=query)


class FakePublisher:
    """Record acknowledged raw events and health events."""

    def __init__(self) -> None:
        """Start empty."""

        self.raw: list[dict] = []
        self.health: list[dict] = []

    def publish_raw_posts(self, events) -> int:
        """Acknowledge every event."""

        events = list(events)
        self.raw.extend(events)
        return len(events)

    def publish_source_health(self, health) -> None:
        """Record health."""

        self.health.append(health)


class FakePage:
    """Accept pacing waits."""

    def wait_for_timeout(self, milliseconds: float) -> None:
        """Do not wait."""


class FakeRuntime:
    """Run operations on a fake page and record lifecycle calls."""

    def __init__(self) -> None:
        """Start idle."""

        self.started = self.closed = False

    def start(self) -> None:
        """Mark started."""

        self.started = True

    def run(self, budget, operation):
        """Run the poll operation synchronously."""

        return operation(FakePage())

    def close(self) -> None:
        """Mark closed."""

        self.closed = True


class ServiceTests(unittest.TestCase):
    """Poll outcomes from scripted collector behaviour."""

    def make(self, seeds=None, keywords=None):
        """Build a service with fakes."""

        self.publisher = FakePublisher()
        self.runtime = FakeRuntime()
        return FacebookScraperService(SETTINGS, seeds if seeds is not None else {"thanhnien": "thanhnien", "baotuoitre": "baotuoitre"},
                                      self.publisher, LOGGER, browser_runtime=self.runtime, sampler=lambda a, b: a,
                                      keywords=keywords if keywords is not None else {"keyword:giá vàng": "giá vàng"})

    def test_healthy_poll_runs_seeds_before_keywords_and_deduplicates(self) -> None:
        """Seeds run first; a post seen twice is published once; health is HEALTHY."""

        calls = []

        def page(page, seed, settings, **kwargs):
            calls.append(seed)
            found = [event("1"), event(seed)]
            for item in found:
                kwargs["on_event"](item, 0)
            return found

        def keyword(page, query, settings, **kwargs):
            calls.append(f"keyword:{query}")
            found = [event("1", query=query), event("k", query=query)]
            for item in found:
                kwargs["on_event"](item, 0)
            return found

        service = self.make()
        with mock.patch("facebook_scraper.service.collect_page", page), mock.patch("facebook_scraper.service.collect_keyword", keyword):
            result = service.run_poll(["keyword:giá vàng", "thanhnien", "baotuoitre"])
        self.assertEqual(calls, ["thanhnien", "baotuoitre", "keyword:giá vàng"])
        self.assertEqual(result.status, HealthStatus.HEALTHY)
        self.assertEqual(result.items_published, 4)
        self.assertEqual(sorted(item["external_id"] for item in self.publisher.raw), sorted(pid(x) for x in ["1", "baotuoitre", "k", "thanhnien"]))
        self.assertEqual(self.publisher.health[-1]["status"], HealthStatus.HEALTHY)
        self.assertIn("last_success_at", self.publisher.health[-1])

    def test_ledger_shortens_known_pages_and_skips_failed_and_keywords(self) -> None:
        """A delivered Page gets the short window next poll; a failed Page and keywords keep the full one."""

        from scraper_shared.ledger import TargetLedger

        windows = []

        def page(page, seed, settings, **kwargs):
            windows.append((seed, settings.max_age_hours))
            if seed == "baotuoitre":
                raise TargetUnavailableError("gone", code="NO_POSTS_OBSERVED")
            found = [event(seed)]
            kwargs["on_event"](found[0], 0)
            return found

        with tempfile.TemporaryDirectory() as directory:
            service = self.make(keywords={})
            service._ledger = TargetLedger(Path(directory) / "ledger.json", refresh_hours=24)
            with mock.patch("facebook_scraper.service.collect_page", page):
                service.run_poll()
                service.run_poll()
            stored = set(json.loads((Path(directory) / "ledger.json").read_text(encoding="utf-8")))
        self.assertEqual(windows, [("thanhnien", 168), ("baotuoitre", 168), ("thanhnien", 24), ("baotuoitre", 168)])
        self.assertEqual(stored, {"thanhnien"})

    def test_image_download_request_archives_and_text_posts_stay_healthy(self) -> None:
        """With download_images on, the archiver receives the batch; a post without images is COMPLETE, not degraded."""

        archiver = mock.Mock()
        archiver.archive.return_value = 0
        self.publisher = FakePublisher()
        service = FacebookScraperService(SETTINGS, {}, self.publisher, LOGGER, browser_runtime=FakeRuntime(),
                                         sampler=lambda low, high: low, keywords={}, archiver=archiver)
        command = PollCommand(command_id=str(uuid7()), targets=(SeedTarget(kind="SEED", target_key="thanhnien", display_name="Thanh Niên"),),
                              options=RuntimeOptions(download_images=True))

        def page(page, seed, settings, **kwargs):
            kwargs["on_event"](event("m"), 0)
            return [event("m")]

        with tempfile.TemporaryDirectory() as directory, mock.patch("facebook_scraper.service.collect_page", page):
            result = service.run_poll(None, Path(directory), command=command)
        self.assertEqual(result.status, HealthStatus.HEALTHY)
        archiver.archive.assert_called()

    def test_truncated_albums_stay_healthy_but_failed_images_degrade(self) -> None:
        """PARTIAL albums keep a poll HEALTHY (counted as incomplete); an image that failed to archive degrades it."""

        def run(status: str) -> HealthStatus:
            archiver = mock.Mock()

            def archive(records, deadline):
                for record in records:
                    record["content"]["media"][0]["status"] = status
                    if status == "FAILED":
                        record["content"]["media"][0]["error_code"] = "MEDIA_HTTP_403"
                return 0

            archiver.archive.side_effect = archive
            album = event("album")
            album["content"]["media"] = [{"role": "attachment", "position": 0, "original_url": "https://scontent.example.fbcdn.net/a.jpg",
                                          "status": "NOT_REQUESTED", "storage": None, "error_code": None}]
            album["content"]["media_completeness"] = "PARTIAL"
            service = FacebookScraperService(SETTINGS, {"thanhnien": "thanhnien"}, FakePublisher(), LOGGER, browser_runtime=FakeRuntime(),
                                             sampler=lambda low, high: low, keywords={}, archiver=archiver)

            def page(page, seed, settings, **kwargs):
                kwargs["on_event"](album, 0)
                return [album]

            with mock.patch("facebook_scraper.service.collect_page", page):
                result = service.run_poll()
            self.assertEqual(result.media_counts["items_media_incomplete"], 1)
            return result.status

        self.assertEqual(run("NOT_REQUESTED"), HealthStatus.HEALTHY)
        self.assertEqual(run("FAILED"), HealthStatus.DEGRADED)

    def test_unavailable_or_timed_out_target_fails_alone(self) -> None:
        """One failed target degrades health while the others still publish."""

        def page(page, seed, settings, **kwargs):
            if seed == "thanhnien":
                error = TargetUnavailableError("gone", code="CONTENT_UNAVAILABLE")
                error.events = [event("partial")]
                raise error
            raise CrawlTimeoutError("TARGET_TIMEOUT")

        def keyword(page, query, settings, **kwargs):
            return [event("k", query=query)] if kwargs["on_event"](event("k", query=query), 0) is None else []

        service = self.make()
        with mock.patch("facebook_scraper.service.collect_page", page), mock.patch("facebook_scraper.service.collect_keyword", keyword):
            result = service.run_poll()
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertEqual(result.targets_failed, 2)
        self.assertEqual(sorted(item["external_id"] for item in self.publisher.raw), sorted([pid("k"), pid("partial")]))

    def test_throttling_stops_the_poll_after_publishing_health(self) -> None:
        """A rate limit skips the remaining targets, publishes partial events and health, then raises."""

        calls = []

        def page(page, seed, settings, **kwargs):
            calls.append(seed)
            error = RateLimitedError("slow down", code="FACEBOOK_THROTTLED")
            error.events = [event("seen")]
            raise error

        service = self.make()
        with mock.patch("facebook_scraper.service.collect_page", page), mock.patch("facebook_scraper.service.collect_keyword", mock.Mock()):
            with self.assertRaises(RateLimitedError) as caught:
                service.run_poll()
        self.assertEqual(calls, ["thanhnien"])
        self.assertEqual(caught.exception.outcome.status, HealthStatus.DEGRADED)
        self.assertEqual(caught.exception.outcome.targets_failed, 3)
        self.assertEqual([item["external_id"] for item in self.publisher.raw], [pid("seen")])
        self.assertEqual(self.publisher.health[-1]["status"], HealthStatus.DEGRADED)

    def test_nothing_collected_is_down(self) -> None:
        """A poll where every target failed without items reports DOWN."""

        def fail(*args, **kwargs):
            raise TargetUnavailableError("gone")

        service = self.make(keywords={})
        with mock.patch("facebook_scraper.service.collect_page", fail):
            result = service.run_poll()
        self.assertEqual(result.status, HealthStatus.DOWN)

    def test_unknown_targets_and_unsafe_poll_ids_are_rejected(self) -> None:
        """Selections must be configured targets and poll IDs safe path components."""

        service = self.make()
        with self.assertRaises(ValueError):
            service.run_poll(["unknown"])
        with self.assertRaises(ValueError):
            service.run_poll(poll_id="../x")

    def test_backend_command_targets_and_options_apply(self) -> None:
        """Command targets replace local ones; overrides reach the collectors; JSONL mirrors are written."""

        seen = {}

        def page(page, seed, settings, **kwargs):
            seen["seed"], seen["limit"] = seed, settings.seed_limit
            kwargs["on_event"](event("p"), 0)
            return [event("p")]

        command = PollCommand(command_id=str(uuid7()), targets=(SeedTarget(kind="SEED", target_key="@ThanhNien", display_name="Thanh Niên"),
                                                                KeywordTarget(kind="KEYWORD", query="Giá Vàng")),
                              options=RuntimeOptions(seed_item_limit=3))
        service = self.make(seeds={}, keywords={})
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch("facebook_scraper.service.collect_page", page), \
                mock.patch("facebook_scraper.service.collect_keyword", lambda *a, **k: []):
            result = service.run_poll(None, Path(directory), command=command)
            mirrored = (Path(directory) / result.poll_id / "raw-facebook.jsonl").read_text()
        self.assertEqual(seen, {"seed": "thanhnien", "limit": 3})
        self.assertIn(f'"external_id": "{pid("p")}"', mirrored)

    def test_invalid_command_seed_is_rejected(self) -> None:
        """A URL is not a Page name."""

        service = self.make()
        command = PollCommand(command_id=str(uuid7()), targets=(SeedTarget(kind="SEED", target_key="https://facebook.com/x", display_name="x"),))
        with self.assertRaises(ValueError):
            service.prepare_command(command)

    def test_runtime_lifecycle(self) -> None:
        """Start and close delegate to the browser runtime."""

        service = self.make()
        service.start()
        service.close()
        self.assertTrue(self.runtime.started and self.runtime.closed)


if __name__ == "__main__":
    unittest.main()
