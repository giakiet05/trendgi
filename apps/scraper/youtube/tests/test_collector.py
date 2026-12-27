"""Verify experiment-style uploads, keyword pagination, and partial collection outcomes."""

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from test_config_parser import CHANNEL, sample_video
from youtube_scraper.collector import collect_keyword, collect_seed
from youtube_scraper.config import ScraperSettings
from youtube_scraper.errors import (
    CrawlTimeoutError,
    TargetUnavailableError,
    YouTubeError,
)
from youtube_scraper.timeouts import Deadline


def channel_page() -> dict:
    """Return the experiment's channels.list uploads-playlist lookup fixture."""

    return {"items": [{"id": CHANNEL, "contentDetails": {"relatedPlaylists": {"uploads": "uploads-fixture"}}}]}


def id_page(indices: list[int], *, search: bool = False, token: str | None = None) -> dict:
    """Create a playlist/search ID page with an optional next-page cursor."""

    page = {"items": [{"id" if search else "contentDetails": {"videoId": f"{index:011d}"}} for index in indices]}
    if token is not None:
        page["nextPageToken"] = token
    return page


class CollectorTests(unittest.TestCase):
    """Check limits, official batch details, ownership, pagination, and deadline handling."""

    def setUp(self) -> None:
        """Prepare an offline API boundary and small independently configured budgets."""

        self.client = MagicMock()
        self.settings = ScraperSettings(seed_limit=2, keyword_limit=3, delay_seconds=0)

    def test_seed_reuses_uploads_playlist_and_deduplicates_ids_across_pages(self) -> None:
        """Hydrate each unique video once, using a cursor when the first page repeats IDs."""

        self.client.get.side_effect = [
            channel_page(), id_page([1, 1], token="next"), {"items": [sample_video(1)]},
            id_page([1, 2]), {"items": [sample_video(2)]},
        ]
        events = collect_seed(self.client, CHANNEL, self.settings)
        self.assertEqual([event["external_id"] for event in events], ["00000000001", "00000000002"])
        calls = self.client.get.call_args_list
        self.assertEqual([call.args[0] for call in calls], ["channels", "playlistItems", "videos", "playlistItems", "videos"])
        self.assertEqual(calls[3].args[1]["pageToken"], "next")
        self.assertEqual(calls[-1].args[1]["id"], "00000000002")

    def test_seed_skips_uploads_older_than_the_cutoff_and_stops_paging(self) -> None:
        """Hydrate only recent uploads and do not request the page after the cutoff."""

        recent = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        page = {"items": [{"contentDetails": {"videoId": f"{1:011d}", "videoPublishedAt": recent}},
                          {"contentDetails": {"videoId": f"{2:011d}", "videoPublishedAt": "2020-01-01T00:00:00Z"}}],
                "nextPageToken": "next"}
        self.client.get.side_effect = [channel_page(), page, {"items": [sample_video(1)]}]
        with self.assertLogs("scraper.youtube", level="INFO") as logs:
            events = collect_seed(self.client, CHANNEL, replace(self.settings, seed_limit=10))
        self.assertEqual([event["external_id"] for event in events], ["00000000001"])
        self.assertEqual(self.client.get.call_args_list[-1].args[1]["id"], "00000000001")
        self.assertEqual(self.client.get.call_count, 3)
        self.assertEqual(logs.records[-1].error_code, "OLDER_THAN_SINCE")

    def test_keyword_search_is_limited_to_the_age_window(self) -> None:
        """Send publishedAfter for the cutoff and omit it when the cutoff is disabled."""

        for hours, expected in ((168, True), (0, False)):
            with self.subTest(hours=hours):
                self.client.get.reset_mock()
                self.client.get.side_effect = [id_page([], search=True)]
                collect_keyword(self.client, "topic", replace(self.settings, max_age_hours=hours))
                params = self.client.get.call_args_list[0].args[1]
                self.assertEqual("publishedAfter" in params, expected)
                if expected:
                    sent = datetime.strptime(params["publishedAfter"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    self.assertLess(abs((datetime.now(timezone.utc) - timedelta(hours=168) - sent).total_seconds()), 60)

    def test_keyword_has_separate_cap_and_hydrates_metrics_from_actual_authors(self) -> None:
        """Search videos only, allow non-seed channels, and ignore a smaller seed cap."""

        self.client.get.side_effect = [id_page([1, 2, 3, 4], search=True), {"items": [sample_video(index, "outside") for index in (1, 2, 3)]}]
        events = collect_keyword(self.client, "topic test", replace(self.settings, seed_limit=1))
        self.assertEqual(len(events), 3)
        self.assertTrue(all(event["author"]["external_id"] == "outside" for event in events))
        self.assertTrue(all(event["discovery"]["scope"] == "expanded" for event in events))
        params = self.client.get.call_args_list[0].args[1]
        self.assertEqual((params["type"], params["order"], params["q"]), ("video", "date", "topic test"))
        self.assertEqual(params["maxResults"], "3")
        self.assertEqual(params["relevanceLanguage"], "vi")

    def test_more_than_one_api_batch_and_empty_playlist_page_with_cursor(self) -> None:
        """Respect the API's 50-result pages and follow nextPageToken even after an empty page."""

        self.client.get.side_effect = [
            channel_page(), id_page([], token="page1"),
            id_page(list(range(50)), token="page2"), {"items": [sample_video(index) for index in range(50)]},
            id_page([50]), {"items": [sample_video(50)]},
        ]
        events = collect_seed(self.client, CHANNEL, replace(self.settings, seed_limit=51))
        self.assertEqual(len(events), 51)
        calls = self.client.get.call_args_list
        self.assertEqual(calls[1].args[1]["maxResults"], "50")
        self.assertEqual(calls[4].args[1]["maxResults"], "1")
        self.assertLessEqual(len(calls[3].args[1]["id"].split(",")), 50)

    def test_keyword_search_uses_one_page_whatever_the_limit(self) -> None:
        """Ignore the next-page cursor of a search, even when the page was short or empty."""

        for found in (list(range(50)), list(range(49)), []):
            with self.subTest(found=len(found)):
                self.client.get.reset_mock()
                self.client.get.side_effect = [id_page(found, search=True, token="next"), {"items": [sample_video(index) for index in found]}]
                with self.assertLogs("scraper.youtube", level="INFO") as logs:
                    events = collect_keyword(self.client, "topic", replace(self.settings, keyword_limit=100))
                self.assertEqual(len(events), len(found))
                self.assertEqual([call.args[0] for call in self.client.get.call_args_list].count("search"), 1)
                self.assertEqual(logs.records[-1].error_code, "SEARCH_PAGE_LIMIT")

    def test_repeated_pagination_token_is_explicit_failure_with_partial_data(self) -> None:
        """Do not keep spending quota when the API repeats the same page token."""

        self.client.get.side_effect = [
            channel_page(), id_page([1], token="same"), {"items": [sample_video(1)]},
            id_page([1], token="same"),
        ]
        with self.assertRaises(TargetUnavailableError) as caught:
            collect_seed(self.client, CHANNEL, self.settings)
        self.assertEqual(caught.exception.code, "PAGINATION_STALLED")
        self.assertEqual(len(caught.exception.events), 1)

    def test_later_quota_or_timeout_failure_keeps_already_hydrated_page(self) -> None:
        """Preserve partial data for the service instead of silently dropping the active target."""

        for failure in (YouTubeError("Quota exhausted", code="QUOTA_EXCEEDED"), CrawlTimeoutError("TARGET_TIMEOUT")):
            with self.subTest(code=failure.code):
                self.client.get.side_effect = [
                    channel_page(), id_page([1], token="next"), {"items": [sample_video(1)]}, failure,
                ]
                with self.assertRaises(YouTubeError) as caught:
                    collect_seed(self.client, CHANNEL, self.settings)
                self.assertEqual(len(caught.exception.events), 1)

    def test_unavailable_and_empty_channels_are_different_outcomes(self) -> None:
        """Fail a missing channel but allow an accessible empty uploads playlist."""

        self.client.get.return_value = {"items": []}
        with self.assertRaises(TargetUnavailableError):
            collect_seed(self.client, CHANNEL, self.settings)
        self.client.get.side_effect = [channel_page(), id_page([])]
        self.assertEqual(collect_seed(self.client, CHANNEL, self.settings), [])

    def test_seed_does_not_claim_a_different_channels_video(self) -> None:
        """Preserve the experiment's ownership check without fabricating seed provenance."""

        self.client.get.side_effect = [channel_page(), id_page([1]), {"items": [sample_video(1, "outside")]}]
        with self.assertLogs("scraper.youtube", level="WARNING") as logs:
            events = collect_seed(self.client, CHANNEL, self.settings)
        self.assertEqual(events, [])
        self.assertIn("video_channel_mismatch", logs.output[0])

    def test_invalid_video_keeps_earlier_valid_observations(self) -> None:
        """Treat malformed API fields as target failures, retaining earlier valid cards."""

        broken = sample_video(2)
        broken["statistics"]["viewCount"] = "bad"
        self.client.get.side_effect = [id_page([1, 2], search=True), {"items": [sample_video(1), broken]}]
        with self.assertRaises(TargetUnavailableError) as caught:
            collect_keyword(self.client, "topic", self.settings)
        self.assertEqual(caught.exception.code, "INVALID_VIDEO_DATA")
        self.assertEqual(len(caught.exception.events), 1)

    def test_poll_deadline_is_passed_to_every_request(self) -> None:
        """Never extend a nearly exhausted poll by starting a fresh target budget."""

        self.client.get.side_effect = [id_page([], search=True)]
        with patch("youtube_scraper.timeouts.time.monotonic", return_value=10):
            deadline = Deadline.after(1)
            collect_keyword(self.client, "topic", self.settings, poll_deadline=deadline)
        self.assertIs(self.client.get.call_args.args[2], deadline)
