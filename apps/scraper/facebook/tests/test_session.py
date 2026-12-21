"""Verify signed-in (session) collection: session checks, deep Page scroll and Facebook search."""

import logging
import os
import unittest
from dataclasses import replace
from unittest import mock

from facebook_scraper.browser import PageState, check_access
from facebook_scraper.collector import collect_keyword, collect_page
from facebook_scraper.config import load_settings
from facebook_scraper.errors import (
    AccountRestrictedError,
    AuthRequiredError,
    TargetUnavailableError,
)
from facebook_scraper.service import FacebookScraperService
from facebook_scraper.timeouts import Deadline
from test_collector import EMPTY_HTML, FAST, OPEN, PROMPT, FakePage, first_only, fixture
from test_service import LOGGER, FakePublisher, FakeRuntime
from trend_contracts import HealthStatus

SESSION = replace(FAST, auth_mode="session", keyword_search="auto", max_age_hours=0, max_scrolls=10, seed_limit=40)
SEARCH = "https://www.facebook.com/search/posts/?q=gi%C3%A1%20v%C3%A0ng"
DDG = "https://html.duckduckgo.com/html/?q=site%3Afacebook.com%20gi%C3%A1%20v%C3%A0ng&df=d&kl=vn-vi"
logging.getLogger("scraper.facebook").addHandler(logging.NullHandler())


class SessionPage(FakePage):
    """A fake page whose browser context holds (or lacks) a signed-in cookie and records key presses."""

    def __init__(self, *args, signed_in: bool = True, **kwargs) -> None:
        """Script the page and its cookie jar."""

        super().__init__(*args, **kwargs)
        cookies = [{"name": "c_user", "value": "100000000000009"}] if signed_in else [{"name": "datr", "value": "x"}]
        self.context = type("Context", (), {"cookies": lambda _self, url=None: cookies})()
        self.keys: list[str] = []
        self.keyboard = type("Keyboard", (), {"press": lambda _self, key: self.keys.append(key)})()


def lines(name: str, per_response: int = 5) -> list[str]:
    """Split a GraphQL fixture into response bodies of a few streamed lines each, like real pagination."""

    parts = [line for line in fixture(name).splitlines() if line.strip()]
    return ["\n".join(parts[index:index + per_response]) for index in range(0, len(parts), per_response)]


class SessionAccessTests(unittest.TestCase):
    """A signed-in profile must stay signed in; the scraper never logs in again."""

    def test_signed_in_page_passes_and_lost_sessions_stop(self) -> None:
        """OK with c_user; a missing cookie stops as SESSION_EXPIRED, while a soft prompt with c_user gates only the target."""

        self.assertIs(check_access(SessionPage({}), SESSION), PageState.OK)
        with self.assertRaises(AuthRequiredError) as caught:
            check_access(SessionPage({}, signed_in=False), SESSION)
        self.assertEqual(caught.exception.code, "SESSION_EXPIRED")
        with self.assertRaises(TargetUnavailableError) as gated:
            check_access(SessionPage({}, state=PROMPT, signed_in=True), SESSION)
        self.assertEqual(gated.exception.code, "TARGET_GATED")
        # Logged-out mode keeps treating the login prompt as normal.
        self.assertIs(check_access(SessionPage({}, state=PROMPT, signed_in=False), FAST), PageState.LOGIN_PROMPT)

    def test_config_auth_modes(self) -> None:
        """Session mode and the keyword search backend are validated together."""

        with mock.patch.dict(os.environ, {"FACEBOOK_AUTH_MODE": "session"}, clear=True):
            self.assertEqual(load_settings().auth_mode, "session")
        for env in ({"FACEBOOK_AUTH_MODE": "cookie"}, {"FACEBOOK_KEYWORD_SEARCH": "google"}, {"FACEBOOK_KEYWORD_SEARCH": "facebook"}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True), self.assertRaises(ValueError):
                load_settings()

    def test_account_restrictions_and_unknown_dialogs_have_distinct_codes(self) -> None:
        """Keep restrictions actionable and never label an unrelated dialog TARGET_GATED."""

        for text, error_type, code in (
            ("We've added restrictions to your account", AccountRestrictedError, "ACCOUNT_RESTRICTED"),
            ("Unrecognized account notice", TargetUnavailableError, "DIALOG_BLOCKED"),
            ("Confirm your identity", AuthRequiredError, "CHALLENGE_REQUIRED"),
        ):
            page = SessionPage({}, state={"text": "", "dialogs": [{"text": text, "closable": True}]})
            with self.subTest(code=code), self.assertRaises(error_type) as caught:
                check_access(page, SESSION)
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(page.keys, [])

    def test_poll_without_a_session_is_down(self) -> None:
        """A session-mode poll on a signed-out profile stops before any target and reports DOWN."""

        publisher = FakePublisher()

        class SignedOutRuntime(FakeRuntime):
            """Run operations on a signed-out page."""

            def run(self, budget, operation):
                """Hand over a page without c_user."""

                return operation(SessionPage({}, signed_in=False))

        service = FacebookScraperService(SESSION, {"thanhnien": "thanhnien"}, publisher, LOGGER, browser_runtime=SignedOutRuntime(),
                                         sampler=first_only, keywords={})
        with mock.patch("facebook_scraper.service.collect_page") as collect, self.assertRaises(AuthRequiredError) as caught:
            service.run_poll()
        collect.assert_not_called()
        self.assertEqual(caught.exception.code, "SESSION_MISSING")
        self.assertEqual(publisher.health[-1]["status"], HealthStatus.DOWN)


