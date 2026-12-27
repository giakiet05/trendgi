"""Drive the seed and keyword collectors against a scripted fake page built from real fixtures."""

import logging
import re
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from facebook_scraper.browser import PlaywrightError
from facebook_scraper.collector import (
    TimelineCapture,
    collect_keyword,
    collect_page,
    is_group,
    refresh_post,
    seed_url,
    select_story,
)
from facebook_scraper.config import ScraperSettings
from facebook_scraper.errors import (
    RateLimitedError,
    TargetUnavailableError,
)
from facebook_scraper.refresh import RefreshPost
from facebook_scraper.search import Permalink
from facebook_scraper.timeouts import Deadline

FIXTURES = Path(__file__).parent / "fixtures"
# Expected per-permalink warnings would otherwise reach stderr through logging's last-resort handler.
logging.getLogger("scraper.facebook").addHandler(logging.NullHandler())
FAST = ScraperSettings(initial_wait_min_seconds=0, initial_wait_max_seconds=0, scroll_wait_min_seconds=0,
                       scroll_wait_max_seconds=0, permalink_delay_min_seconds=0, permalink_delay_max_seconds=0,
                       target_delay_min_seconds=0, target_delay_max_seconds=0, max_age_hours=0, max_scrolls=6,
                       no_progress_checks=2, search_pages=1)
EMPTY_HTML = "<html><body></body></html>"
OPEN = {"text": "", "dialogs": []}
PROMPT = {"text": "", "dialogs": [{"text": "Log in to Facebook", "closable": True, "login_required": True}]}
WALL = {"text": "", "dialogs": [{"text": "Log in to continue", "closable": False, "login_required": True}]}
THROTTLED = {"text": "Trang này hiện không hiển thị", "dialogs": []}


def fixture(name: str) -> str:
    """Read one fixture file."""

    return (FIXTURES / name).read_text(encoding="utf-8")


def first_only(minimum: float, maximum: float) -> float:
    """Deterministic sampler returning the lower bound."""

    return minimum


class FakeResponse:
    """Mimic a browser response event."""

    def __init__(self, url: str, body: str, *, name: str = "ProfileCometTimelineFeedRefetchQuery", status: int = 200) -> None:
        """Store response attributes."""

        self.url, self.status, self._body = url, status, body
        self.request = type("Request", (), {"headers": {"x-fb-friendly-name": name}})()

    def body(self) -> bytes:
        """Return the encoded body."""

        return self._body.encode()


class FakeLocator:
    """Mimic a locator over the scripted dialog state."""

    def __init__(self, page: "FakePage", selector: str) -> None:
        """Bind the page and selector."""

        self.page, self.selector = page, selector

    def count(self) -> int:
        """Count matching elements."""

        if "Next" in self.selector:
            return int(self.page.has_next)
        return int(any(self.page.current_state()["dialogs"]))

    @property
    def first(self) -> "FakeLocator":
        """Return the first match."""

        return self

    def click(self, **_: object) -> None:
        """Dismiss the prompt or follow pagination."""

        if "Next" in self.selector:
            self.page.navigations.append("next")
            return
        if self.page.fail_dismiss:
            raise PlaywrightError("element is not visible")
        self.page.dismissed += 1


class FakeMouse:
    """Fire one scripted timeline response per wheel tick."""

    def __init__(self, page: "FakePage") -> None:
        """Bind the page."""

        self.page = page

    def move(self, x: float, y: float) -> None:
        """Ignore pointer moves."""

    def wheel(self, dx: float, dy: float) -> None:
        """Deliver the next queued response and advance the scripted state."""

        self.page.scrolls += 1
        if self.page.scroll_bodies:
            response = FakeResponse("https://www.facebook.com/api/graphql/", self.page.scroll_bodies.pop(0),
                                    name=self.page.scroll_operation)
            for handler in list(self.page.handlers):
                handler(response)
        if self.page.scroll_states:
            self.page.state = self.page.scroll_states.pop(0)


