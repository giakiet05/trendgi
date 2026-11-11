"""Verify News pauses only after in-flight feed workers have become quiescent."""

import logging
import threading
import unittest
from unittest.mock import patch

from news_scraper.collector import FeedResult, collect_publisher
from news_scraper.config import PublisherSeed
from scraper_shared.control import PollControl, PollCancelled, checkpoint
import test_service as fixtures


class NewsWorkerControlTests(unittest.TestCase):
    """Exercise bounded feed scheduling with real threads and fake completed results."""

    def test_pause_drains_workers_and_resume_continues_without_replay(self) -> None:
        """No new feed starts until all workers finish and pause is resumed."""
        seed = PublisherSeed(name="example",publisher_id="example.com",publisher_name="Example",feed_urls=("https://example.com/rss",))
        control = PollControl()
        control.start()
        entered, release = threading.Event(), threading.Event()
        calls, results, failures = [], [], []
        call_lock = threading.Lock()

        def feed(publisher, url, *args):
            """Hold the first two feed requests until their in-flight work is released."""
            with call_lock:
                calls.append(url)
                if len(calls) == 2:
                    entered.set()
            if not release.wait(2):
                raise RuntimeError("test did not release feed request")
            return FeedResult(url, 0, [])

        def owner() -> None:
            """Run the actual parallel collector with control bound only to its owner."""
            try:
                with control.bind():
                    results.append(collect_publisher(seed,["https://example.com/1","https://example.com/2","https://example.com/3"],10,1,2,logging.getLogger("test.news.control"),"poll",on_feed=lambda _: None))
            except Exception as error:
                failures.append(error)

        with patch("news_scraper.collector.collect_feed",side_effect=feed):
            thread = threading.Thread(target=owner)
            thread.start()
            self.assertTrue(entered.wait(2))
            control.request("pause",1)
            self.assertEqual(control.state,"PAUSE_REQUESTED")
            release.set()
            with control.condition:
                self.assertTrue(control.condition.wait_for(lambda: control.state=="PAUSED",timeout=2))
                self.assertEqual(len(calls),2)
                control.request("resume",2)
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures,[])
        self.assertEqual(len(set(calls)),3)
        self.assertEqual(results[0].feeds_collected,3)


class NewsServiceControlTests(unittest.TestCase):
    """Use the existing deterministic publisher fixture for cancellation preservation."""

    def setUp(self) -> None:
        """Reuse deterministic service dependencies without re-running unrelated tests."""
        fixtures.ServiceTests.setUp(self)

    def service(self):
        """Build the real service from the existing deterministic fixture."""
        return fixtures.ServiceTests.service(self)

    def test_cancel_retains_completed_feed_without_health_down(self) -> None:
        """Cancel after one feed result and flush its item without fabricating source health."""
        from news_scraper.collector import PublisherResult
        control = PollControl()
        control.start()
        event = fixtures.raw_event()
        progress = []

        def collect(*args, **kwargs):
            """Return one completed feed while the owner has pending cancellation."""
            kwargs["on_feed"](FeedResult(args[1][0],1,[event]))
            control.request("cancel",1)
            return PublisherResult(self.seed,1,1,0,1)

        with control.bind(), patch("news_scraper.service.discover_feed_urls",return_value=["https://example.com/rss"]), patch("news_scraper.service.collect_publisher",side_effect=collect):
            with self.assertRaises(PollCancelled):
                self.service().run_poll(progress=progress.append)
        self.assertEqual(self.publisher.raw,[event])
        self.assertEqual(self.publisher.health,[])
        self.assertEqual(progress,[{"items_published":1}])
        self.assertEqual(len(self.publisher.batches),1)