class SignedInCollectionTests(unittest.TestCase):
    """Real signed-in payloads (anonymized) drive deep scrolling and Facebook search."""

    def test_page_scrolls_past_the_logged_out_limit(self) -> None:
        """Without a login wall the timeline keeps paging; the overlay is dismissed with Escape."""

        page = SessionPage({"https://www.facebook.com/thanhnien": (200, fixture("page.html"))},
                           scroll_bodies=lines("login_timeline_graphql.txt"))
        events = collect_page(page, "thanhnien", SESSION, poll_deadline=Deadline.after(60), sampler=first_only)
        self.assertGreater(len(events), 9)
        self.assertEqual(page.keys, ["Escape"])
        self.assertTrue(all(event["metrics"]["likes"] is not None for event in events))

    def test_keyword_uses_facebook_search_when_signed_in(self) -> None:
        """Search results from SSR and paginated GraphQL become keyword events; DuckDuckGo is not used."""

        page = SessionPage({SEARCH: (200, fixture("login_search.html"))}, scroll_bodies=lines("login_search_graphql.txt"))
        page.scroll_operation = "SearchCometResultsPaginatedResultsQuery"
        events = collect_keyword(page, "giá vàng", SESSION, poll_deadline=Deadline.after(60), sampler=first_only)
        self.assertGreater(len(events), 5)
        self.assertNotIn(DDG, page.visited)
        self.assertTrue(all(event["source_specific"]["facebook"]["discovered_via"] == "facebook_search" for event in events))
        self.assertTrue(any(event["author"]["external_id"].startswith("anon:") for event in events))
        self.assertTrue(any(event["content"]["media"] for event in events))

    def test_empty_facebook_search_falls_back_only_in_auto(self) -> None:
        """Auto falls back to DuckDuckGo when Facebook shows nothing; forced Facebook search does not."""

        documents = {SEARCH: (200, EMPTY_HTML), DDG: (200, '<div class="no-results">No results.</div>')}
        page = SessionPage(documents, state=OPEN)
        self.assertEqual(collect_keyword(page, "giá vàng", SESSION, poll_deadline=Deadline.after(60), sampler=first_only), [])
        self.assertIn(DDG, page.visited)
        forced = SessionPage(documents, state=OPEN)
        collect_keyword(forced, "giá vàng", replace(SESSION, keyword_search="facebook"), poll_deadline=Deadline.after(60), sampler=first_only)
        self.assertNotIn(DDG, forced.visited)


if __name__ == "__main__":
    unittest.main()
