"""Collect one Facebook seed (Page or public Group) or one keyword as raw events, keeping partial results on failure."""

import logging
import random
from dataclasses import replace
from typing import Callable
from urllib.parse import quote

from patchright.sync_api import Page, Response
from scraper_shared.diagnostics import failure_scope, log_failure
from scraper_shared.logging import log_event
from scraper_shared.recency import is_older, published_cutoff
from scraper_shared.validation import validate_raw_post
from trend_contracts import RawPostEvent, Source

from facebook_scraper.browser import (
    PageState,
    PlaywrightError,
    check_access,
    dismiss_login_prompt,
    navigate,
)
from facebook_scraper.config import ScraperSettings
from facebook_scraper.errors import (
    BrowserError,
    RateLimitedError,
    TargetUnavailableError,
)
from facebook_scraper.parser import (
    extract_ssr_json,
    find_stories,
    is_facebook_url,
    parse_graphql_body,
    story_event,
    utc_now,
    video_page_story,
)
from facebook_scraper.refresh import RefreshPost
from facebook_scraper.search import (
    Permalink,
    is_blocked,
    is_search_url,
    normalize_permalink,
    permalinks_from_hrefs,
    search_url,
)
from facebook_scraper.timeouts import Deadline

DelaySampler = Callable[[float, float], float]
EventSink = Callable[[RawPostEvent, float], None]
LOGGER_NAME = "scraper.facebook"
# GraphQL operations that page a Page's timeline or a search; other operations (ads, chat, QR login) are ignored.
TIMELINE_OPERATION = "Timeline"
SEARCH_OPERATION = "SearchCometResults"
# A Group feed pages through `GroupsCometFeedRegularStoriesPaginationQuery`.
GROUP_FEED_OPERATION = "GroupsCometFeed"
GROUP_PREFIX = "groups/"
# Without it a Group opens on "most relevant", which mixes old popular posts into the feed.
GROUP_SORTING = "?sorting_setting=CHRONOLOGICAL"


def is_group(seed: str) -> bool:
    """Tell whether a normalized seed is a public Group (`groups/<id>`) rather than a Page.

    @param seed: Normalized seed key.
    @returns: True for a Group.
    """

    return seed.startswith(GROUP_PREFIX)


def seed_url(seed: str) -> str:
    """Return the URL that opens a seed's newest posts.

    @param seed: Normalized Page name or `groups/<id>`.
    @returns: Page URL, or the Group URL sorted newest first.
    """

    return f"https://www.facebook.com/{seed}/{GROUP_SORTING}" if is_group(seed) else f"https://www.facebook.com/{seed}"


def random_between(minimum: float, maximum: float) -> float:
    """Return a process-local random value inside the inclusive interval (pacing jitter, not security)."""

    return random.uniform(minimum, maximum)  # noqa: S311


def _jitter(page: Page, budget: Deadline, minimum: float, maximum: float, sampler: DelaySampler) -> None:
    """Wait a sampled interval inside the remaining budget."""

    if maximum:
        budget.wait(page, sampler(minimum, maximum))


class TimelineCapture:
    """Buffer GraphQL bodies of one operation family observed by a page until the collector drains them."""

    def __init__(self, operation: str = TIMELINE_OPERATION) -> None:
        """Start with no buffered bodies.

        @param operation: Substring of the ``x-fb-friendly-name`` header to keep.
        """

        self.operation = operation
        self.bodies: list[str] = []
        self.responses = 0
        self.lost = 0
        self.pending = 0

    def observe(self, response: Response) -> None:
        """Keep the body of a successful timeline GraphQL response; ignore everything else.

        @param response: Browser response event.
        """

        if "/api/graphql" not in response.url:
            return
        name = response.request.headers.get("x-fb-friendly-name") or ""
        if self.operation not in name or response.status != 200:
            return
        self.responses += 1
        self.pending += 1
        try:
            # Reading yields to the collector, which may drain meanwhile and replace ``self.bodies``. The list
            # must therefore be looked up only after the read, or the body lands in the drained list.
            body = response.body().decode("utf-8", "replace")
            self.bodies.append(body)
        except PlaywrightError:
            # A body evicted before it is read cannot be recovered; the next scroll refetches more.
            self.lost += 1
        finally:
            self.pending -= 1

    def settle(self, page: Page, budget: Deadline) -> list[object]:
        """Wait briefly for bodies still downloading, then drain; sends no request.

        @param page: Page that received the responses.
        @param budget: Active deadline.
        @returns: Decoded GraphQL objects.
        """

        for _ in range(SETTLE_CHECKS):
            if not self.pending:
                break
            budget.wait(page, SETTLE_SECONDS)
        return self.drain()

    def drain(self) -> list[object]:
        """Return and clear the decoded objects of the buffered bodies.

        @returns: Decoded GraphQL objects.
        """

        bodies, self.bodies = self.bodies, []
        return [item for body in bodies for item in parse_graphql_body(body)]