class FakePage:
    """Serve scripted documents, states and responses by URL."""

    def __init__(self, documents: dict[str, tuple[int, str]], *, state: dict | None = None,
                 states_by_url: dict[str, dict] | None = None, scroll_bodies: list[str] | None = None,
                 scroll_states: list[dict] | None = None) -> None:
        """Script the page."""

        self.documents = documents
        self.state = state or OPEN
        self.states_by_url = states_by_url or {}
        self.scroll_bodies = scroll_bodies or []
        self.scroll_states = scroll_states or []
        self.handlers: list = []
        self.url = "about:blank"
        self.visited: list[str] = []
        self.navigations: list[str] = []
        self.dismissed = 0
        self.scrolls = 0
        self.has_next = False
        self.fail_dismiss = False
        self.scroll_operation = "ProfileCometTimelineFeedRefetchQuery"
        self.mouse = FakeMouse(self)

    def current_state(self) -> dict:
        """Return the state for the current URL."""

        for prefix, state in self.states_by_url.items():
            if self.url.startswith(prefix):
                return state
        return self.state

    def goto(self, url: str, **_: object):
        """Load a scripted document."""

        self.url = url
        self.visited.append(url)
        status = self.documents.get(url, (200, EMPTY_HTML))[0]
        return type("Response", (), {"status": status})()

    def content(self) -> str:
        """Return the current document."""

        return self.documents.get(self.url, (200, EMPTY_HTML))[1]

    def evaluate(self, script: str) -> dict:
        """Return the scripted classification signals."""

        return self.current_state()

    def eval_on_selector_all(self, selector: str, script: str) -> list[str]:
        """Return result anchor hrefs of the current document."""

        return [href.replace("&amp;", "&") for href in re.findall(r'class="result__a" href="([^"]+)"', self.content())]

    def locator(self, selector: str) -> FakeLocator:
        """Return a scripted locator."""

        return FakeLocator(self, selector)

    def wait_for_timeout(self, milliseconds: float) -> None:
        """Do not actually wait."""

    def on(self, event: str, handler) -> None:
        """Register a response handler."""

        self.handlers.append(handler)

    def remove_listener(self, event: str, handler) -> None:
        """Unregister a response handler."""

        self.handlers.remove(handler)

    @contextmanager
    def expect_navigation(self, **_: object):
        """Accept pagination."""

        yield


def page_documents() -> dict[str, tuple[int, str]]:
    """Return the Page document of the Thanh Niên fixture."""

    return {"https://www.facebook.com/thanhnien": (200, fixture("page.html"))}


