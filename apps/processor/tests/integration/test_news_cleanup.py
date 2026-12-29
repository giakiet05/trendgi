"""Deleting repeated News observations against a real MongoDB, without changing any built document."""

from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.config import Settings
from trend_processor.news_cleanup import clean_news_history
from trend_processor.preprocessing.identity import content_item_id
from trend_processor.preprocessing.selection import build_document, summarize_item
from trend_processor.storage.mongo import (
    DOCUMENTS,
    ITEMS,
    OBSERVATIONS,
    connect,
    ensure_indexes,
)
from trend_processor.storage.observations import observations_by_item

START = datetime(2026, 12, 1, tzinfo=timezone.utc)
NOW = START + timedelta(days=20)


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class NewsCleanupTests(unittest.TestCase):
    """What stays, what goes, and what a second run does."""

    def setUp(self) -> None:
        """Start from an empty database."""

        target = Settings.from_env().mongo
        self.client = connect(target)
        self.client.drop_database("processor_news_it")
        self.db = self.client["processor_news_it"]
        ensure_indexes(self.db)
        self.addCleanup(self.client.close)
        self.addCleanup(lambda: self.client.drop_database("processor_news_it"))

    def article(self, name: str, texts: list[str], *, source: str = "news", start: datetime = START, query: str | None = None) -> str:
        """Store one article crawled hourly with the given texts, then its item and document."""

        item = content_item_id(source, name)
        for number, text in enumerate(texts):
            key = f"{name}-{number}"
            self.db[OBSERVATIONS].insert_one({
                "_id": key, "event_id": key, "content_item_id": item, "source": source, "external_id": name, "content_type": "article",
                "url": f"https://bao.vn/{name}", "published_at": "2026-12-01T00:00:00Z",
                "collected_at": (start + timedelta(hours=number)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "author": {"external_id": "bao.vn", "username": None}, "metrics": None,
                "discovery": {"method": "rss", "scope": "seed", "target": "https://bao.vn/rss", "query": query},
                "kafka": {"topic": f"raw-{source}", "partition": 0, "offset": number}, "content": {"title": text, "text": text, "tags": [], "media": []}})
        history = list(self.db[OBSERVATIONS].find({"content_item_id": item}))
        self.db[ITEMS].insert_one(summarize_item(item, history).fields)
        self.db[DOCUMENTS].insert_one(self.build(item))
        return item

    def build(self, item: str) -> dict:
        """Build the document of an item from what is stored now."""

        history = observations_by_item(self.db[OBSERVATIONS], [item])[item]
        return build_document(item, history, version="v3", run_id="run", built_at=NOW).document

    def left(self, name: str) -> list[str]:
        """Return the observation numbers of an article that are still stored."""

        return sorted((row["_id"].removeprefix(f"{name}-") for row in self.db[OBSERVATIONS].find({"external_id": name})), key=int)

    def clean(self, *, delete: bool = True, **options: object) -> dict:
        """Run the cleanup without real pauses."""

        return clean_news_history(self.db, delete=delete, now=NOW, sleep=lambda _seconds: None, **options)

    def test_only_repeats_go_and_documents_stay_the_same(self) -> None:
        """First, latest and changed observations stay, also when a text returns to an earlier version."""

        first, second = "Giá vàng hôm nay tăng mạnh trở lại", "Giá vàng hôm nay giảm sâu bất ngờ"
        items = [self.article("same", [first] * 6), self.article("edited", [first, first, second, second, first, first, first]),
                 self.article("once", [first])]
        before = {item: self.build(item) for item in items}
        counted = self.clean(delete=False)
        self.assertEqual((counted["repeated"], counted["observations"], counted["items_with_repeats"]), (7, 14, 2))
        self.assertEqual(self.db[OBSERVATIONS].count_documents({}), 14)
        result = self.clean()
        self.assertEqual((result["repeated"], result["repeated_bytes"], result["counters_corrected"]), (7, counted["repeated_bytes"], 2))
        self.assertEqual((self.left("same"), self.left("edited"), self.left("once")), (["0", "5"], ["0", "2", "4", "6"], ["0"]))
        self.assertEqual({item: self.build(item) for item in items}, before)
        for item in items:
            history = list(self.db[OBSERVATIONS].find({"content_item_id": item}))
            self.assertEqual(self.db[ITEMS].find_one({"_id": item}), summarize_item(item, history).fields)
        again = self.clean()
        self.assertEqual((again["repeated"], again["counters_corrected"]), (0, 0))

    def test_referenced_recent_keyword_and_other_sources_stay(self) -> None:
        """An observation something points to, a recent one, a keyword hit and other sources are left alone."""

        text = "Bão số chín đổ bộ vào miền Trung"
        old = self.article("pointed", [text] * 5)
        self.db[DOCUMENTS].update_one({"content_item_id": old}, {"$set": {"observation_id": "pointed-1", "parts.sources.title": "pointed-2"}})
        self.article("recent", [text] * 5, start=NOW - timedelta(days=1))
        self.article("searched", [text] * 5, query="bão")
        self.article("video", [text] * 5, source="youtube")
        self.assertEqual(self.clean()["repeated"], 1)
        self.assertEqual(self.left("pointed"), ["0", "1", "2", "4"])
        self.assertEqual([len(self.left(name)) for name in ("recent", "searched", "video")], [5, 5, 5])

    def test_it_continues_and_repairs_a_counter(self) -> None:
        """`after` skips finished items, and a counter left behind by a stopped run is corrected."""

        items = sorted(self.article(f"a{number}", ["Tin nóng trong ngày hôm nay"] * 4) for number in range(3))
        self.assertEqual(self.clean(after=items[0])["repeated"], 4)
        self.db[ITEMS].update_one({"_id": items[2]}, {"$set": {"observation_count": 4}})
        self.assertEqual((self.clean()["repeated"], self.db[ITEMS].find_one({"_id": items[2]})["observation_count"]), (2, 2))


if __name__ == "__main__":
    unittest.main()
