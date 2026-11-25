"""Collect one Facebook seed Page or one keyword as raw events, keeping partial results on failure."""

import logging
import random
from typing import Callable

from patchright.sync_api import Page, Response
from scraper_shared.logging import log_event
from scraper_shared.recency import is_older, published_cutoff
from scraper_shared.validation import validate_raw_post
from trend_contracts import RawPostEvent, Source

from facebook_scraper.browser import (
    PageState,
    PlaywrightError,
    classify,
    dismiss_login_prompt,
    navigate,
    raise_for_state,
    snapshot,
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
from facebook_scraper.search import (
    Permalink,
    is_blocked,
    is_search_url,
    permalinks_from_hrefs,
    search_url,
)
from facebook_scraper.timeouts import Deadline

DelaySampler = Callable[[float, float], float]
EventSink = Callable[[RawPostEvent, float], None]
LOGGER_NAME = "scraper.facebook"
# GraphQL operations that page a Page's timeline; other operations (ads, chat, QR login) are ignored.
TIMELINE_OPERATION = "Timeline"


def random_between(minimum: float, maximum: float) -> float:
    """Return a process-local random value inside the inclusive interval (pacing jitter, not security)."""

    return random.uniform(minimum, maximum)  # noqa: S311


def _jitter(page: Page, budget: Deadline, minimum: float, maximum: float, sampler: DelaySampler) -> None:
    """Wait a sampled interval inside the remaining budget."""

    if maximum:
        budget.wait(page, sampler(minimum, maximum))


class TimelineCapture:
    """Buffer timeline GraphQL bodies observed by a page until the collector drains them."""

    def __init__(self) -> None:
        """Start with no buffered bodies."""

        self.bodies: list[str] = []
        self.responses = 0

    def observe(self, response: Response) -> None:
        """Keep the body of a successful timeline GraphQL response; ignore everything else.

        @param response: Browser response event.
        """

        if "/api/graphql" not in response.url:
            return
        name = response.request.headers.get("x-fb-friendly-name") or ""
        if TIMELINE_OPERATION not in name or response.status != 200:
            return
        self.responses += 1
        try:
            self.bodies.append(response.body().decode("utf-8", "replace"))
        except PlaywrightError:
            # A body evicted before it is read cannot be recovered; the next scroll refetches more.
            return

    def drain(self) -> list[object]:
        """Return and clear the decoded objects of the buffered bodies.

        @returns: Decoded GraphQL objects.
        """

        bodies, self.bodies = self.bodies, []
        return [item for body in bodies for item in parse_graphql_body(body)]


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
        self.invalid = 0

    def emit(self, build: Callable[[], RawPostEvent]) -> bool:
        """Build one event, returning True when it is new and kept.

        @param build: Zero-argument event factory (raises ValueError on unusable data).
        @returns: Whether a new event was forwarded.
        """

        try:
            event = build()
            validate_raw_post(event)
        except (ValueError, TypeError, KeyError):
            self.invalid += 1
            log_event(logging.getLogger(LOGGER_NAME), logging.WARNING, "post_failed", source=Source.FACEBOOK,
                      poll_id=self.poll_id, target_id=self.target, error_code="INVALID_POST_DATA")
            return False
        key = event["external_id"]
        if key in self.events or key in self.skipped_old:
            return False
        if is_older(event.get("published_at"), self.cutoff):
            self.skipped_old.add(key)
            return False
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
    except PlaywrightError:
        try:
            budget.remaining()
        except BrowserError as error:
            error.events = list(emitter.events.values())
            raise error from None
        error = BrowserError("Facebook collection browser operation failed")
        error.events = list(emitter.events.values())
        raise error from None
    return list(emitter.events.values())


def collect_page(
    page: Page, seed: str, settings: ScraperSettings, *, poll_deadline: Deadline,
    sampler: DelaySampler = random_between, on_event: EventSink | None = None,
    on_batch: Callable[[], None] | None = None, poll_id: str | None = None,
) -> list[RawPostEvent]:
    """Collect the newest posts of one public Page as a logged-out visitor.

    Posts come from the server-rendered JSON and the timeline GraphQL responses triggered by
    scrolling. Collection stops at the seed limit, at Facebook's non-dismissable login wall, after
    ``no_progress_checks`` scrolls without a new post, or at ``max_scrolls``. Posts older than
    ``max_age_hours`` (pinned posts) are dropped.

    @param page: Runtime-owned page.
    @param seed: Normalized Page name.
    @param settings: Limits, pacing and budgets.
    @param poll_deadline: Poll deadline; the earlier of it and the seed budget applies.
    @param sampler: Jitter source (injectable for tests).
    @param on_event: Streaming sink for kept events.
    @param on_batch: Called after each scroll so the service can flush a batch.
    @param poll_id: Poll identity attached to log lines.
    @returns: Kept events.
    @raises BrowserError: Subclasses carry partial events in ``events``.
    """

    budget = poll_deadline.target(settings.seed_timeout_seconds)
    emitter = _Emitter(seed, published_cutoff(settings.max_age_hours), on_event, budget, poll_id)
    capture = TimelineCapture()
    logger = logging.getLogger(LOGGER_NAME)
    url = f"https://www.facebook.com/{seed}"

    def emit_stories(objects: list[object]) -> int:
        """Emit the stories of decoded objects and return how many were new."""

        added = 0
        for story in find_stories(objects):
            if len(emitter.events) >= settings.seed_limit:
                break
            rank = len(emitter.events) + 1
            added += emitter.emit(lambda story=story, rank=rank: story_event(
                story, utc_now(), rank, salt=settings.author_hash_salt, seed=seed))
        return added

    def run() -> None:
        """Open the Page, then scroll until a stop condition."""

        status = navigate(page, url, settings, budget, is_facebook_url)
        if status == 429:
            raise RateLimitedError("Facebook rate limited this IP", code="FACEBOOK_HTTP_429")
        if status in {403, 404, 410}:
            raise TargetUnavailableError("Facebook did not serve the Page", code=f"HTTP_{status}")
        _jitter(page, budget, settings.initial_wait_min_seconds, settings.initial_wait_max_seconds, sampler)
        state = classify(snapshot(page))
        raise_for_state(state)
        emit_stories(extract_ssr_json(page.content()))
        emit_stories(capture.drain())
        if state is PageState.LOGIN_PROMPT:
            dismiss_login_prompt(page, budget)
        idle = 0
        stop_reason = "MAX_SCROLLS"
        for _ in range(settings.max_scrolls):
            if len(emitter.events) >= settings.seed_limit:
                stop_reason = "LIMIT"
                break
            page.mouse.move(640, 600)
            page.mouse.wheel(0, round(sampler(settings.scroll_delta_min, settings.scroll_delta_max)))
            _jitter(page, budget, settings.scroll_wait_min_seconds, settings.scroll_wait_max_seconds, sampler)
            added = emit_stories(capture.drain())
            if on_batch is not None:
                on_batch()
            state = classify(snapshot(page))
            raise_for_state(state)
            if state is PageState.WALLED:
                stop_reason = "LOGIN_WALL"
                break
            idle = 0 if added else idle + 1
            if idle >= settings.no_progress_checks:
                stop_reason = "NO_PROGRESS"
                break
        else:
            if len(emitter.events) >= settings.seed_limit:
                stop_reason = "LIMIT"
        # error_code carries the stop reason; the shared formatter only emits allowlisted fields.
        logger.info("page_collection_stopped", extra={
            "source": Source.FACEBOOK, "poll_id": poll_id, "target_id": seed, "item_count": len(emitter.events),
            "error_code": stop_reason, "response_count": capture.responses})
        if emitter.skipped_old:
            log_event(logger, logging.INFO, "old_posts_skipped", source=Source.FACEBOOK, poll_id=poll_id, target_id=seed, item_count=len(emitter.skipped_old))
        if not emitter.events and not emitter.skipped_old:
            raise TargetUnavailableError("Facebook exposed no parseable Page posts", code="NO_POSTS_OBSERVED")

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


def collect_keyword(
    page: Page, query: str, settings: ScraperSettings, *, poll_deadline: Deadline,
    sampler: DelaySampler = random_between, on_event: EventSink | None = None,
    on_batch: Callable[[], None] | None = None, poll_id: str | None = None,
) -> list[RawPostEvent]:
    """Collect public posts for one keyword: DuckDuckGo discovery, then logged-out permalinks.

    Keyword results are kept regardless of age; the search recency filter bounds them instead.
    A Facebook throttle page or login redirect stops the keyword (and the poll) immediately.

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

    budget = poll_deadline.target(settings.keyword_timeout_seconds)
    target = f"keyword:{query}"
    emitter = _Emitter(target, None, on_event, budget, poll_id)
    logger = logging.getLogger(LOGGER_NAME)

    def run() -> None:
        """Search, then open each discovered permalink with pacing."""

        permalinks = _search(page, query, settings, budget, sampler)[:settings.keyword_limit]
        log_event(logger, logging.INFO, "search_completed", source=Source.FACEBOOK, poll_id=poll_id, target_id=target, item_count=len(permalinks))
        failures = 0
        for rank, permalink in enumerate(permalinks, 1):
            _jitter(page, budget, settings.permalink_delay_min_seconds, settings.permalink_delay_max_seconds, sampler)
            try:
                status = navigate(page, permalink.url, settings, budget, is_facebook_url)
                if status == 429:
                    raise RateLimitedError("Facebook rate limited this IP", code="FACEBOOK_HTTP_429")
                if status is not None and status >= 400:
                    raise TargetUnavailableError("Facebook did not serve the permalink", code=f"HTTP_{status}")
                _jitter(page, budget, settings.initial_wait_min_seconds, settings.initial_wait_max_seconds, sampler)
                raise_for_state(classify(snapshot(page)))
                objects = extract_ssr_json(page.content())
                # Watch pages carry the post in the video's creation_story, not as a top-level Story.
                story = video_page_story(objects, permalink.key.removeprefix("video:")) if permalink.key.startswith("video:") else None
                story = story or select_story(find_stories(objects), permalink)
                if story is None:
                    raise TargetUnavailableError("Permalink page exposed no post data", code="POST_DATA_UNAVAILABLE")
            except TargetUnavailableError as error:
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
