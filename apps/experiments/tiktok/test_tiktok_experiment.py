"""Check TikTok public detail mapping without network access."""

import unittest

from tiktok_experiment import event_from_item, observed_count, parse_search_links


class TikTokExperimentTests(unittest.TestCase):
    """Verify shared schema mapping and missing-value semantics."""

    def test_observed_count_preserves_zero_and_rejects_missing(self) -> None:
        """Keep measured zero distinct from a missing or invalid counter."""
        self.assertEqual(observed_count(0), 0)
        self.assertEqual(observed_count("1427"), 1427)
        self.assertIsNone(observed_count(None))
        self.assertIsNone(observed_count(True))
        self.assertIsNone(observed_count("1.2K"))

    def test_event_maps_public_video_detail(self) -> None:
        """Map stable IDs, publication time, author, and observed counters."""
        item = {
            "id": "7696488195638316308",
            "desc": "A test #topic",
            "createTime": "1791978307",
            "author": {"id": "123", "uniqueId": "vtv24news", "nickname": "VTV24", "verified": True},
            "authorStats": {"followerCount": 1000},
            "video": {"duration": 39, "cover": "https://example.test/cover.jpg"},
            "textExtra": [{"hashtagName": "topic"}],
            "stats": {"playCount": 1300000, "diggCount": 14200, "commentCount": 0, "shareCount": 17500, "collectCount": "1427"},
        }
        event = event_from_item(item, "vtv24news", 2)
        self.assertEqual(event["source"], "tiktok")
        self.assertEqual(event["external_id"], item["id"])
        self.assertEqual(event["published_at"], "2026-10-14T11:45:07Z")
        self.assertEqual(event["author"]["external_id"], "123")
        self.assertEqual(event["content"]["tags"], ["topic"])
        self.assertEqual(event["metrics"]["comments"], 0)
        self.assertEqual(event["metrics"]["saves"], 1427)
        self.assertEqual(event["discovery"]["target"], "vtv24news")
        self.assertEqual(event["source_specific"]["tiktok"]["result_rank"], 2)

    def test_search_links_and_discovery_mapping(self) -> None:
        """Count each stable video once and map keyword discovery separately from seeds."""
        text = "https://www.tiktok.com/@first/video/123\nhttps://www.tiktok.com/@second/video/123\nhttps://www.tiktok.com/@second/video/456\n"
        self.assertEqual(parse_search_links(text, 10), [("first", "123"), ("second", "456")])
        event = event_from_item({"id": "123"}, "first", 1, query="bạo loạn pháp")
        self.assertEqual(event["discovery"], {"method": "keyword_search", "scope": "expanded", "target": None, "query": "bạo loạn pháp"})
        with self.assertRaises(ValueError):
            parse_search_links("https://tiktok.example/@first/video/123", 10)

    def test_event_keeps_unobserved_fields_null(self) -> None:
        """Avoid inventing timestamps, follower counts, or engagement values."""
        event = event_from_item({"id": "123", "author": {}, "video": {}, "stats": {}, "textExtra": None}, "example", 1)
        self.assertIsNone(event["published_at"])
        self.assertIsNone(event["content"]["text"])
        self.assertIsNone(event["content"]["tags"])
        self.assertIsNone(event["author"]["followers"])
        self.assertIsNone(event["metrics"])


if __name__ == "__main__":
    unittest.main()