# Longest wait for response bodies still downloading when the scroll stops: 20 checks of 0.1 s.
SETTLE_CHECKS = 20
SETTLE_SECONDS = 0.1
# Consecutive posts older than the cutoff after which a Page or Group feed is past the window.
OLD_POST_STREAK = 5


class _Emitter:
    """Validate, age-filter, deduplicate and forward events of one target."""

    def __init__(self, target: str, cutoff, on_event: EventSink | None, budget: Deadline, poll_id: str | None = None) -> None:
        """Bind the target's identity, recency cutoff, sink and poll for log correlation."""

        self.poll_id = poll_id
        self.target = target
        self.cutoff = cutoff
        self.on_event = on_event
        self.budget = budget
        self.events: dict[str, RawPostEvent] = {}
        self.skipped_old: set[str] = set()
        self.old_streak = 0
        self.invalid = 0

    def emit(self, build: Callable[[], RawPostEvent]) -> bool:
        """Build one event, returning True when it is new and kept.

        @param build: Zero-argument event factory (raises ValueError on unusable data).
        @returns: Whether a new event was forwarded.
        """

        try:
            event = build()
            validate_raw_post(event)
        except (ValueError, TypeError, KeyError) as failure:
            log_failure(failure, source="facebook", stage="parse", poll_id=self.poll_id, target_id=self.target, error_code="INVALID_POST_DATA")
            self.invalid += 1
            log_event(logging.getLogger(LOGGER_NAME), logging.WARNING, "post_failed", source=Source.FACEBOOK,
                      poll_id=self.poll_id, target_id=self.target, error_code="INVALID_POST_DATA")
            return False
        key = event["external_id"]
        if key in self.events or key in self.skipped_old:
            return False
        if is_older(event.get("published_at"), self.cutoff):
            self.skipped_old.add(key)
            self.old_streak += 1
            return False
        self.old_streak = 0
        self.events[key] = event
        if self.on_event is not None:
            self.on_event(event, self.budget.expires_at)
        return True


def _guard(emitter: _Emitter, budget: Deadline, operation: Callable[[], None]) -> list[RawPostEvent]:
    """Run a collection body, attaching partial events to any browser failure."""

    try:
        operation()
    except BrowserError as error:
        error.events = list(emitter.events.values())
        raise
    except PlaywrightError as failure:
        log_failure(failure, source="facebook", stage="collection", poll_id=emitter.poll_id, target_id=emitter.target)
        try:
            budget.remaining()
        except BrowserError as error:
            error.events = list(emitter.events.values())
            raise error from None
        error = BrowserError("Facebook collection browser operation failed")
        error.events = list(emitter.events.values())
        raise error from None
    return list(emitter.events.values())


def _clear_overlay(page: Page, settings: ScraperSettings) -> None:
    """Dismiss the dimming overlay a signed-in page opens over its feed (it stops the feed from loading)."""

    if settings.auth_mode == "session":
        page.keyboard.press("Escape")