class SeedCollectorTests(unittest.TestCase):
    """Collect a Page timeline until a stop condition."""

    def collect(self, page: FakePage, settings: ScraperSettings = FAST) -> list:
        """Run the seed collector with streaming capture."""

        self.streamed: list = []
        return collect_page(page, "thanhnien", settings, poll_deadline=Deadline.after(60), sampler=first_only,
                            on_event=lambda event, _: self.streamed.append(event))

    def test_ssr_then_timeline_until_the_login_wall(self) -> None:
        """The first post comes from SSR, more from scroll responses; the hard wall stops scrolling."""

        body = fixture("timeline_graphql.txt")
        page = FakePage(page_documents(), state=PROMPT, scroll_bodies=[body], scroll_states=[OPEN, WALL])
        events = self.collect(page)
        self.assertEqual(page.dismissed, 1)
        self.assertEqual(page.scrolls, 2)
        self.assertGreaterEqual(len(events), 3)
        self.assertEqual(len({event["external_id"] for event in events}), len(events))
        self.assertEqual([event["source_specific"]["facebook"]["result_rank"] for event in events], list(range(1, len(events) + 1)))
        self.assertEqual(self.streamed, events)
        self.assertEqual(page.handlers, [])

    def test_response_arriving_with_the_wall_is_still_read(self) -> None:
        """Posts of a response delivered during the last access check are kept."""

        page = FakePage(page_documents(), state=OPEN, scroll_states=[WALL])
        evaluate = page.evaluate

        def late(script: str) -> dict:
            """Deliver the response only once the wall is being observed."""

            if page.scrolls and page.scroll_bodies:
                response = FakeResponse("https://www.facebook.com/api/graphql/", page.scroll_bodies.pop(0))
                for handler in list(page.handlers):
                    handler(response)
            return evaluate(script)

        wheel = page.mouse.wheel

        def scroll(dx: float, dy: float) -> None:
            """Advance the state without delivering the response."""

            bodies, page.scroll_bodies = page.scroll_bodies, []
            wheel(dx, dy)
            page.scroll_bodies = bodies

        page.evaluate, page.mouse.wheel = late, scroll
        page.scroll_bodies = [fixture("timeline_graphql.txt")]
        self.assertGreaterEqual(len(self.collect(page)), 3)

    def test_body_still_downloading_at_the_wall_is_awaited(self) -> None:
        """A counted response whose body completes shortly after the stop is not lost; a stuck one is given up."""

        for ready_after, expected in ((3, 3), (None, 1)):
            page = FakePage(page_documents(), state=OPEN, scroll_states=[WALL])
            waits: list[float] = []
            capture = TimelineCapture()

            def wait(milliseconds: float, waits=waits, capture=capture, ready_after=ready_after) -> None:
                """Finish the pending body after a few settle waits."""

                waits.append(milliseconds)
                if ready_after is not None and len(waits) == ready_after and capture.pending:
                    capture.bodies.append(fixture("timeline_graphql.txt"))
                    capture.pending = 0

            page.wait_for_timeout = wait
            capture.responses = capture.pending = 1
            with self.subTest(ready_after=ready_after), mock.patch("facebook_scraper.collector.TimelineCapture", return_value=capture), \
                    mock.patch("facebook_scraper.collector.log_event") as log:
                self.assertGreaterEqual(len(self.collect(page)), expected)
                self.assertLessEqual(len(waits), 40)
                self.assertEqual("response_bodies_lost" in [call.args[2] for call in log.call_args_list], ready_after is None)

    def test_failed_prompt_dismissal_does_not_stop_the_target(self) -> None:
        """A close button that cannot be clicked is ignored; posts already seen are kept."""

        page = FakePage(page_documents(), state=PROMPT)
        page.fail_dismiss = True
        events = self.collect(page)
        self.assertEqual(len(events), 1)

    def test_seed_limit_stops_early(self) -> None:
        """No more posts than the seed limit are kept."""

        page = FakePage(page_documents(), scroll_bodies=[fixture("timeline_graphql.txt")])
        events = self.collect(page, _replace(FAST, seed_limit=2))
        self.assertEqual(len(events), 2)

    def test_no_progress_stops_scrolling(self) -> None:
        """Scrolling stops after the configured number of scrolls without a new post."""

        page = FakePage(page_documents())
        events = self.collect(page)
        self.assertEqual(len(events), 1)
        self.assertEqual(page.scrolls, FAST.no_progress_checks)

    def test_old_posts_are_dropped(self) -> None:
        """Posts older than the age cutoff are skipped; the target still succeeds when some were seen."""

        page = FakePage(page_documents())
        events = self.collect(page, _replace(FAST, max_age_hours=1))
        self.assertEqual(events, [])

    def test_throttle_and_checkpoint_stop_the_target(self) -> None:
        """Facebook's throttle page fails the target; a checkpoint redirect stops the poll as a block."""

        with self.assertRaises(TargetUnavailableError) as unserved:
            self.collect(FakePage(page_documents(), state=THROTTLED))
        self.assertEqual(unserved.exception.code, "PAGE_NOT_SERVED")
        page = FakePage(page_documents())
        page.goto = lambda url, **_: (setattr(page, "url", "https://www.facebook.com/checkpoint/1"),
                                      type("R", (), {"status": 200})())[1]
        with self.assertRaises(RateLimitedError):
            self.collect(page)

    def test_partial_events_survive_a_mid_scroll_throttle(self) -> None:
        """Posts seen before throttling are attached to the error."""

        page = FakePage(page_documents(), scroll_states=[THROTTLED])
        with self.assertRaises(TargetUnavailableError) as caught:
            self.collect(page)
        self.assertEqual(len(caught.exception.events), 1)

    def test_empty_or_missing_page_fails(self) -> None:
        """A Page without posts, or an HTTP 404, is unavailable rather than empty success."""

        with self.assertRaises(TargetUnavailableError) as empty:
            self.collect(FakePage({"https://www.facebook.com/thanhnien": (200, EMPTY_HTML)}))
        self.assertEqual(empty.exception.code, "NO_POSTS_OBSERVED")
        with self.assertRaises(TargetUnavailableError) as missing:
            self.collect(FakePage({"https://www.facebook.com/thanhnien": (404, EMPTY_HTML)}))
        self.assertEqual(missing.exception.code, "HTTP_404")

    def test_http_429_uses_the_throttle_code_the_server_backs_off_on(self) -> None:
        """HTTP 429 is reported like Facebook's throttle page."""

        with self.assertRaises(RateLimitedError) as caught:
            self.collect(FakePage({"https://www.facebook.com/thanhnien": (429, EMPTY_HTML)}))
        self.assertEqual(caught.exception.code, "FACEBOOK_THROTTLED")


