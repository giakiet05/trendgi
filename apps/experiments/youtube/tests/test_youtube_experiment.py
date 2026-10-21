"""Verify YouTube mapping and seed collection with deterministic API fixtures."""

import unittest
from unittest.mock import patch

from youtube_experiment import collect_seed, duration_seconds, video_event


class YouTubeExperimentTests(unittest.TestCase):
    """Check item identity, missing values, snapshots and playlist pagination."""

    def test_duration(self):
        """Parse ordinary and long durations while keeping unknown values absent."""
        self.assertEqual(duration_seconds("PT1H2M3S"), 3723)
        self.assertEqual(duration_seconds("P1DT2M"), 86520)
        self.assertIsNone(duration_seconds(None))
        self.assertIsNone(duration_seconds("unknown"))

    def test_mapping_preserves_null_and_stable_identity(self):
        """Map observed zero separately from missing counters and keep video ID."""
        video = {
            "id": "video123",
            "snippet": {"channelId": "channel123", "title": "Test", "publishedAt": "2026-10-19T01:00:00Z"},
            "statistics": {"viewCount": "0"},
            "contentDetails": {"duration": "PT40S"},
        }
        event = video_event(video, "channel123", "2026-10-19T02:00:00Z")
        self.assertEqual(event["external_id"], "video123")
        self.assertEqual(event["metrics"]["views"], 0)
        self.assertIsNone(event["metrics"]["likes"])
        self.assertIsNone(event["content"]["tags"])
        self.assertEqual(event["content"]["duration_seconds"], 40)
        self.assertEqual(event["author"]["external_id"], "channel123")
        self.assertEqual(event["metrics"]["method"], "official_api")
        self.assertEqual(event["discovery"]["method"], "target_account")
        self.assertEqual(event["source_specific"]["youtube"]["api"], "youtube_data_api_v3")
        second = video_event(video, "channel123", "2026-10-19T03:00:00Z")
        self.assertEqual(event["external_id"], second["external_id"])
        self.assertNotEqual(event["event_id"], second["event_id"])

    @patch("youtube_experiment.api_get")
    def test_collect_deduplicates_playlist_ids(self, api_get):
        """Fetch across pages, request each video once and preserve a metric snapshot."""
        api_get.side_effect = [
            {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "uploads123"}}}]},
            {"items": [{"contentDetails": {"videoId": "a"}}, {"contentDetails": {"videoId": "a"}}], "nextPageToken": "page2"},
            {"items": [{"contentDetails": {"videoId": "b"}}]},
            {"items": [
                {"id": "a", "snippet": {"channelId": "channel123"}, "statistics": {"viewCount": "10"}},
                {"id": "b", "snippet": {"channelId": "channel123"}, "statistics": {"viewCount": "20"}},
            ]},
        ]
        events = collect_seed({"channel_id": "channel123"}, "test-key", 2)
        self.assertEqual([event["external_id"] for event in events], ["a", "b"])
        self.assertEqual(api_get.call_args.args[1]["id"], "a,b")


if __name__ == "__main__":
    unittest.main()