def _scroll(page: Page, settings: ScraperSettings, budget: Deadline, sampler: DelaySampler, capture: TimelineCapture,
            emit: Callable[[list[object]], int], full: Callable[[], bool], on_batch: Callable[[], None] | None,
            past_window: Callable[[], bool] = lambda: False) -> str:
    """Scroll a feed, emitting captured stories, until a stop condition.

    @param emit: Emits decoded objects and returns how many new posts were kept.
    @param full: Tells whether the target limit is reached.
    @param past_window: Tells whether the feed already went past the age cutoff.
    @returns: Stop reason: LIMIT, OLDER_THAN_CUTOFF, LOGIN_WALL, NO_PROGRESS or MAX_SCROLLS.
    @raises BrowserError: When the page becomes blocked (see ``check_access``).
    """

    idle = 0
    for _ in range(settings.max_scrolls):
        if full():
            return "LIMIT"
        if past_window():
            return "OLDER_THAN_CUTOFF"
        page.mouse.move(640, 600)
        page.mouse.wheel(0, round(sampler(settings.scroll_delta_min, settings.scroll_delta_max)))
        _jitter(page, budget, settings.scroll_wait_min_seconds, settings.scroll_wait_max_seconds, sampler)
        added = emit(capture.drain())
        if on_batch is not None:
            on_batch()
        if check_access(page, settings, budget=budget) is PageState.WALLED:
            return "LOGIN_WALL"
        idle = 0 if added else idle + 1
        if idle >= settings.no_progress_checks:
            return "NO_PROGRESS"
    return "LIMIT" if full() else "MAX_SCROLLS"


def collect_page(
    page: Page, seed: str, settings: ScraperSettings, *, poll_deadline: Deadline,
    sampler: DelaySampler = random_between, on_event: EventSink | None = None,
    on_batch: Callable[[], None] | None = None, poll_id: str | None = None,
) -> list[RawPostEvent]:
    """Collect the newest posts of one public Page or public Group.

    Posts come from the server-rendered JSON and the timeline (Page) or group feed (Group) GraphQL
    responses triggered by scrolling. A Group opens sorted newest first, and its posters are people,
    so their identity is pseudonymized like keyword results. Collection stops at the seed limit, at Facebook's non-dismissable login wall (logged
    out only; signed in there is no wall), after
    ``no_progress_checks`` scrolls without a new post, or at ``max_scrolls``. Posts older than
    ``max_age_hours`` (pinned posts) are dropped.

    @param page: Runtime-owned page.
    @param seed: Normalized Page name or `groups/<id>`.
    @param settings: Limits, pacing and budgets.
    @param poll_deadline: Poll deadline; the earlier of it and the seed budget applies.
    @param sampler: Jitter source (injectable for tests).
    @param on_event: Streaming sink for kept events.
    @param on_batch: Called after each scroll so the service can flush a batch.
    @param poll_id: Poll identity attached to log lines.
    @returns: Kept events.
    @raises BrowserError: Subclasses carry partial events in ``events``.
    """

    with failure_scope("facebook", "collection", poll_id=poll_id, target_id=seed, page=page, timeout_seconds=settings.seed_timeout_seconds):
        budget = poll_deadline.target(settings.seed_timeout_seconds)
        emitter = _Emitter(seed, published_cutoff(settings.max_age_hours), on_event, budget, poll_id)
        group = is_group(seed)
        capture = TimelineCapture(GROUP_FEED_OPERATION if group else TIMELINE_OPERATION)
        logger = logging.getLogger(LOGGER_NAME)
        url = seed_url(seed)

        def emit_stories(objects: list[object]) -> int:
            """Emit the stories of decoded objects and return how many were new."""

            added = 0
            for story in find_stories(objects):
                if len(emitter.events) >= settings.seed_limit:
                    break
                rank = len(emitter.events) + 1
                added += emitter.emit(lambda story=story, rank=rank: story_event(
                    story, utc_now(), rank, salt=settings.author_hash_salt, seed=seed,
                    surface="group_feed" if group else None, public_author=not group))
            return added

        def run() -> None:
            """Open the Page, then scroll until a stop condition."""

            status = navigate(page, url, settings, budget, is_facebook_url)
            if status == 429:
                raise RateLimitedError("Facebook rate limited this IP", code="FACEBOOK_THROTTLED")
            if status in {403, 404, 410}:
                raise TargetUnavailableError("Facebook did not serve the Group" if group else "Facebook did not serve the Page",
                                             code=f"HTTP_{status}")
            _jitter(page, budget, settings.initial_wait_min_seconds, settings.initial_wait_max_seconds, sampler)
            state = check_access(page, settings, budget=budget)
            _clear_overlay(page, settings)
            emit_stories(extract_ssr_json(page.content()))
            emit_stories(capture.drain())
            if state is PageState.LOGIN_PROMPT:
                dismiss_login_prompt(page, budget)
            # A feed is newest first apart from pinned posts at its top, so a run of old posts means the
            # feed is past the window; scrolling further only finds older posts.
            stop_reason = _scroll(page, settings, budget, sampler, capture, emit_stories,
                                  lambda: len(emitter.events) >= settings.seed_limit, on_batch,
                                  lambda: emitter.cutoff is not None and emitter.old_streak >= OLD_POST_STREAK)
            # The last response often arrives together with the wall, after the loop's last drain.
            emit_stories(capture.settle(page, budget))
            if unread := capture.lost + capture.pending:
                log_event(logger, logging.WARNING, "response_bodies_lost", source=Source.FACEBOOK, poll_id=poll_id, target_id=seed,
                          item_count=unread)
            # error_code carries the stop reason; the shared formatter only emits allowlisted fields.
            logger.info("page_collection_stopped", extra={
                "source": Source.FACEBOOK, "poll_id": poll_id, "target_id": seed, "item_count": len(emitter.events),
                "error_code": stop_reason, "response_count": capture.responses})
            if emitter.skipped_old:
                log_event(logger, logging.INFO, "old_posts_skipped", source=Source.FACEBOOK, poll_id=poll_id, target_id=seed, item_count=len(emitter.skipped_old))
            if not emitter.events and not emitter.skipped_old:
                # A private Group also ends here: its feed is hidden from accounts that have not joined.
                raise TargetUnavailableError("Facebook exposed no parseable Group posts" if group else "Facebook exposed no parseable Page posts",
                                             code="NO_POSTS_OBSERVED")

        page.on("response", capture.observe)
        try:
            return _guard(emitter, budget, run)
        finally:
            page.remove_listener("response", capture.observe)


