"""Check experiment-derived card parsing and strict event-contract boundaries."""

import unittest

from scraper_shared.validation import validate_raw_post
from threads_scraper.parser import (
    candidate_metric,
    card_event,
    normalized_time,
    parse_count,
    profile_metadata,
    public_post_identity,
)


def sample_card(shortcode: str = "abc", username: str = "example") -> dict:
    """Return a visible card shaped like the successful experiment fixture."""

    return {
        "href": f"https://www.threads.com/@{username}/post/{shortcode}",
        "username": username, "timestamp": "2026-10-20T08:00:00.000Z",
        "text": "A visible post", "contentType": "post", "verified": True,
        "controls": [{"label": "Like", "nearby": "7"}, {"label": "Reply", "nearby": ""}],
    }


class ParserTests(unittest.TestCase):
    """Preserve observed counts, exact ownership, and unavailable source fields."""

    def test_compact_counts_match_experiment(self) -> None:
        """Parse compact counts and map Reply controls into shared comments."""

        self.assertEqual(parse_count("1.2K"), 1200)
        self.assertEqual(parse_count("1,234"), 1234)
        self.assertEqual(candidate_metric("Comment", "3"), ("comments", 3))
        self.assertIsNone(parse_count("unavailable"))

    def test_restricts_permalink_origin_and_exact_author(self) -> None:
        """Reject spoofed hosts, cross-author links, and non-post URLs."""

        self.assertIsNone(public_post_identity("https://threads.com.evil.test/@example/post/abc", "example"))
        self.assertIsNone(public_post_identity("https://www.threads.com/@other/post/abc", "example"))
        self.assertIsNone(public_post_identity("https://www.threads.com/@example/post/abc/media", "example"))
        self.assertEqual(public_post_identity("https://www.threads.net/@Example/post/abc?q=1", "example")[1], "abc")

    def test_maps_observed_card_to_shared_contract(self) -> None:
        """Keep visible zero and missing fields distinct in authenticated snapshots."""

        profile = profile_metadata("Example (@example) • Threads", "42 followers")
        event = card_event(sample_card(), "example", profile)
        validate_raw_post(event)
        self.assertEqual(event["external_id"], "abc")
        self.assertEqual(event["metrics"]["likes"], 7)
        self.assertEqual(event["metrics"]["comments"], 0)
        self.assertEqual(event["metrics"]["method"], "authenticated_web")
        self.assertIsNone(event["metrics"]["views"])
        self.assertIsNone(event["author"]["external_id"])
        self.assertEqual(event["author"]["followers"], 42)
        self.assertEqual(event["discovery"]["method"], "authenticated_profile_web")

    def test_preserves_missing_metrics_and_untrusted_timestamp(self) -> None:
        """Do not create an empty metrics snapshot or invent a missing timezone."""

        card = sample_card()
        card.update(controls=[], timestamp="2026-10-20T08:00:00")
        event = card_event(card, "example", {})
        validate_raw_post(event)
        self.assertIsNone(event["published_at"])
        self.assertIsNone(event["metrics"])
        self.assertIsNone(normalized_time("not-a-date"))

    def test_quote_and_foreign_card_handling(self) -> None:
        """Retain quote content type while excluding unrelated profile cards."""

        card = sample_card()
        card["contentType"] = "quote"
        self.assertEqual(card_event(card, "example", {})["content_type"], "quote")
        self.assertIsNone(card_event(sample_card(username="other"), "example", {}))

    def test_keyword_card_keeps_author_and_expanded_discovery(self) -> None:
        """Preserve search provenance without inventing profile-level metadata."""

        event = card_event(sample_card(username="outside"), "outside", {}, query="sample topic")
        validate_raw_post(event)
        self.assertEqual(event["author"]["username"], "outside")
        self.assertIsNone(event["author"]["followers"])
        self.assertEqual(event["discovery"], {
            "method": "keyword_search", "scope": "expanded", "target": None, "query": "sample topic",
        })
        self.assertEqual(event["source_specific"]["threads"]["collection_method"], "threads_authenticated_search_web")
