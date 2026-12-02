"""Verify Story discovery and raw-event mapping against trimmed real logged-out payloads."""

import unittest
from pathlib import Path

from facebook_scraper.parser import (
    extract_ssr_json,
    find_stories,
    is_facebook_url,
    media_of,
    parse_graphql_body,
    pseudonym,
    published_at,
    story_event,
    video_page_story,
)
from scraper_shared.validation import validate_raw_post
from trend_contracts import ContentType, DiscoveryMethod, DiscoveryScope, Source

FIXTURES = Path(__file__).parent / "fixtures"
OBSERVED = "2026-11-26T00:00:00Z"


def fixture(name: str) -> str:
    """Read one fixture file as text."""

    return (FIXTURES / name).read_text(encoding="utf-8")


def story(post_id: str = "1", **overrides: object) -> dict:
    """Build a minimal synthetic Story mirroring the real node paths."""

    node = {
        "__typename": "Story", "post_id": post_id, "creation_time": 1795618805,
        "permalink_url": f"https://www.facebook.com/examplepage/posts/{post_id}",
        "actors": [{"__typename": "User", "id": "42", "name": "Example Page", "url": "https://www.facebook.com/examplepage"}],
        "comet_sections": {
            "content": {"story": {"message": {"text": "Giá vàng hôm nay #giavang #giavang #xuhuong"}}},
            "feedback": {"story": {"story_ufi_container": {"story": {"feedback_context": {"feedback_target_with_context": {
                "comet_ufi_summary_and_actions_renderer": {"feedback": {
                    "reaction_count": {"count": 7}, "share_count": {"count": 2}, "video_view_count": None,
                    "comment_rendering_instance": {"comments": {"total_count": 3}}}},
                "top_level_comments": {"edges": [{"node": {"feedback": {"comet_ufi_summary_and_actions_renderer": {
                    "feedback": {"reaction_count": {"count": 999}}}}}}]}}}}}}},
        },
    }
    node.update(overrides)
    return node


class GraphqlAndSsrTests(unittest.TestCase):
    """Decode transport formats and locate top-level stories."""

    def test_graphql_body_decodes_each_line_and_skips_garbage(self) -> None:
        """Every JSON line is decoded; the anti-hijacking guard and broken lines are ignored."""

        objects = parse_graphql_body('for (;;);{"a": 1}\nnot json\n\n{"b": 2}\n')
        self.assertEqual(objects, [{"a": 1}, {"b": 2}])

    def test_real_timeline_response_yields_distinct_stories(self) -> None:
        """A captured timeline page holds several Page posts with unique post IDs."""

        stories = find_stories(parse_graphql_body(fixture("timeline_graphql.txt")))
        self.assertGreaterEqual(len(stories), 2)
        self.assertEqual(len({item["post_id"] for item in stories}), len(stories))
        self.assertEqual(stories[0]["post_id"], "1665825928917056")

    def test_ssr_blocks_hold_the_page_story(self) -> None:
        """The first Page post is server-rendered into application/json script blocks."""

        stories = find_stories(extract_ssr_json(fixture("page.html")))
        self.assertEqual(len(stories), 1)
        self.assertTrue(stories[0]["post_id"].isdecimal())

    def test_duplicate_copies_keep_the_richest_and_nested_stories_are_skipped(self) -> None:
        """A permalink repeats its story; a shared post's original is not a separate result."""

        nested = story("2")
        outer = story("1", attached_story=nested)
        stub = {"__typename": "Story", "post_id": "1"}
        found = find_stories([{"x": stub}, {"y": outer}])
        self.assertEqual([item["post_id"] for item in found], ["1"])
        self.assertIs(found[0], outer)

    def test_story_requires_numeric_post_id(self) -> None:
        """Nodes without a decimal post ID are not stories."""

        self.assertEqual(find_stories([{"__typename": "Story", "post_id": "pfbid0abc"}]), [])