def _result_hrefs(page: Page) -> list[str]:
    """Return the hrefs of DuckDuckGo's result title anchors."""

    return page.eval_on_selector_all("a.result__a", "anchors => anchors.map(a => a.href)")


def _search(page: Page, query: str, settings: ScraperSettings, budget: Deadline, sampler: DelaySampler) -> list[Permalink]:
    """Run the DuckDuckGo query over up to ``search_pages`` result pages.

    @returns: Discovered permalinks in result order.
    @raises RateLimitedError: When DuckDuckGo blocks or rate limits the session.
    @raises TargetUnavailableError: When the result page has an unrecognized layout.
    """

    status = navigate(page, search_url(query, settings.search_freshness, settings.search_region), settings, budget, is_search_url)
    if status in {202, 403, 429}:
        raise RateLimitedError("DuckDuckGo refused the search", code="SEARCH_BLOCKED")
    hrefs: list[str] = []
    for index in range(settings.search_pages):
        html = page.content()
        if is_blocked(html):
            raise RateLimitedError("DuckDuckGo answered with a bot challenge", code="SEARCH_BLOCKED")
        found = _result_hrefs(page)
        if not found:
            if index == 0 and 'class="no-results"' not in html and "No results." not in html:
                raise TargetUnavailableError("DuckDuckGo result layout was not recognized", code="SEARCH_RESULTS_UNRECOGNIZED")
            break
        hrefs.extend(found)
        next_button = page.locator('input[type="submit"][value="Next"]')
        if index + 1 >= settings.search_pages or not next_button.count():
            break
        _jitter(page, budget, settings.permalink_delay_min_seconds, settings.permalink_delay_max_seconds, sampler)
        with page.expect_navigation(wait_until="domcontentloaded", timeout=budget.timeout(settings.browser_timeout_seconds) * 1000):
            next_button.first.click()
        if not is_search_url(page.url):
            raise BrowserError("Search pagination left DuckDuckGo", code="UNEXPECTED_ORIGIN")
    return permalinks_from_hrefs(hrefs)


def select_story(stories: list[dict], permalink: Permalink) -> dict | None:
    """Pick the permalink's own story among the stories of its page.

    @param stories: Top-level stories of the permalink page.
    @param permalink: The opened permalink.
    @returns: The story whose ``post_id`` matches the URL, else the richest story, else None.
    """

    if permalink.post_id is not None:
        for story in stories:
            if story["post_id"] == permalink.post_id:
                return story
    if not stories:
        return None
    # pfbid and video URLs carry no post_id; the permalink's own story is the largest node on the page.
    return max(stories, key=lambda story: len(str(story)))


