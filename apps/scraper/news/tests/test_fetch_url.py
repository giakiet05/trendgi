"""fetch_url refuses URLs it must never open, before any network or file access."""

import unittest

from news_scraper.collector import fetch_url


class FetchUrlValidationTest(unittest.TestCase):
    """Scheme and host are checked before the request is opened."""

    def assert_refused(self, url: str) -> None:
        with self.assertRaisesRegex(ValueError, "refusing non-HTTPS or cross-host URL"):
            fetch_url(url, timeout=1, max_bytes=1024, allowed_host="vnexpress.net")

    def test_file_scheme_is_refused(self) -> None:
        self.assert_refused("file:///etc/passwd")

    def test_plain_http_is_refused(self) -> None:
        self.assert_refused("http://vnexpress.net/rss/tin-moi-nhat.rss")

    def test_other_host_is_refused(self) -> None:
        self.assert_refused("https://example.com/rss.xml")


if __name__ == "__main__":
    unittest.main()