class GroupCollectorTests(unittest.TestCase):
    """Collect a public Group feed: newest first, group feed responses only, posters pseudonymized."""

    URL = "https://www.facebook.com/groups/1179298712550391/?sorting_setting=CHRONOLOGICAL"

    def collect(self, page: FakePage) -> list:
        """Run the seed collector on a Group key."""

        return collect_page(page, "groups/1179298712550391", FAST, poll_deadline=Deadline.after(60), sampler=first_only)

    def test_group_url_and_key(self) -> None:
        """Groups are recognized by prefix and open sorted newest first; Pages keep their plain URL."""

        self.assertTrue(is_group("groups/1179298712550391"))
        self.assertFalse(is_group("thanhnien"))
        self.assertEqual(seed_url("groups/1179298712550391"), self.URL)
        self.assertEqual(seed_url("thanhnien"), "https://www.facebook.com/thanhnien")

    def test_group_feed_responses_are_kept(self) -> None:
        """Group feed GraphQL bodies are parsed and tagged group_feed (poster pseudonyms: see the parser tests)."""

        page = FakePage({self.URL: (200, fixture("page.html"))}, scroll_bodies=[fixture("timeline_graphql.txt")])
        page.scroll_operation = "GroupsCometFeedRegularStoriesPaginationQuery"
        events = self.collect(page)
        self.assertEqual(page.visited[0], self.URL)
        self.assertGreaterEqual(len(events), 3)
        for event in events:
            self.assertEqual(event["source_specific"]["facebook"]["surface"], "group_feed")
            self.assertEqual(event["discovery"]["target"], "groups/1179298712550391")

    def test_page_timeline_responses_are_ignored_on_a_group(self) -> None:
        """Only the group feed operation counts; other GraphQL traffic adds nothing."""

        page = FakePage({self.URL: (200, fixture("page.html"))}, scroll_bodies=[fixture("timeline_graphql.txt")])
        self.assertEqual(len(self.collect(page)), 1)

    def test_private_or_missing_group_fails(self) -> None:
        """A Group that shows no posts (private, removed) is unavailable."""

        with self.assertRaises(TargetUnavailableError) as empty:
            self.collect(FakePage({self.URL: (200, EMPTY_HTML)}))
        self.assertEqual(empty.exception.code, "NO_POSTS_OBSERVED")
        self.assertIn("Group", str(empty.exception))