def _open_permalink(page: Page, permalink: Permalink, settings: ScraperSettings, budget: Deadline, sampler: DelaySampler) -> dict:
    """Open one permalink and return its post.

    @param page: Runtime-owned page.
    @param permalink: Post to open.
    @param settings: Pacing and browser timeout.
    @param budget: Active deadline.
    @param sampler: Jitter source.
    @returns: The post's Story node.
    @raises RateLimitedError: When Facebook throttles this IP.
    @raises TargetUnavailableError: When the post is not public, not served or not readable.
    """

    status = navigate(page, permalink.url, settings, budget, is_facebook_url)
    if status == 429:
        raise RateLimitedError("Facebook rate limited this IP", code="FACEBOOK_THROTTLED")
    if status is not None and status >= 400:
        raise TargetUnavailableError("Facebook did not serve the permalink", code=f"HTTP_{status}")
    _jitter(page, budget, settings.initial_wait_min_seconds, settings.initial_wait_max_seconds, sampler)
    check_access(page, settings, budget=budget)
    objects = extract_ssr_json(page.content())
    # Watch pages carry the post in the video's creation_story, not as a top-level Story.
    story = video_page_story(objects, permalink.key.removeprefix("video:")) if permalink.key.startswith("video:") else None
    story = story or select_story(find_stories(objects), permalink)
    if story is None:
        raise TargetUnavailableError("Permalink page exposed no post data", code="POST_DATA_UNAVAILABLE")
    return story


def refresh_post(page: Page, post: RefreshPost, settings: ScraperSettings, *, poll_deadline: Deadline,
                 sampler: DelaySampler = random_between) -> RawPostEvent:
    """Open the permalink of a known seed post and observe its counters again.

    @param page: Runtime-owned page.
    @param post: Post chosen by the refresh ledger.
    @param settings: Pacing, budgets and the author salt.
    @param poll_deadline: Poll deadline; the earlier of it and the seed budget applies.
    @param sampler: Jitter source (injectable for tests).
    @returns: A new observation of the same post, attributed to its seed.
    @raises BrowserError: As ``_open_permalink``; ``POST_MISMATCH`` when the page shows another post.
    """

    with failure_scope("facebook", "collection", target_id=post.seed, page=page, timeout_seconds=settings.seed_timeout_seconds):
        budget = poll_deadline.target(settings.seed_timeout_seconds)
        permalink = normalize_permalink(post.url)
        if permalink is None:
            raise TargetUnavailableError("Stored URL is not a post permalink", code="POST_MISMATCH")
        story = _open_permalink(page, replace(permalink, post_id=permalink.post_id or post.external_id), settings, budget, sampler)
        if story["post_id"] != post.external_id:
            raise TargetUnavailableError("The permalink shows a different post", code="POST_MISMATCH")
        event = story_event(story, utc_now(), 1, salt=settings.author_hash_salt, seed=post.seed, fallback_url=post.url,
                            surface="permalink", public_author=not is_group(post.seed))
        validate_raw_post(event)
        return event


