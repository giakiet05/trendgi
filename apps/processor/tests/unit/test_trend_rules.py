"""Trend rules at their exact thresholds: opening, direction, closing and source outages."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.trend_rules import (
    COOLED_DOWN,
    EMERGING,
    ENDED,
    FALLING,
    FEW_CHANNELS,
    FEW_POSTS,
    FEW_SOURCES,
    NOT_COMPARED,
    NOT_GROWING,
    NOT_PASSED,
    RISING,
    TOPIC_HIDDEN,
    TOPIC_REMOVED,
    Post,
    TrendState,
    count_window,
    decide_open,
    direction,
    down_sources,
    follow_trend,
    growth,
    open_threshold,
    trend_label,
)
from trend_processor.worker.schemas import TrendParameters

T = datetime(2026, 12, 10, 5, tzinfo=timezone.utc)
RULES = TrendParameters()
SOURCES = ("news", "tiktok", "youtube", "threads", "facebook")


def posts(count: int, *, channels: int = 10, sources: int = 3, days_ago: int = 0, names: tuple[str, ...] = SOURCES) -> list[Post]:
    """Return posts of one 24-hour window spread evenly over channels and sources."""

    moment = T - timedelta(days=days_ago, hours=1)
    return [Post(names[n % sources], f"c{n % channels}", moment) for n in range(count)]


class WindowTests(unittest.TestCase):
    """24-hour windows include T and exclude their start."""

    def test_boundaries(self) -> None:
        """A post exactly 24 hours old belongs to the day before; a post after T to no window."""

        edge = [Post("news", "a", T), Post("news", "b", T - timedelta(hours=24)), Post("news", "c", T + timedelta(seconds=1))]
        self.assertEqual((count_window(edge, T).posts, count_window(edge, T, 1).posts), (1, 1))

    def test_unknown_channels_do_not_count(self) -> None:
        """Posts without an author are posts, not channels."""

        counts = count_window([Post("news", None, T), Post("news", "a", T)], T)
        self.assertEqual((counts.posts, counts.channels, dict(counts.sources)), (2, 1, {"news": 2}))


class OpenTests(unittest.TestCase):
    """40 posts, 10 channels and 3 sources in 24 hours."""

    def decide(self, own: list[Post], *, confirmed: bool = True, down: dict | None = None, others: list[Post] | None = None):
        """Decide on one topic; other posts of the run only matter for growth."""

        return decide_open(own, own + (others or []), T, confirmed=confirmed, down=down or {}, params=RULES)

    def test_exact_thresholds(self) -> None:
        """Each threshold passes at its value and fails one below."""

        self.assertTrue(self.decide(posts(40)).opens)
        self.assertEqual(self.decide(posts(39)).reason, FEW_POSTS)
        self.assertEqual(self.decide(posts(40, channels=9)).reason, FEW_CHANNELS)
        self.assertEqual(self.decide(posts(40, sources=2)).reason, FEW_SOURCES)

    def test_a_topic_that_did_not_pass_its_check(self) -> None:
        """Size is told first, so the reason says what is really missing."""

        def reason(own: list[Post]) -> str:
            return decide_open(own, own, T, confirmed=True, down={}, params=RULES, passed=False).reason

        self.assertEqual((reason(posts(40)), reason(posts(39))), (NOT_PASSED, FEW_POSTS))

    def test_a_topic_that_still_has_to_be_compared(self) -> None:
        """It waits however hot it is, and a failed check is told first."""

        def reason(own: list[Post], *, passed: bool = True) -> str:
            """Return why a look-alike topic stays closed."""

            return decide_open(own, own, T, confirmed=True, down={}, params=RULES, passed=passed, compared=False).reason

        self.assertEqual((reason(posts(40)), reason(posts(39)), reason(posts(40), passed=False)), (NOT_COMPARED, FEW_POSTS, NOT_PASSED))

    def test_posts_of_the_day_before_do_not_help(self) -> None:
        """39 posts today and 100 yesterday stay closed."""

        self.assertFalse(self.decide(posts(39) + posts(100, days_ago=1)).opens)

    def test_confirmed_topic_opens_without_growth(self) -> None:
        """A confirmed story opens however steady it is; an unconfirmed one must grow 1.5 times."""

        steady = [post for day in range(4) for post in posts(40, days_ago=day)]
        others = [post for day in range(4) for post in posts(60, days_ago=day)]
        self.assertEqual(self.decide(steady, others=others).reason, "confirmed")
        self.assertEqual(self.decide(steady, confirmed=False, others=others).reason, NOT_GROWING)

    def test_unconfirmed_growth_boundary(self) -> None:
        """A share growing exactly 1.5 times opens; slightly less does not."""

        def run(today: int):
            own = posts(today) + [post for day in (1, 2, 3) for post in posts(40, days_ago=day)]
            others = posts(400 - today) + [post for day in (1, 2, 3) for post in posts(360, days_ago=day)]
            return self.decide(own, confirmed=False, others=others)

        self.assertEqual((run(60).opens, run(60).reason), (True, "growing"))
        self.assertEqual(run(59).reason, NOT_GROWING)

    def test_brand_new_topic_counts_as_growing(self) -> None:
        """No post on the earlier days means there is nothing to divide by."""

        self.assertIsNone(growth(posts(40), posts(40), T, 3))
        self.assertTrue(self.decide(posts(40), confirmed=False).opens)

    def test_a_heavier_crawl_is_not_growth(self) -> None:
        """Twice the posts of a run twice as large keep the same share."""

        own = posts(80) + [post for day in (1, 2, 3) for post in posts(40, days_ago=day)]
        others = posts(720) + [post for day in (1, 2, 3) for post in posts(360, days_ago=day)]
        self.assertAlmostEqual(growth(own, own + others, T, 3), 1.0)

    def test_outage_lowers_the_threshold_to_a_floor(self) -> None:
        """Every source down takes 5 posts off, never under 30; channels and sources stay strict."""

        self.assertEqual([open_threshold(RULES, dict.fromkeys(SOURCES[:n], "NO_CRAWL")) for n in range(5)], [40, 35, 30, 30, 30])
        down = {"tiktok": "NO_CRAWL"}
        self.assertTrue(self.decide(posts(35), down=down).opens)
        self.assertFalse(self.decide(posts(34), down=down).opens)
        self.assertEqual(self.decide(posts(35, sources=2), down=down).reason, FEW_SOURCES)


class DirectionTests(unittest.TestCase):
    """The label changes at exactly ten percent."""

    def test_ten_percent(self) -> None:
        """44 against 40 rises and 36 falls; anything closer keeps the old label."""

        cases = [(44, FALLING, RISING), (43, FALLING, FALLING), (43, RISING, RISING), (36, RISING, FALLING), (37, RISING, RISING),
                 (40, FALLING, FALLING)]
        for current, label, expected in cases:
            with self.subTest(current=current, label=label):
                self.assertEqual(direction(label, current, 40, 0.10), expected)

    def test_from_and_to_zero(self) -> None:
        """Any post after a silent day rises; two silent days change nothing."""

        self.assertEqual(direction(FALLING, 1, 0, 0.10), RISING)
        self.assertEqual(direction(RISING, 0, 5, 0.10), FALLING)
        self.assertEqual(direction(FALLING, 0, 0, 0.10), FALLING)


class FollowTests(unittest.TestCase):
    """A trend ends after eight quiet runs in a row."""

    def follow(self, streak: int, count: int, *, closed_by: str | None = None, down: dict | None = None, status: str = FALLING,
               runs: int = 10) -> TrendState:
        """Move a trend with a peak of 50 posts by one run."""

        return follow_trend(TrendState(status, streak, 50, T - timedelta(days=1), runs=runs), posts(count), T, closed_by=closed_by, down=down or {}, params=RULES)

    def test_twenty_posts_reset_the_streak(self) -> None:
        """19 posts add a quiet run, 20 clear them."""

        self.assertEqual(self.follow(3, 19).low_streak, 4)
        self.assertEqual(self.follow(3, 20).low_streak, 0)

    def test_eighth_quiet_run_ends(self) -> None:
        """The seventh quiet run stays open, the eighth ends the trend."""

        self.assertNotEqual(self.follow(6, 19).status, ENDED)
        ended = self.follow(7, 19)
        self.assertEqual((ended.status, ended.end_reason, ended.low_streak), (ENDED, COOLED_DOWN, 8))

    def test_a_trend_without_posts_ends_too(self) -> None:
        """A topic that vanished counts as quiet."""

        self.assertEqual(self.follow(7, 0).status, ENDED)

    def test_outage_freezes_the_streak(self) -> None:
        """While a source is down quiet runs do not count, but busy ones still reset."""

        down = {"tiktok": "NO_CRAWL"}
        self.assertEqual((self.follow(7, 5, down=down).low_streak, self.follow(7, 5, down=down).end_reason), (7, None))
        self.assertEqual(self.follow(7, 20, down=down).low_streak, 0)

    def test_outage_compares_live_sources_only(self) -> None:
        """Losing TikTok must not turn a rising story into a falling one."""

        own = posts(24, sources=1) + posts(20, sources=1, days_ago=1) + posts(60, sources=1, days_ago=1, names=("tiktok",))
        before = TrendState(RISING, 0, 80, T, runs=10)
        self.assertEqual(follow_trend(before, own, T, closed_by=None, down={"tiktok": "NO_CRAWL"}, params=RULES).status, RISING)
        self.assertEqual(follow_trend(before, own, T, closed_by=None, down={}, params=RULES).status, FALLING)

    def test_a_trend_without_posts_is_not_rising(self) -> None:
        """Zero posts mean falling, unless a source is down and the zero proves nothing."""

        self.assertEqual(self.follow(0, 0).status, FALLING)
        self.assertEqual(follow_trend(TrendState(RISING, 0, 50, T, runs=10), [], T, closed_by=None, down={}, params=RULES).status, FALLING)
        self.assertEqual(follow_trend(TrendState(RISING, 0, 50, T, runs=10), [], T, closed_by=None, down={"tiktok": "NO_CRAWL"}, params=RULES).status, RISING)

    def test_hidden_topic_ends_at_once(self) -> None:
        """Hiding a topic ends its trend however hot it is, also during an outage."""

        for down in ({}, {"news": "NO_CRAWL"}):
            state = self.follow(0, 100, closed_by=TOPIC_HIDDEN, down=down)
            self.assertEqual((state.status, state.end_reason), (ENDED, TOPIC_HIDDEN))

    def test_first_four_runs_are_emerging(self) -> None:
        """The opening run counts as the first; the fifth run is the first one with a direction."""

        self.assertEqual([self.follow(0, 100, status=EMERGING, runs=runs).status for runs in (1, 3)], [EMERGING, EMERGING])
        fifth = self.follow(0, 100, status=EMERGING, runs=4)
        self.assertEqual((fifth.status, fifth.runs), (RISING, 5))
        self.assertEqual(self.follow(0, 0, status=EMERGING, runs=4).status, FALLING)

    def test_a_new_trend_that_loses_posts_is_falling(self) -> None:
        """The wave can pass before the topic is found; a drop under ten percent is no fall yet."""

        for today, before, expected in ((149, 606, FALLING), (90, 100, FALLING), (91, 100, EMERGING), (200, 100, EMERGING)):
            with self.subTest(today=today, before=before):
                own = posts(today) + posts(before, days_ago=1)
                self.assertEqual(trend_label(EMERGING, 1, own, T, down={}, params=RULES), expected)
                state = follow_trend(TrendState(EMERGING, 0, 700, T, runs=1), own, T, closed_by=None, down={}, params=RULES)
                self.assertEqual(state.status, expected)

    def test_a_quiet_trend_is_not_rising(self) -> None:
        """Under the closing threshold a few more posts are noise; during an outage the count proves nothing."""

        own = posts(19) + posts(4, days_ago=1)
        self.assertEqual(trend_label(FALLING, 10, own, T, down={}, params=RULES), FALLING)
        self.assertEqual(trend_label(FALLING, 10, posts(20) + posts(4, days_ago=1), T, down={}, params=RULES), RISING)
        self.assertEqual(trend_label(FALLING, 10, own, T, down={"tiktok": "NO_CRAWL"}, params=RULES), RISING)

    def test_an_emerging_trend_can_end(self) -> None:
        """Taking the topic down ends its trend in any run; the low streak keeps counting from the start."""

        ended = self.follow(0, 100, status=EMERGING, runs=1, closed_by=TOPIC_REMOVED)
        self.assertEqual((ended.status, ended.end_reason), (ENDED, TOPIC_REMOVED))
        self.assertEqual(self.follow(1, 19, status=EMERGING, runs=2).low_streak, 2)

    def test_peak(self) -> None:
        """The peak only moves up and keeps the first time it was reached."""

        self.assertEqual((self.follow(0, 51).peak_posts, self.follow(0, 51).peak_at), (51, T))
        self.assertEqual((self.follow(0, 50).peak_posts, self.follow(0, 50).peak_at), (50, T - timedelta(days=1)))


class OutageTests(unittest.TestCase):
    """When missing posts mean a broken crawler rather than cooling interest."""

    @staticmethod
    def week(today: int, usual: int = 100) -> list[Post]:
        """Return a run where TikTok had `today` posts after six days of `usual`."""

        return posts(today, sources=1, names=("tiktok",)) + [
            post for day in range(1, 7) for post in posts(usual, sources=1, days_ago=day, names=("tiktok",))]

    def test_crawl_age(self) -> None:
        """Exactly 12 hours is fine, one second more is down, more than seven days is retired."""

        def judge(age: timedelta) -> dict:
            return down_sources(self.week(100), {"tiktok": T - age}, T, RULES)

        self.assertEqual(judge(timedelta(hours=12)), {})
        self.assertEqual(judge(timedelta(hours=12, seconds=1)), {"tiktok": "NO_CRAWL"})
        self.assertEqual(judge(timedelta(days=7)), {"tiktok": "NO_CRAWL"})
        self.assertEqual(judge(timedelta(days=7, seconds=1)), {})

    def test_volume(self) -> None:
        """Under 30% of the usual volume is down, exactly 30% is not."""

        fresh = {"tiktok": T}
        self.assertEqual(down_sources(self.week(29), fresh, T, RULES), {"tiktok": "LOW_VOLUME"})
        self.assertEqual(down_sources(self.week(30), fresh, T, RULES), {})

    def test_unknown_crawl_times_mean_alive(self) -> None:
        """Past evaluations and test datasets have no crawl times; nothing is down there."""

        self.assertEqual(down_sources(self.week(0), None, T, RULES), {})
        self.assertEqual(down_sources(self.week(0), {}, T, RULES), {"tiktok": "LOW_VOLUME"})


if __name__ == "__main__":
    unittest.main()
