"""Exercise dialog signals and collection in real Chrome using entirely intercepted Facebook pages."""

import unittest
from dataclasses import replace
from pathlib import Path

from facebook_scraper.browser import PageState, check_access, classify, snapshot
from facebook_scraper.collector import collect_keyword, collect_page
from facebook_scraper.config import ScraperSettings
from facebook_scraper.errors import (
    AccountRestrictedError,
    AuthRequiredError,
    RateLimitedError,
    TargetUnavailableError,
)
from facebook_scraper.timeouts import Deadline
from patchright.sync_api import sync_playwright

FIXTURES = Path(__file__).parents[1] / "fixtures"
SETTINGS = ScraperSettings(auth_mode="session", keyword_search="facebook", max_age_hours=0,
                          initial_wait_min_seconds=0.1, initial_wait_max_seconds=0.1,
                          scroll_wait_min_seconds=0.2, scroll_wait_max_seconds=0.2,
                          seed_limit=15, keyword_limit=15, max_scrolls=3, no_progress_checks=2)


class DialogBrowserTests(unittest.TestCase):
    """Verify real DOM visibility, specific dismissal, restrictions and feed pagination without live accounts."""

    @classmethod
    def setUpClass(cls) -> None:
        """Start one container-local Chrome instance; raise on browser startup errors."""

        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])

    @classmethod
    def tearDownClass(cls) -> None:
        """Release Chrome and its driver after the suite."""

        cls.browser.close()
        cls.playwright.stop()

    def setUp(self) -> None:
        """Create an isolated context whose requests are fulfilled from deterministic fixtures."""

        self.context = self.browser.new_context()
        self.page = self.context.new_page()
        self.document = (FIXTURES / "dialogs.html").read_text()
        self.operation = "ProfileCometTimelineFeedRefetchQuery"
        self.graphql_body = "{}"
        self.graphql_requests = 0
        self.document_status = 200
        self.page.route("**/*", self.route)

    def tearDown(self) -> None:
        """Close the per-test context without persisting its fictional cookie jar."""

        self.context.close()

    def route(self, route) -> None:
        """Fulfill every browser request locally, recording pagination requests and HTTP stop cases.

        @param route: Intercepted Patchright request; external requests are never sent.
        """

        if "/api/graphql" in route.request.url:
            self.graphql_requests += 1
            route.fulfill(status=200, content_type="application/json", body=self.graphql_body)
        else:
            route.fulfill(status=self.document_status, content_type="text/html", body=self.document)

    def open_dialog(self, name: str, *, signed_in: bool = True) -> None:
        """Open a named fixture dialog, optionally with a fictional signed-in cookie.

        @param name: Template ID from dialogs.html.
        @param signed_in: Whether c_user should exist in this isolated test context.
        """

        if signed_in:
            self.context.add_cookies([{"name": "c_user", "value": "fixture-account", "url": "https://www.facebook.com"}])
        self.page.goto("https://www.facebook.com/fixture-page")
        self.page.evaluate("name => document.body.append(document.getElementById(name).content.cloneNode(true))", name)

    def test_known_notice_is_dismissed_and_feed_rechecked(self) -> None:
        """A recognized notification opt-in can close without turning into TARGET_GATED."""

        self.open_dialog("notice")
        self.assertIs(check_access(self.page, SETTINGS, budget=Deadline.after(10)), PageState.OK)
        self.assertEqual(self.page.get_by_role("dialog").count(), 0)
        self.assertTrue(self.page.get_by_role("article").is_visible())

    def test_account_restriction_is_not_dismissed(self) -> None:
        """The production notice retains ACCOUNT_RESTRICTED and remains visible for the operator."""

        self.open_dialog("restriction")
        with self.assertRaises(AccountRestrictedError) as caught:
            check_access(self.page, SETTINGS, budget=Deadline.after(10))
        self.assertEqual(caught.exception.code, "ACCOUNT_RESTRICTED")
        self.assertTrue(self.page.get_by_role("dialog").is_visible())

    def test_login_controls_and_missing_sessions_remain_errors(self) -> None:
        """Visible login controls gate a signed-in target; a missing cookie stays SESSION_EXPIRED."""

        self.open_dialog("login")
        with self.assertRaises(TargetUnavailableError) as caught:
            check_access(self.page, SETTINGS)
        self.assertEqual(caught.exception.code, "TARGET_GATED")
        self.context.clear_cookies()
        with self.assertRaises(AuthRequiredError) as missing:
            check_access(self.page, SETTINGS)
        self.assertEqual(missing.exception.code, "SESSION_EXPIRED")

    def test_verification_and_unknown_dialogs_are_not_dismissed(self) -> None:
        """Unknown and verification dialogs stop collection with separate, actionable codes."""

        for name, error_type, code in (("verification", AuthRequiredError, "CHALLENGE_REQUIRED"),
                                       ("unknown", TargetUnavailableError, "DIALOG_BLOCKED")):
            with self.subTest(name=name):
                self.open_dialog(name)
                with self.assertRaises(error_type) as caught:
                    check_access(self.page, SETTINGS, budget=Deadline.after(10))
                self.assertEqual(caught.exception.code, code)
                self.assertTrue(self.page.get_by_role("dialog").is_visible())

    def test_hidden_login_controls_and_hidden_dialogs_do_not_gate(self) -> None:
        """Hidden login forms must not misclassify a visible informational notice."""

        self.open_dialog("notice")
        self.page.get_by_role("dialog").evaluate("d => d.insertAdjacentHTML('beforeend', '<input type=password style=display:none>')")
        self.page.evaluate("document.body.insertAdjacentHTML('beforeend', '<div role=dialog style=visibility:hidden><input type=password></div>')")
        self.assertIs(classify(snapshot(self.page)), PageState.NOTICE)

    def test_restriction_after_notice_dismissal_is_rechecked(self) -> None:
        """A restriction appearing after a harmless notice must still stop collection."""

        self.open_dialog("notice")
        self.page.get_by_label("Close", exact=True).evaluate("b => b.onclick = () => { b.closest('[role=dialog]').remove(); document.body.append(document.getElementById('restriction').content.cloneNode(true)); }")
        with self.assertRaises(AccountRestrictedError):
            check_access(self.page, SETTINGS, budget=Deadline.after(10))
        self.assertTrue(self.page.get_by_role("dialog").is_visible())

    def test_page_and_keyword_paginate_after_a_known_notice(self) -> None:
        """Both collectors use real wheel events and GraphQL responses after resolving the opt-in."""

        for keyword in (False, True):
            with self.subTest(keyword=keyword):
                self.operation = "SearchCometResultsPaginatedResultsQuery" if keyword else "ProfileCometTimelineFeedRefetchQuery"
                self.graphql_body = (FIXTURES / ("login_search_graphql.txt" if keyword else "login_timeline_graphql.txt")).read_text()
                source = (FIXTURES / ("login_search.html" if keyword else "page.html")).read_text()
                dialogs = (FIXTURES / "dialogs.html").read_text()
                script = """<style>body{min-height:5000px}</style><script>
                  document.body.append(document.getElementById('notice').content.cloneNode(true));
                  document.addEventListener('wheel', () => fetch('/api/graphql/', {
                    method:'POST', headers:{'x-fb-friendly-name': '%s'}, body:'fixture'
                  }));
                </script>""" % self.operation
                self.document = source + dialogs + script
                self.context.add_cookies([{"name": "c_user", "value": "fixture-account", "url": "https://www.facebook.com"}])
                self.graphql_requests = 0
                if keyword:
                    events = collect_keyword(self.page, "fixture query", SETTINGS, poll_deadline=Deadline.after(20), sampler=min)
                else:
                    events = collect_page(self.page, "thanhnien", SETTINGS, poll_deadline=Deadline.after(20), sampler=min)
                self.assertGreater(self.graphql_requests, 0)
                self.assertGreater(len(events), 5)
                self.assertLessEqual(len(events), 15)
                self.assertEqual(self.page.get_by_role("dialog").count(), 0)

    def test_http_restrictions_are_preserved(self) -> None:
        """Real HTTP 403 and 429 document responses remain explicit collection failures."""

        for status, error_type, code in ((403, TargetUnavailableError, "HTTP_403"),
                                         (429, RateLimitedError, "FACEBOOK_THROTTLED")):
            with self.subTest(status=status):
                self.document_status = status
                with self.assertRaises(error_type) as caught:
                    collect_page(self.page, "thanhnien", replace(SETTINGS, auth_mode="logged_out"),
                                 poll_deadline=Deadline.after(10), sampler=min)
                self.assertEqual(caught.exception.code, code)


if __name__ == "__main__":
    unittest.main()