class EventMappingTests(unittest.TestCase):
    """Map stories to contract-valid events without inventing values."""

    def test_real_timeline_story_maps_to_a_valid_seed_event(self) -> None:
        """Seed events keep the Page identity, counts, text and publication time."""

        first = find_stories(parse_graphql_body(fixture("timeline_graphql.txt")))[0]
        event = story_event(first, OBSERVED, 1, salt="s", seed="thanhnien")
        validate_raw_post(event)
        self.assertEqual(event["source"], Source.FACEBOOK)
        self.assertEqual(event["external_id"], "1665825928917056")
        self.assertEqual(event["published_at"], "2026-11-25T15:00:05Z")
        self.assertTrue(event["url"].startswith("https://www.facebook.com/thanhnien/posts/"))
        self.assertIn("Úc thông qua", event["content"]["text"])
        self.assertEqual(event["author"]["display_name"], "Báo Thanh Niên")
        self.assertEqual(event["author"]["username"], "thanhnien")
        self.assertIs(event["author"]["verified"], True)
        self.assertEqual((event["metrics"]["likes"], event["metrics"]["comments"], event["metrics"]["shares"]), (4, 0, 0))
        self.assertEqual(event["discovery"], {"method": DiscoveryMethod.TARGET_ACCOUNT, "scope": DiscoveryScope.SEED,
                                              "target": "thanhnien", "query": None})
        self.assertEqual(event["content"]["title"], "Úc thông qua luật siết nội dung độc hại, phạt nặng nếu vi phạm")

    def test_group_post_pseudonymizes_the_personal_author(self) -> None:
        """A keyword result from a public group keeps counts and group but not who posted it."""

        found = find_stories(extract_ssr_json(fixture("group_permalink.html")))
        self.assertEqual(len(found), 1)
        event = story_event(found[0], OBSERVED, 3, salt="s", query="giá vàng")
        validate_raw_post(event)
        self.assertEqual(event["external_id"], "2606503123163269")
        self.assertEqual(event["author"], {"external_id": pseudonym("100000000000001", "s"), "username": None,
                                           "display_name": None, "followers": None, "verified": None})
        self.assertEqual((event["metrics"]["likes"], event["metrics"]["comments"], event["metrics"]["shares"]), (54, 17, 1))
        self.assertEqual(event["source_specific"]["facebook"]["group"], {"id": "1179298712550391", "name": "GIÁ VÀNG HÔM NAY 9999"})
        self.assertEqual(event["discovery"]["method"], DiscoveryMethod.KEYWORD_SEARCH)
        self.assertEqual(event["discovery"]["scope"], DiscoveryScope.EXPANDED)
        self.assertEqual(event["source_specific"]["facebook"]["discovered_via"], "duckduckgo")

    def test_group_feed_post_pseudonymizes_the_personal_author(self) -> None:
        """A post from a Group seed feed is a seed observation, but its personal poster stays pseudonymous."""

        found = find_stories(extract_ssr_json(fixture("group_permalink.html")))
        event = story_event(found[0], OBSERVED, 1, salt="s", seed="groups/1179298712550391", surface="group_feed", public_author=False)
        validate_raw_post(event)
        self.assertEqual(event["author"]["external_id"], pseudonym("100000000000001", "s"))
        self.assertIsNone(event["author"]["display_name"])
        self.assertEqual(event["discovery"]["method"], DiscoveryMethod.TARGET_ACCOUNT)
        self.assertEqual(event["discovery"]["scope"], DiscoveryScope.SEED)
        self.assertEqual(event["discovery"]["target"], "groups/1179298712550391")
        self.assertEqual(event["source_specific"]["facebook"]["surface"], "group_feed")
        self.assertEqual(event["source_specific"]["facebook"]["group"]["id"], "1179298712550391")

    def test_keyword_post_by_a_page_keeps_the_page_identity(self) -> None:
        """A delegate_page marks an organisation; its name and vanity stay."""

        found = find_stories(extract_ssr_json(fixture("post_permalink.html")))
        event = story_event(found[0], OBSERVED, 1, salt="s", query="giá vàng")
        validate_raw_post(event)
        self.assertEqual(event["author"]["display_name"], "Báo Dân Việt")
        self.assertEqual(event["author"]["username"], "baodientu")
        self.assertEqual(event["author"]["external_id"], "100022085943386")
        self.assertEqual((event["metrics"]["likes"], event["metrics"]["comments"]), (13, 1))

    def test_watch_page_video_maps_through_its_creation_story(self) -> None:
        """A /videos/ page yields the video's post with message, time, plays and reactions."""

        objects = extract_ssr_json(fixture("video_permalink.html"))
        node = video_page_story(objects, "29355097480776547")
        self.assertIsNotNone(node)
        url = "https://www.facebook.com/examplevideopage/videos/29355097480776547/"
        event = story_event(node, OBSERVED, 1, salt="s", query="bão", fallback_url=url)
        validate_raw_post(event)
        self.assertEqual(event["external_id"], "122178916280638868")
        self.assertEqual(event["content_type"], ContentType.VIDEO)
        self.assertEqual(event["url"], url)
        self.assertIn("Xanh SM", event["content"]["text"])
        self.assertEqual(event["published_at"], "2026-11-25T09:17:57Z")
        self.assertEqual((event["metrics"]["views"], event["metrics"]["likes"], event["metrics"]["comments"]), (1267, 2, 0))
        self.assertEqual(event["author"]["display_name"], "Example Video Page")
        self.assertEqual(event["content"]["thumbnail_url"], "https://scontent.example.fbcdn.net/poster.jpg")
        self.assertEqual(event["content"]["media_completeness"], "COMPLETE")
        self.assertEqual(video_page_story(objects, "999")["post_id"], "111")
        self.assertIsNone(video_page_story(objects, "123"))

    def test_album_photos_become_ordered_attachments(self) -> None:
        """A logged-out group album declares three photos but renders two: two attachments, PARTIAL."""

        found = find_stories(extract_ssr_json(fixture("group_permalink.html")))
        event = story_event(found[0], OBSERVED, 1, salt="s", query="giá vàng")
        validate_raw_post(event)
        media = event["content"]["media"]
        self.assertEqual([(item["role"], item["position"]) for item in media], [("attachment", 0), ("attachment", 1)])
        self.assertEqual(len({item["original_url"] for item in media}), 2)
        self.assertTrue(all(item["status"] == "NOT_REQUESTED" for item in media))
        self.assertEqual(event["content"]["media_completeness"], "PARTIAL")
        self.assertIsNone(event["content"]["thumbnail_url"])

    def test_link_share_and_text_posts(self) -> None:
        """A shared link keeps its preview as thumbnail; a text post has no media and is COMPLETE."""

        stories = find_stories(parse_graphql_body(fixture("timeline_graphql.txt")))
        shared = story_event(stories[0], OBSERVED, 1, salt="s", seed="thanhnien")
        self.assertEqual([item["role"] for item in shared["content"]["media"]], ["thumbnail"])
        self.assertEqual(shared["content"]["thumbnail_url"], shared["content"]["media"][0]["original_url"])
        text_only = story_event(story(), OBSERVED, 1, salt="s", seed="examplepage")
        self.assertEqual((text_only["content"]["media"], text_only["content"]["media_completeness"]), ([], "COMPLETE"))

    def test_album_larger_than_rendered_is_partial(self) -> None:
        """A declared album size above the rendered photos is reported as PARTIAL."""

        album = {"attachments": [{"styles": {"attachment": {"all_subattachments": {"count": 5, "nodes": [
            {"media": {"__typename": "Photo", "id": "1", "image": {"uri": "https://scontent.example.fbcdn.net/1.jpg"}}},
            {"media": {"__typename": "Photo", "id": "2", "viewer_image": {"uri": "https://scontent.example.fbcdn.net/2.jpg"},
                       "image": {"uri": "https://scontent.example.fbcdn.net/2-small.jpg"}}}]}}}}]}
        references, thumbnail, completeness = media_of(album)
        self.assertEqual([item["original_url"] for item in references],
                         ["https://scontent.example.fbcdn.net/1.jpg", "https://scontent.example.fbcdn.net/2.jpg"])
        self.assertEqual((thumbnail, completeness), (None, "PARTIAL"))

    def test_counts_come_from_the_post_summary_not_from_comments(self) -> None:
        """A comment's reaction count deeper in the tree never replaces the post's."""

        event = story_event(story(), OBSERVED, 1, salt="s", seed="examplepage")
        self.assertEqual(event["metrics"]["likes"], 7)
        self.assertEqual(event["metrics"]["comments"], 3)
        self.assertEqual(event["metrics"]["shares"], 2)
        self.assertIsNone(event["metrics"]["views"])
        self.assertEqual(event["content"]["tags"], ["giavang", "xuhuong"])

    def test_missing_values_stay_null(self) -> None:
        """No message, no counters and no time map to nulls instead of defaults."""

        bare = {"__typename": "Story", "post_id": "5", "url": "https://www.facebook.com/x/posts/5"}
        event = story_event(bare, OBSERVED, 1, salt="s", seed="x")
        validate_raw_post(event)
        self.assertIsNone(event["content"]["text"])
        self.assertIsNone(event["content"]["tags"])
        self.assertIsNone(event["metrics"])
        self.assertIsNone(event["published_at"])

    def test_video_attachment_marks_a_video(self) -> None:
        """Any Video attachment makes the post a video."""

        event = story_event(story(attachments=[{"media": {"__typename": "Video"}}]), OBSERVED, 1, salt="s", seed="examplepage")
        self.assertEqual(event["content_type"], ContentType.VIDEO)

    def test_fallback_url_is_used_and_foreign_urls_are_rejected(self) -> None:
        """Only Facebook URLs are accepted; a story without one uses the opened permalink."""

        bare = {"__typename": "Story", "post_id": "5", "permalink_url": "https://evil.example/x"}
        event = story_event(bare, OBSERVED, 1, salt="s", query="q", fallback_url="https://www.facebook.com/x/posts/5/")
        self.assertEqual(event["url"], "https://www.facebook.com/x/posts/5/")
        with self.assertRaises(ValueError):
            story_event(bare, OBSERVED, 1, salt="s", query="q")

    def test_exactly_one_of_seed_or_query(self) -> None:
        """A story is attributed to one target kind."""

        with self.assertRaises(ValueError):
            story_event(story(), OBSERVED, 1, salt="s")
        with self.assertRaises(ValueError):
            story_event(story(), OBSERVED, 1, salt="s", seed="a", query="b")

    def test_pseudonym_is_stable_salted_and_one_way(self) -> None:
        """The same account maps to the same pseudonym only under the same salt."""

        self.assertEqual(pseudonym("123", "a"), pseudonym("123", "a"))
        self.assertNotEqual(pseudonym("123", "a"), pseudonym("123", "b"))
        self.assertNotIn("123", pseudonym("123", "a"))

    def test_published_at_rejects_impossible_times(self) -> None:
        """Booleans, negatives and overflow are not timestamps."""

        self.assertIsNone(published_at({"creation_time": True}))
        self.assertIsNone(published_at({"creation_time": -1}))
        self.assertIsNone(published_at({"creation_time": 10**20}))

    def test_facebook_url_allowlist(self) -> None:
        """Only credential-free HTTPS Facebook hosts pass."""

        self.assertTrue(is_facebook_url("https://www.facebook.com/x"))
        self.assertTrue(is_facebook_url("https://m.facebook.com/x"))
        self.assertFalse(is_facebook_url("http://www.facebook.com/x"))
        self.assertFalse(is_facebook_url("https://user:pw@www.facebook.com/x"))
        self.assertFalse(is_facebook_url("https://facebook.com.evil.example/x"))
        self.assertFalse(is_facebook_url("https://www.facebook.com:8443/x"))


if __name__ == "__main__":
    unittest.main()