class KeywordCollectorTests(unittest.TestCase):
    """Discover permalinks on DuckDuckGo and read them logged out."""

    SEARCH = "https://html.duckduckgo.com/html/?q=site%3Afacebook.com%20gi%C3%A1%20v%C3%A0ng&df=d&kl=vn-vi"
    GROUP = "https://www.facebook.com/groups/1179298712550391/posts/2606503123163269/"
    POST = "https://www.facebook.com/baodientu/posts/2132050164207828/"

    def documents(self) -> dict[str, tuple[int, str]]:
        """Return the search page and two readable permalinks."""

        return {self.SEARCH: (200, fixture("ddg_results.html")), self.GROUP: (200, fixture("group_permalink.html")),
                self.POST: (200, fixture("post_permalink.html"))}

    def collect(self, page: FakePage, settings: ScraperSettings = FAST) -> list:
        """Run the keyword collector."""

        return collect_keyword(page, "giá vàng", settings, poll_deadline=Deadline.after(60), sampler=first_only)

    def test_readable_permalinks_become_events_and_unreadable_ones_are_skipped(self) -> None:
        """Two fixtures parse; the other eight discovered links expose no post and are skipped."""

        page = FakePage(self.documents())
        events = self.collect(page)
        self.assertEqual([event["external_id"] for event in events], ["2606503123163269", "2132050164207828"])
        self.assertEqual(page.visited[0], self.SEARCH)
        self.assertEqual(len(page.visited), 11)
        self.assertTrue(all(event["discovery"]["query"] == "giá vàng" for event in events))

    def test_video_permalinks_use_the_watch_page_adapter(self) -> None:
        """A discovered /videos/ link is read through its creation_story."""

        video = "https://www.facebook.com/examplevideopage/videos/29355097480776547/"
        href = "//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.facebook.com%2Fexamplevideopage%2Fvideos%2Fslug%2F29355097480776547%2F&amp;rut=x"
        documents = {self.SEARCH: (200, f'<a rel="nofollow" class="result__a" href="{href}">r</a>'),
                     video: (200, fixture("video_permalink.html"))}
        events = self.collect(FakePage(documents))
        self.assertEqual([event["external_id"] for event in events], ["122178916280638868"])
        self.assertEqual(events[0]["url"], video)

    def test_keyword_limit_caps_opened_permalinks(self) -> None:
        """Only the first ``keyword_limit`` discovered permalinks are opened."""

        page = FakePage(self.documents())
        events = self.collect(page, _replace(FAST, keyword_limit=1))
        self.assertEqual(len(page.visited), 2)
        self.assertEqual(len(events), 1)

    def test_search_block_and_unknown_layout(self) -> None:
        """A DuckDuckGo challenge or HTTP 202 stops; an unrecognized page is unavailable; no results is empty."""

        blocked = {self.SEARCH: (200, '<div class="anomaly-modal__title">Unfortunately, bots use DuckDuckGo too.</div>')}
        with self.assertRaises(RateLimitedError) as caught:
            self.collect(FakePage(blocked))
        self.assertEqual(caught.exception.code, "SEARCH_BLOCKED")
        with self.assertRaises(RateLimitedError):
            self.collect(FakePage({self.SEARCH: (202, EMPTY_HTML)}))
        with self.assertRaises(TargetUnavailableError) as unknown:
            self.collect(FakePage({self.SEARCH: (200, EMPTY_HTML)}))
        self.assertEqual(unknown.exception.code, "SEARCH_RESULTS_UNRECOGNIZED")
        self.assertEqual(self.collect(FakePage({self.SEARCH: (200, '<div class="no-results">No results.</div>')})), [])

    def test_facebook_throttle_on_a_permalink_stops_with_partial_events(self) -> None:
        """Throttling after the first readable permalink keeps that post and stops."""

        page = FakePage(self.documents(), states_by_url={self.POST: THROTTLED})
        with self.assertRaises(TargetUnavailableError) as caught:
            self.collect(page)
        self.assertEqual(caught.exception.code, "PAGE_NOT_SERVED")
        self.assertEqual([event["external_id"] for event in caught.exception.events], ["2606503123163269"])

    def test_all_permalinks_unreadable_is_a_failure(self) -> None:
        """Discovered results that never yield a post are not an empty success."""

        documents = {self.SEARCH: (200, fixture("ddg_results.html"))}
        with self.assertRaises(TargetUnavailableError) as caught:
            self.collect(FakePage(documents))
        self.assertEqual(caught.exception.code, "DETAILS_UNAVAILABLE")


class RefreshPostTests(unittest.TestCase):
    """Reopen the permalink of a known seed post."""

    URL = "https://www.facebook.com/baodientu/posts/2132050164207828/"

    def refresh(self, post_id: str, seed: str = "baodientu", document: str = "post_permalink.html") -> dict:
        """Reopen one post of a fixture page."""

        post = RefreshPost(post_id, self.URL, seed, "2026-11-25T00:00:00Z", "2026-11-25T02:00:00Z", 100)
        return refresh_post(FakePage({self.URL: (200, fixture(document))}), post, FAST, poll_deadline=Deadline.after(60), sampler=first_only)

    def test_new_observation_stays_attributed_to_its_seed(self) -> None:
        """The event carries the same post and seed with freshly read counters."""

        event = self.refresh("2132050164207828")
        self.assertEqual((event["external_id"], event["discovery"]["target"], event["discovery"]["query"]), ("2132050164207828", "baodientu", None))
        self.assertEqual(event["source_specific"]["facebook"]["surface"], "permalink")
        self.assertIsNotNone(event["metrics"]["likes"])

    def test_group_posters_stay_pseudonymous(self) -> None:
        """A Group post never exposes its poster's name."""

        event = self.refresh("2606503123163269", seed="groups/1179298712550391", document="group_permalink.html")
        self.assertIsNone(event["author"]["display_name"])
        self.assertTrue(event["author"]["external_id"].startswith("anon:"))

    def test_another_post_on_the_page_is_refused(self) -> None:
        """Counters of a different post are never attributed to the requested one."""

        with self.assertRaises(TargetUnavailableError) as caught:
            self.refresh("999")
        self.assertEqual(caught.exception.code, "POST_MISMATCH")


