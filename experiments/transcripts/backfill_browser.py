"""Read TikTok detail HTML in an exclusively owned visible or headless browser profile."""

from dataclasses import replace
import os
import time
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError

from scraper_shared.transcripts.models import TextClient, TranscriptError, TranscriptSettings
from tiktok_scraper.browser import PersistentBrowserRuntime, check_page_access, navigate
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import BrowserError
from tiktok_scraper.parser import video_reference
from tiktok_scraper.timeouts import Deadline


def block_media(route) -> None:
    """Reject audio/video requests before download while leaving human challenge images usable."""

    path = urlsplit(route.request.url).path.lower()
    if route.request.resource_type == 'media' or path.endswith(('.mp4', '.webm', '.m3u8', '.m4s', '.mp3', '.m4a', '.ts')):
        route.abort()
    else:
        route.continue_()


def browser_configuration(settings: ScraperSettings) -> dict:
    """Fingerprint only browser acquisition policy, never profile content or session secrets."""

    mode = 'tiktok_headless_browser_v1' if settings.headless else 'tiktok_visible_browser_v1'
    return {'mode': mode, 'browser_timeout_seconds': settings.browser_timeout_seconds,
            'challenge_wait_seconds': settings.challenge_wait_seconds, 'headless': settings.headless,
            'disable_gpu': settings.disable_gpu}


def browser_transcript_settings(settings: TranscriptSettings, browser: ScraperSettings) -> TranscriptSettings:
    """Budget browser IO and visible human verification; headless challenges fail immediately."""

    if not browser.headless and browser.challenge_wait_seconds <= 0:
        raise ValueError('Visible TikTok browser backfill requires a positive CHALLENGE_WAIT_SECONDS')
    human_wait = 0 if browser.headless else browser.challenge_wait_seconds
    return replace(settings, timeout_seconds=settings.timeout_seconds + human_wait
                   + browser.browser_timeout_seconds)


def page_batch_size_from_environment() -> int:
    """Read the renderer recycling interval once; invalid/nonpositive values raise safe ValueError."""

    name = 'TRANSCRIPT_BACKFILL_BROWSER_PAGE_BATCH_SIZE'
    try:
        value = int(os.getenv(name, '20'))
    except ValueError:
        raise ValueError(name + ' must be a positive integer') from None
    if value < 1:
        raise ValueError(name + ' must be a positive integer')
    return value


class BrowserDetailClient:
    """Use injected Playwright runtime for exact detail pages and bounded HTTP for subtitle text."""

    def __init__(self, runtime: PersistentBrowserRuntime, http: TextClient, browser: ScraperSettings,
                 settings: TranscriptSettings, *, page_batch_size: int = 20) -> None:
        """Bind existing browser/HTTP boundaries; construction performs no IO or browser launch."""

        self.runtime, self.http, self.settings = runtime, http, settings
        if type(page_batch_size) is not int or page_batch_size < 1:
            raise ValueError('page_batch_size must be a positive integer')
        self.page_batch_size = page_batch_size
        self._page_attempts = 0
        self._routed_context = None
        # Recovery pacing belongs to collection; this experiment only waits for explicit human verification.
        self.browser = replace(browser, pacing_enabled=False)

    def fetch(self, url: str, deadline: float, *, captions: bool = False,
              expected_format: str | None = None, post_body: dict | None = None) -> str:
        """Return bounded detail HTML or caption text; invalid URLs/access/budgets raise safe errors."""

        if captions:
            return self.http.fetch(url, deadline, captions=True, expected_format=expected_format, post_body=post_body)
        reference = video_reference(url)
        if reference is None or post_body is not None:
            raise TranscriptError('INVALID_VIDEO_URL')
        budget = Deadline(deadline)

        def read_detail(page) -> str:
            """Navigate one exact video with media blocked and allow bounded manual CAPTCHA recovery."""

            if self._page_attempts >= self.page_batch_size:
                # Release accumulated renderer memory without touching cookies/profile or a pending CAPTCHA.
                check_page_access(page, self.browser, budget)
                page = self.runtime.replace_page(page, budget)
                self._page_attempts = 0
            self._page_attempts += 1
            if self._routed_context is not page.context:
                page.context.route('**/*', block_media)
                self._routed_context = page.context
            navigate(page, url, self.browser, budget)
            check_page_access(page, self.browser, budget)
            # Metadata may hydrate just after DOMContentLoaded; wait without reloading the video.
            until = min(deadline, time.monotonic() + self.browser.browser_timeout_seconds)
            while True:
                budget.remaining()
                check_page_access(page, self.browser, budget)
                html = page.content()
                if len(html.encode('utf-8')) > self.settings.max_page_bytes:
                    raise TranscriptError('RESOURCE_TOO_LARGE')
                if '__UNIVERSAL_DATA_FOR_REHYDRATION__' in html:
                    if video_reference(page.url) != reference:
                        raise TranscriptError('VIDEO_ID_MISMATCH')
                    return html
                if time.monotonic() >= until:
                    raise TranscriptError('METADATA_UNAVAILABLE')
                budget.wait(page, min(0.5, budget.remaining()))

        try:
            return self.runtime.run(budget, read_detail)
        except BrowserError as error:
            code = {'CHALLENGE_REQUIRED': 'CHALLENGE', 'AUTH_REQUIRED': 'LOGIN_REQUIRED',
                    'ACCESS_DENIED_HTTP_403': 'ACCESS_DENIED', 'ACCESS_DENIED_HTTP_RESPONSE_FAILURE': 'ACCESS_DENIED',
                    'POLL_TIMEOUT': 'TIMEOUT', 'TARGET_TIMEOUT': 'TIMEOUT'}.get(error.code, error.code)
            raise TranscriptError(code) from None
        except PlaywrightError:
            raise TranscriptError('BROWSER_FAILED') from None