def collect_keyword(
    page: Page, query: str, settings: ScraperSettings, *, poll_deadline: Deadline,
    sampler: DelaySampler = random_between, on_event: EventSink | None = None,
    on_batch: Callable[[], None] | None = None, poll_id: str | None = None,
) -> list[RawPostEvent]:
    """Collect public posts for one keyword.

    Signed in (``auth_mode=session``, ``keyword_search`` auto or facebook) the scraper scrolls
    Facebook's own posts search. That search is ranked by relevance with no recency switch, so its
    posts older than ``max_age_hours`` are dropped. Otherwise, or when ``auto`` finds nothing on Facebook, it
    discovers permalinks through DuckDuckGo and opens each one. Keyword results are kept regardless
    of age; the search recency filter bounds them instead. A throttle page, a login redirect or a
    lost session stops the keyword (and the poll) immediately.

    @param page: Runtime-owned page.
    @param query: Normalized search phrase.
    @param settings: Limits, pacing, search freshness and budgets.
    @param poll_deadline: Poll deadline; the earlier of it and the keyword budget applies.
    @param sampler: Jitter source (injectable for tests).
    @param on_event: Streaming sink for kept events.
    @param on_batch: Called after each permalink so the service can flush a batch.
    @param poll_id: Poll identity attached to log lines.
    @returns: Kept events.
    @raises BrowserError: Subclasses carry partial events in ``events``.
    """

    with failure_scope("facebook", "collection", poll_id=poll_id, target_id=f"keyword:{query}", page=page, timeout_seconds=settings.keyword_timeout_seconds):
        budget = poll_deadline.target(settings.keyword_timeout_seconds)
        target = f"keyword:{query}"
        use_facebook = settings.keyword_search == "facebook" or (settings.keyword_search == "auto" and settings.auth_mode == "session")
        emitter = _Emitter(target, published_cutoff(settings.max_age_hours) if use_facebook else None, on_event, budget, poll_id)
        logger = logging.getLogger(LOGGER_NAME)

        def facebook_search() -> int:
            """Scroll Facebook's recent-posts search and return how many posts were kept."""

            capture = TimelineCapture(SEARCH_OPERATION)

            def emit_stories(objects: list[object]) -> int:
                """Emit search stories in result order."""

                added = 0
                for story in find_stories(objects):
                    if len(emitter.events) >= settings.keyword_limit:
                        break
                    rank = len(emitter.events) + 1
                    added += emitter.emit(lambda story=story, rank=rank: story_event(
                        story, utc_now(), rank, salt=settings.author_hash_salt, query=query, surface="facebook_search"))
                return added

            page.on("response", capture.observe)
            try:
                url = f"https://www.facebook.com/search/posts/?q={quote(query)}"
                status = navigate(page, url, settings, budget, is_facebook_url)
                if status == 429:
                    raise RateLimitedError("Facebook rate limited this IP", code="FACEBOOK_THROTTLED")
                if status is not None and status >= 400:
                    raise TargetUnavailableError("Facebook search was not served", code=f"SEARCH_HTTP_{status}")
                _jitter(page, budget, settings.initial_wait_min_seconds, settings.initial_wait_max_seconds, sampler)
                check_access(page, settings, budget=budget)
                _clear_overlay(page, settings)
                emit_stories(extract_ssr_json(page.content()))
                emit_stories(capture.drain())
                stop_reason = _scroll(page, settings, budget, sampler, capture, emit_stories,
                                      lambda: len(emitter.events) >= settings.keyword_limit, on_batch)
                emit_stories(capture.settle(page, budget))
            finally:
                page.remove_listener("response", capture.observe)
            logger.info("facebook_search_stopped", extra={
                "source": Source.FACEBOOK, "poll_id": poll_id, "target_id": target, "item_count": len(emitter.events),
                "error_code": stop_reason, "response_count": capture.responses})
            return len(emitter.events)

        def run() -> None:
            """Search Facebook when signed in; otherwise (or on an empty auto search) use DuckDuckGo permalinks."""

            if use_facebook:
                if facebook_search() or settings.keyword_search == "facebook":
                    return
                log_event(logger, logging.INFO, "search_fallback_duckduckgo", source=Source.FACEBOOK, poll_id=poll_id, target_id=target)
            permalinks = _search(page, query, settings, budget, sampler)[:settings.keyword_limit]
            log_event(logger, logging.INFO, "search_completed", source=Source.FACEBOOK, poll_id=poll_id, target_id=target, item_count=len(permalinks))
            failures = 0
            for rank, permalink in enumerate(permalinks, 1):
                _jitter(page, budget, settings.permalink_delay_min_seconds, settings.permalink_delay_max_seconds, sampler)
                try:
                    story = _open_permalink(page, permalink, settings, budget, sampler)
                except TargetUnavailableError as error:
                    if error.code == "PAGE_NOT_SERVED":
                        # Possibly a block: open nothing more here and let the service check with another target.
                        raise
                    failures += 1
                    log_event(logger, logging.WARNING, "permalink_failed", source=Source.FACEBOOK, poll_id=poll_id, target_id=target,
                              error_code=error.code)
                    continue
                emitter.emit(lambda story=story, rank=rank, permalink=permalink: story_event(
                    story, utc_now(), rank, salt=settings.author_hash_salt, query=query, fallback_url=permalink.url))
                if on_batch is not None:
                    on_batch()
            logger.info("keyword_collection_stopped", extra={
                "source": Source.FACEBOOK, "poll_id": poll_id, "target_id": target, "item_count": len(emitter.events),
                "response_count": len(permalinks), "error_code": f"FAILED_{failures + emitter.invalid}" if failures + emitter.invalid else None})
            if permalinks and not emitter.events:
                raise TargetUnavailableError("No discovered permalink yielded a post", code="DETAILS_UNAVAILABLE")

        return _guard(emitter, budget, run)