class HelperTests(unittest.TestCase):
    """Small collector helpers."""

    def test_select_story_prefers_the_url_post_id(self) -> None:
        """A matching post ID wins over size; pfbid links fall back to the richest story."""

        small = {"post_id": "1"}
        large = {"post_id": "2", "padding": "x" * 50}
        self.assertIs(select_story([large, small], Permalink("u", "k", "1")), small)
        self.assertIs(select_story([small, large], Permalink("u", "k", None)), large)
        self.assertIsNone(select_story([], Permalink("u", "k", None)))

    def test_drain_while_a_body_downloads_does_not_lose_it(self) -> None:
        """The collector drains while a body is being read; the body is returned by the next drain."""

        capture = TimelineCapture()
        response = FakeResponse("https://www.facebook.com/api/graphql/", "")

        def slow_body() -> bytes:
            """Drain in the middle of the read, as the scroll loop does."""

            self.assertEqual((capture.drain(), capture.pending), ([], 1))
            return b'{"a": 1}'

        response.body = slow_body
        capture.observe(response)
        self.assertEqual((capture.drain(), capture.pending), ([{"a": 1}], 0))

    def test_capture_keeps_only_successful_timeline_responses(self) -> None:
        """Other GraphQL operations, failed responses and non-GraphQL URLs are ignored."""

        capture = TimelineCapture()
        capture.observe(FakeResponse("https://www.facebook.com/api/graphql/", '{"a": 1}'))
        capture.observe(FakeResponse("https://www.facebook.com/api/graphql/", '{"b": 1}', name="CometLoggedOutQrCodeLoginComponentMutation"))
        capture.observe(FakeResponse("https://www.facebook.com/api/graphql/", '{"c": 1}', status=500))
        capture.observe(FakeResponse("https://www.facebook.com/ajax/x", '{"d": 1}'))
        self.assertEqual(capture.drain(), [{"a": 1}])
        self.assertEqual(capture.drain(), [])


def _replace(settings: ScraperSettings, **changes: object) -> ScraperSettings:
    """Return a copy of frozen settings with changes."""

    from dataclasses import replace

    return replace(settings, **changes)


if __name__ == "__main__":
    unittest.main()


class OldPostStopTests(unittest.TestCase):
    """A run of posts older than the cutoff ends the scroll (scraper speed-up, 05/12/2026)."""

    def test_emitter_counts_consecutive_old_posts_and_resets_on_a_new_one(self) -> None:
        """Only an unbroken run of old posts counts; a kept post resets it."""

        from datetime import datetime, timedelta, timezone

        from facebook_scraper.collector import _Emitter

        now = datetime.now(timezone.utc)
        emitter = _Emitter("thanhnien", now - timedelta(hours=24), None, Deadline.after(10))

        def post(key: str, hours: int) -> dict:
            """Return a minimal valid post published `hours` ago."""
            events = self.events_from_fixture()
            return {**events[0], "external_id": key,
                    "published_at": (now - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")}

        for index in range(3):
            emitter.emit(lambda index=index: post(f"old-{index}", 48))
        self.assertEqual(emitter.old_streak, 3)
        self.assertTrue(emitter.emit(lambda: post("new", 1)))
        self.assertEqual(emitter.old_streak, 0)

    def events_from_fixture(self) -> list:
        """Return events of the Page fixture (published long ago, so any recent cutoff drops them)."""

        return collect_page(FakePage(page_documents()), "thanhnien", FAST, poll_deadline=Deadline.after(60), sampler=first_only)

    def test_scroll_stops_once_the_feed_is_past_the_window(self) -> None:
        """`_scroll` returns OLDER_THAN_CUTOFF before scrolling further when the predicate says so."""

        from facebook_scraper.collector import _scroll

        page = FakePage(page_documents())
        reason = _scroll(page, FAST, Deadline.after(10), first_only, TimelineCapture(), lambda objects: 0,
                         lambda: False, None, lambda: True)
        self.assertEqual(reason, "OLDER_THAN_CUTOFF")
        self.assertEqual(page.scrolls, 0)
