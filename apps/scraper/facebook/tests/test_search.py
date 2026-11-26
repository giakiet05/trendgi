"""Verify DuckDuckGo query building and permalink normalization."""

import re
import unittest
from pathlib import Path

from facebook_scraper.search import (
    Permalink,
    is_blocked,
    is_search_url,
    normalize_permalink,
    permalinks_from_hrefs,
    search_url,
    unwrap,
)

FIXTURES = Path(__file__).parent / "fixtures"


class SearchUrlTests(unittest.TestCase):
    """Build and recognize the search endpoint."""

    def test_query_is_site_restricted_with_recency_and_region(self) -> None:
        """The query targets facebook.com with the configured filters, percent-encoded."""

        url = search_url("giá vàng", "d", "vn-vi")
        self.assertEqual(url, "https://html.duckduckgo.com/html/?q=site%3Afacebook.com%20gi%C3%A1%20v%C3%A0ng&df=d&kl=vn-vi")
        self.assertTrue(is_search_url(url))

    def test_empty_filters_are_omitted(self) -> None:
        """Any-time search without region sends only the query."""

        self.assertNotIn("df=", search_url("a", "", ""))
        self.assertNotIn("kl=", search_url("a", "", ""))

    def test_only_the_html_endpoint_is_allowed(self) -> None:
        """Other hosts and plain HTTP are rejected."""

        self.assertFalse(is_search_url("http://html.duckduckgo.com/html/"))
        self.assertFalse(is_search_url("https://duckduckgo.com/html/"))


class PermalinkTests(unittest.TestCase):
    """Keep single posts only, with stable keys."""

    def test_supported_permalink_shapes(self) -> None:
        """Page posts (slug or pfbid), group posts, videos and permalink.php normalize."""

        cases = {
            "https://www.facebook.com/baodientu/posts/gi%C3%A1-v%C3%A0ng/2132050164207828/":
                Permalink("https://www.facebook.com/baodientu/posts/2132050164207828/", "post:2132050164207828", "2132050164207828"),
            "https://www.facebook.com/groups/1179298712550391/permalink/2606503123163269/":
                Permalink("https://www.facebook.com/groups/1179298712550391/posts/2606503123163269/", "group:1179298712550391:2606503123163269", "2606503123163269"),
            "https://m.facebook.com/groups/abc.def/posts/12/?ref=share":
                Permalink("https://www.facebook.com/groups/abc.def/posts/12/", "group:abc.def:12", "12"),
            "https://www.facebook.com/thanhnien/posts/pfbid0abcDEF/":
                Permalink("https://www.facebook.com/thanhnien/posts/pfbid0abcDEF/", "pfbid:pfbid0abcDEF", None),
            "https://www.facebook.com/gemsongnghe/videos/n%E1%BA%BFu/2694331351082489/":
                Permalink("https://www.facebook.com/gemsongnghe/videos/2694331351082489/", "video:2694331351082489", None),
            "https://www.facebook.com/permalink.php?story_fbid=55&id=66&ref=x":
                Permalink("https://www.facebook.com/permalink.php?story_fbid=55&id=66", "story:66:55", "55"),
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(normalize_permalink(url), expected)

    def test_non_post_urls_are_dropped(self) -> None:
        """Pages, profiles, photos, reels, hashtags and foreign hosts are not posts."""

        for url in ("https://www.facebook.com/thanhnien", "https://www.facebook.com/reel/1036711896047605/",
                    "https://www.facebook.com/photo.php?fbid=1", "https://www.facebook.com/hashtag/giavang",
                    "https://www.facebook.com/permalink.php?story_fbid=55", "https://example.com/a/posts/1",
                    "http://www.facebook.com/a/posts/1"):
            with self.subTest(url=url):
                self.assertIsNone(normalize_permalink(url))

    def test_unwrap_redirect(self) -> None:
        """DuckDuckGo's protocol-relative redirect wrapper resolves to the target."""

        href = "//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.facebook.com%2Fa%2Fposts%2F1%2F&rut=x"
        self.assertEqual(unwrap(href), "https://www.facebook.com/a/posts/1/")
        self.assertEqual(unwrap("https://www.facebook.com/a"), "https://www.facebook.com/a")

    def test_real_result_page_yields_ordered_unique_permalinks(self) -> None:
        """The captured result page holds ten post results, the group post first."""

        html = (FIXTURES / "ddg_results.html").read_text(encoding="utf-8")
        hrefs = [href.replace("&amp;", "&") for href in re.findall(r'class="result__a" href="([^"]+)"', html)]
        links = permalinks_from_hrefs(hrefs + hrefs)
        self.assertEqual(len(links), 10)
        self.assertEqual(links[0].key, "group:1179298712550391:2606503123163269")
        self.assertTrue(all(link.post_id for link in links))

    def test_block_markers(self) -> None:
        """The bot challenge page is recognized; a normal result page is not."""

        self.assertTrue(is_blocked('<div class="anomaly-modal__title">Unfortunately, bots use DuckDuckGo too.</div>'))
        self.assertFalse(is_blocked((FIXTURES / "ddg_results.html").read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
