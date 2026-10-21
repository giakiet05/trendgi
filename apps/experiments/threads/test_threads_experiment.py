"""Regression checks for public counter parsing and permalink validation."""

import unittest
from unittest.mock import MagicMock, patch
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from threads_experiment import browser_display_args, candidate_metric, collect_page, common_event, discover_posts, discover_public_posts, load_seed_usernames, lookup_profile, main, mark_session_ready, parse_count, post_type, public_post_identity, session_is_ready, valid_post_url


class ThreadsExperimentTests(unittest.TestCase):
    """Check formats and URL boundaries seen in the live Threads experiment."""

    def test_compact_counts_and_comment_label(self) -> None:
        """Parse compact counts and map Threads' Comment control to replies."""
        self.assertEqual(parse_count("1.2K"), 1200)
        self.assertEqual(parse_count("1,234"), 1234)
        self.assertEqual(candidate_metric("Comment", "3"), ("replies", 3))
        self.assertEqual(candidate_metric("Reply", "7"), ("replies", 7))

    def test_permalink_host_is_restricted(self) -> None:
        """Reject redirects and unrelated hosts before opening a browser page."""
        self.assertIsNone(valid_post_url("https://threads.com.evil.test/@user/post/abc"))
        self.assertIsNone(valid_post_url("https://www.threads.com/@user/post/abc/other"))
        self.assertEqual(valid_post_url("https://www.threads.com/@user/post/abc"), "https://www.threads.com/@user/post/abc?hl=en")

    def test_public_post_link_belongs_to_exact_seed(self) -> None:
        """Use the visible shortcode only for posts on the selected seed profile."""
        self.assertEqual(public_post_identity("https://www.threads.com/@Example/post/abc", "example"), ("https://www.threads.com/@Example/post/abc", "abc"))
        self.assertIsNone(public_post_identity("https://www.threads.com/@other/post/abc", "example"))
        self.assertIsNone(public_post_identity("https://www.threads.com/@example/post/abc/media", "example"))

    def test_public_profile_discovery_preserves_visible_time_and_text(self) -> None:
        """Map one public profile link and its post metadata without guessing missing fields."""
        page = MagicMock()
        page.goto.return_value.status = 200
        page.title.return_value = "(2) Example (@example) • Threads, Say more"
        body = MagicMock()
        body.inner_text.return_value = "example\nExample\n42 followers"
        links = MagicMock()
        links.evaluate_all.return_value = [{
            "href": "https://www.threads.com/@example/post/abc",
            "shortcode": "abc",
            "timestamp": "2026-10-20T08:00:00.000Z",
            "text": "A visible post",
            "controls": [{"label": "Like", "nearby": "7"}, {"label": "Reply", "nearby": ""}],
            "contentType": "post",
            "verified": True,
        }]
        page.locator.side_effect = lambda selector: body if selector == "body" else links
        posts = discover_public_posts(page, "example", 1)
        self.assertEqual(posts[0]["id"], "abc")
        self.assertEqual(posts[0]["timestamp"], "2026-10-20T08:00:00.000Z")
        self.assertEqual(posts[0]["text"], "A visible post")
        self.assertEqual(post_type(posts[0]), "post")
        self.assertEqual(posts[0]["_observation"]["likes"], 7)
        self.assertEqual(posts[0]["_observation"]["replies"], 0)
        self.assertEqual(posts[0]["_observation"]["web_status"], "parsed_profile_card")
        self.assertEqual(posts[0]["_profile"]["follower_count"], 42)
        self.assertEqual(posts[0]["_profile"]["name"], "Example")

    def test_public_profile_rate_limit_stops_discovery(self) -> None:
        """Avoid further page requests when Threads explicitly rate limits the profile."""
        page = MagicMock()
        page.goto.return_value.status = 429
        with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
            discover_public_posts(page, "example", 3)
        page.locator.assert_not_called()

    def test_authenticated_keyword_search_maps_expanded_posts(self) -> None:
        """Collect posts from multiple authors while retaining the keyword discovery path."""
        page = MagicMock()
        page.goto.return_value.status = 200
        page.title.return_value = "Search • Threads"
        body = MagicMock()
        body.inner_text.return_value = "Search results"
        links = MagicMock()
        links.evaluate_all.return_value = [{
            "href": "https://www.threads.com/@rfi_vi/post/abc",
            "username": "rfi_vi",
            "timestamp": "2026-10-20T08:00:00Z",
            "text": "Bạo loạn tại Pháp",
            "controls": [{"label": "Reply", "nearby": "2"}],
            "contentType": "post",
            "verified": True,
        }]
        page.locator.side_effect = lambda selector: body if selector == "body" else links

        posts = discover_public_posts(page, None, 1, query="bạo loạn pháp", authenticated=True)
        event = common_event(posts[0], posts[0]["_observation"], "keyword_search", None, "bạo loạn pháp", posts[0]["_profile"])

        self.assertEqual(event["author"]["username"], "rfi_vi")
        self.assertEqual(event["metrics"]["comments"], 2)
        self.assertEqual(event["metrics"]["method"], "authenticated_web")
        self.assertEqual(event["discovery"]["scope"], "expanded")
        self.assertEqual(event["discovery"]["query"], "bạo loạn pháp")

    def test_recent_search_continues_after_temporary_empty_scrolls(self) -> None:
        """Keep scrolling when Threads pauses before loading more search cards."""
        page = MagicMock()
        page.goto.return_value.status = 200
        page.title.return_value = "Search • Threads"
        body = MagicMock()
        body.inner_text.return_value = "Search results"
        links = MagicMock()
        first = {"href": "https://www.threads.com/@one/post/abc", "username": "one", "controls": []}
        second = {"href": "https://www.threads.com/@two/post/def", "username": "two", "controls": []}
        links.evaluate_all.side_effect = [[first], [first], [first], [first], [first, second]]
        page.locator.side_effect = lambda selector: body if selector == "body" else links

        posts = discover_public_posts(page, None, 2, max_scrolls=4, query="bạo loạn pháp", search_sort="recent")

        self.assertEqual([post["id"] for post in posts], ["abc", "def"])
        self.assertIn("filter=recent", page.goto.call_args.args[0])
        self.assertEqual(page.evaluate.call_count, 4)

    def test_public_profile_scrolls_and_deduplicates_cards(self) -> None:
        """Accumulate newly rendered cards across scrolls without repeating shortcodes."""
        page = MagicMock()
        page.goto.return_value.status = 200
        page.title.return_value = "Example (@example) • Threads, Say more"
        body = MagicMock()
        body.inner_text.return_value = "example\nExample\n42 followers"
        links = MagicMock()
        first = {"href": "https://www.threads.com/@example/post/one", "timestamp": "2026-10-20T08:00:00Z", "text": "One", "controls": [], "contentType": "post", "verified": False}
        second = {"href": "https://www.threads.com/@example/post/two", "timestamp": "2026-10-20T07:00:00Z", "text": "Two", "controls": [], "contentType": "quote", "verified": False}
        links.evaluate_all.side_effect = [[first], [first, second]]
        page.locator.side_effect = lambda selector: body if selector == "body" else links

        posts = discover_public_posts(page, "example", 2, max_scrolls=2)

        self.assertEqual([post["id"] for post in posts], ["one", "two"])
        self.assertEqual([post_type(post) for post in posts], ["post", "quote"])
        self.assertEqual(posts[0]["_observation"]["web_status"], "parsed_profile_card_partial")
        self.assertIsNone(posts[0]["_observation"]["replies"])
        page.evaluate.assert_called_once_with("window.scrollTo(0, document.body.scrollHeight)")

    def test_post_rate_limit_keeps_metrics_missing(self) -> None:
        """Do not interpret a rate limited post page as an observed zero counter."""
        page = MagicMock()
        page.goto.return_value.status = 429
        result = collect_page(page, {"id": "abc", "permalink": "https://www.threads.com/@example/post/abc"}, Path("/tmp"))
        self.assertEqual(result["web_status"], "rate_limited")
        self.assertIsNone(result["likes"])

    def test_repost_facade_is_not_an_authored_post(self) -> None:
        """Keep repost activity distinct from a user's own original or quote posts."""
        self.assertEqual(post_type({"media_type": "REPOST_FACADE", "reposted_post": {"id": "123"}}), "repost")
        self.assertEqual(post_type({"media_type": "TEXT_POST", "is_quote_post": True}), "quote")
        self.assertEqual(post_type({"media_type": "TEXT_POST", "is_quote_post": False}), "post")

    @patch("threads_experiment.api_get")
    def test_discovery_paginates_and_deduplicates(self, api_get) -> None:
        """Use documented after cursors and count each API post ID once."""
        api_get.side_effect = [
            {"data": [{"id": "1"}, {"id": "2"}], "paging": {"cursors": {"after": "cursor-1"}}},
            {"data": [{"id": "2"}, {"id": "3"}], "paging": {"cursors": {"after": "cursor-2"}}},
        ]
        posts = discover_posts(False, "example", None, 3, "token", max_pages=2)
        self.assertEqual([post["id"] for post in posts], ["1", "2", "3"])
        self.assertEqual(api_get.call_args_list[1].args[1]["after"], "cursor-1")

    def test_common_event_preserves_missing_fields_and_metric_origin(self) -> None:
        """Keep unavailable fields null while mapping a public counter snapshot."""
        post = {"id": "123", "owner": {"id": "channel-1"}, "username": "example", "text": "Tin mới", "timestamp": "2026-10-19T12:00:00+0000", "permalink": "https://www.threads.com/@example/post/abc", "media_type": "TEXT_POST"}
        observation = {"observed_at": "2026-10-19T13:00:00Z", "likes": 0, "replies": None, "views": None, "shares": None, "reposts": None, "quotes": None, "metric_methods": {"likes": "public_web"}, "web_status": "parsed"}
        event = common_event(post, observation, "keyword_search", None, "tin mới")
        self.assertEqual(event["external_id"], "123")
        self.assertEqual(event["author"]["external_id"], "channel-1")
        self.assertEqual(event["published_at"], "2026-10-19T12:00:00Z")
        self.assertEqual(event["metrics"]["likes"], 0)
        self.assertIsNone(event["metrics"]["comments"])
        self.assertEqual(event["metrics"]["method"], "public_web")
        self.assertEqual(event["discovery"]["scope"], "expanded")
        self.assertIsNone(event["content"]["title"])

    def test_common_event_does_not_create_empty_metrics_snapshot(self) -> None:
        """Avoid a fake observation when no counter was available."""
        post = {"id": "123", "username": "example", "timestamp": "unparseable"}
        observation = {"observed_at": "2026-10-19T13:00:00Z", "web_status": "no_public_counters"}
        event = common_event(post, observation, "target_account", "example", None)
        self.assertIsNone(event["metrics"])
        self.assertIsNone(event["published_at"])
        self.assertIsNone(event["author"]["external_id"])
        self.assertEqual(event["source_specific"]["threads"]["published_at_raw"], "unparseable")

    def test_common_event_uses_authenticated_metric_enum(self) -> None:
        """Map profile counters from a logged-in browser to the common method enum."""
        post = {"id": "123", "username": "example"}
        observation = {
            "observed_at": "2026-10-20T07:00:00Z",
            "likes": 2,
            "metric_methods": {"likes": "public_profile_web"},
        }
        event = common_event(post, observation, "authenticated_profile_web", "example", None)
        self.assertEqual(event["metrics"]["method"], "authenticated_web")

    @patch("threads_experiment.api_get", return_value={"username": "EXAMPLE", "name": "Example"})
    def test_profile_lookup_accepts_exact_username_case_insensitively(self, api_get) -> None:
        """Accept an exact profile match despite the API's username casing."""
        self.assertEqual(lookup_profile("example", "token")["name"], "Example")
        api_get.assert_called_once_with("profile_lookup", {"username": "example"}, "token")

    def test_common_event_maps_observed_profile_without_inventing_id(self) -> None:
        """Fill available profile fields while preserving the absent stable author ID."""
        event = common_event(
            {"id": "123", "username": "example"},
            {"observed_at": "2026-10-19T13:00:00Z"},
            "target_account", "example", None,
            {"username": "example", "name": "Example", "follower_count": 42, "is_verified": False},
        )
        self.assertIsNone(event["author"]["external_id"])
        self.assertEqual(event["author"]["display_name"], "Example")
        self.assertEqual(event["author"]["followers"], 42)
        self.assertIs(event["author"]["verified"], False)

    def test_seed_file_validates_usernames(self) -> None:
        """Reject malformed seed configuration and deduplicate exact handles."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "seeds.json"
            path.write_text('["@Example", "example", "news.threads"]', encoding="utf-8")
            self.assertEqual(load_seed_usernames(path), ["example", "news.threads"])
            path.write_text('["../escape"]', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_seed_usernames(path)

    def test_browser_session_requires_explicit_confirmation_marker(self) -> None:
        """Treat a browser profile as reusable only after manual login confirmation."""
        with TemporaryDirectory() as directory:
            session_dir = Path(directory) / "session"
            self.assertFalse(session_is_ready(session_dir))
            mark_session_ready(session_dir)
            self.assertTrue(session_is_ready(session_dir))

    def test_browser_uses_native_wayland_when_available(self) -> None:
        """Pass Chromium's Ozone flag only when a Wayland display is present."""
        self.assertEqual(browser_display_args({"WAYLAND_DISPLAY": "wayland-0"}), ["--ozone-platform=wayland"])
        self.assertEqual(browser_display_args({"DISPLAY": ":0"}), [])

    @patch("threads_experiment.lookup_profile", return_value={"username": "example"})
    @patch("threads_experiment.discover_posts")
    @patch("threads_experiment.read_token", return_value="test-token")
    def test_cli_writes_common_schema_without_web(self, read_token, discover_posts, lookup_profile) -> None:
        """Exercise a bounded API-only run and inspect its persistent JSONL output."""
        discover_posts.return_value = [{"id": "post-1", "owner": {"id": "owner-1"}, "username": "example", "text": "Hello", "timestamp": "2026-10-19T12:00:00+0000", "permalink": "https://www.threads.com/@example/post/abc", "media_type": "TEXT_POST"}]
        with TemporaryDirectory() as directory:
            argv = ["threads_experiment.py", "--username", "example", "--skip-web", "--output-dir", directory]
            with patch("sys.argv", argv):
                self.assertEqual(main(), 0)
            files = list(Path(directory).glob("*.jsonl"))
            self.assertEqual(len(files), 1)
            event = json.loads(files[0].read_text(encoding="utf-8").strip())
            self.assertEqual(event["author"]["external_id"], "owner-1")
            self.assertEqual(event["discovery"]["target"], "example")
            self.assertIsNone(event["metrics"])

    @patch("threads_experiment.lookup_profile", return_value={"username": "second"})
    @patch("threads_experiment.discover_posts")
    @patch("threads_experiment.read_token", return_value="test-token")
    def test_seed_failure_does_not_discard_other_seed(self, read_token, discover_posts, lookup_profile) -> None:
        """Keep successful seed data and return failure when another profile is denied."""
        discover_posts.side_effect = [RuntimeError("permission denied"), [{"id": "post-2", "username": "second", "timestamp": "2026-10-19T12:00:00+0000"}]]
        with TemporaryDirectory() as directory:
            seed_file = Path(directory) / "seeds.json"
            seed_file.write_text('["first", "second"]', encoding="utf-8")
            argv = ["threads_experiment.py", "--seeds-file", str(seed_file), "--skip-web", "--output-dir", directory]
            with patch("sys.argv", argv):
                self.assertEqual(main(), 1)
            files = list(Path(directory).glob("*.jsonl"))
            self.assertEqual(len(files), 1)
            event = json.loads(files[0].read_text(encoding="utf-8").strip())
            self.assertEqual(event["discovery"]["target"], "second")


if __name__ == "__main__":
    unittest.main()
