"""Static HTML page of a lab series (`lab view`)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.lab_view import load_view, render_view

T = datetime(2026, 10, 20, 17, tzinfo=timezone.utc)


class FakeCollection:
    """In-memory collection supporting `find` with equality and `$in` filters."""

    def __init__(self, rows: list[dict]) -> None:
        """Store the rows.

        Args:
            rows: Documents of the collection.
        """

        self.rows = rows

    def find(self, query: dict, projection: dict | None = None) -> list[dict]:
        """Return the rows matching every field of the query.

        Args:
            query: Field to value or `{"$in": [...]}`.
            projection: Ignored.

        Returns:
            Matching rows.
        """

        def matches(row: dict) -> bool:
            """Tell whether a row satisfies the query."""

            return all(row.get(key) in value["$in"] if isinstance(value, dict) else row.get(key) == value
                       for key, value in query.items())

        return [row for row in self.rows if matches(row)]


def database() -> dict[str, FakeCollection]:
    """Return a lab database with one series of two runs and one foreign experiment."""

    series = {"topic_namespace": "series"}
    runs = [{"_id": "r1", "evaluated_at": T, "parameters": series},
            {"_id": "r0", "evaluated_at": T - timedelta(hours=6), "parameters": series},
            {"_id": "other", "evaluated_at": T, "parameters": {"topic_namespace": "other"}}]
    topics = [
        {"_id": "gold", "name": "gold, price", "namespace": "series", "keywords": [{"term": "gold"}, {"term": "price"}],
         "analysis": {"name": "Giá vàng <tăng>", "summary": "Giá vàng tăng mạnh.", "scope": "EVENT"}},
        {"_id": "misc", "name": "misc, talk", "namespace": "series", "keywords": [], "analysis": None},
        {"_id": "foreign", "name": "foreign", "namespace": "other", "keywords": []},
    ]
    observations = [
        {"topic_id": "gold", "run_id": "r0", "items": 3}, {"topic_id": "gold", "run_id": "r1", "items": 40},
        {"topic_id": "misc", "run_id": "r1", "items": 5}, {"topic_id": "foreign", "run_id": "other", "items": 9},
        {"topic_id": "foreign", "run_id": "r1", "items": 7},
    ]
    trends = [{"_id": "t1", "topic_id": "gold", "status": "RISING", "created_by_run_id": "r1"},
              {"_id": "t2", "topic_id": "foreign", "status": "ENDED", "created_by_run_id": "other"}]
    trend_observations = [{"trend_id": "t1", "run_id": "r1", "status": "RISING", "items": 40, "detection": {"z": 12.5}}]
    return {"pipeline_runs": FakeCollection(runs), "topics": FakeCollection(topics),
            "topic_observations": FakeCollection(observations), "trends": FakeCollection(trends),
            "trend_observations": FakeCollection(trend_observations)}


class LabViewTests(unittest.TestCase):
    """The page shows only the series' own topics and trends."""

    def test_load_view_keeps_series_only(self) -> None:
        """Runs are ordered by time, topics of another namespace and foreign trends are left out."""

        view = load_view(database(), "series", ["r1", "r0"])
        self.assertEqual(len(view.run_times), 2)
        self.assertLess(view.run_times[0], view.run_times[1])
        self.assertEqual([topic.topic_id for topic in view.topics], ["gold", "misc"])
        gold = view.topics[0]
        self.assertEqual((gold.items, gold.runs_seen, gold.peak, gold.scope), ((3, 40), 2, 40, "EVENT"))
        self.assertEqual(view.topics[1].items, (None, 5))
        self.assertEqual(view.topics[1].name, "misc, talk")
        self.assertEqual([trend.trend_id for trend in view.trends], ["t1"])
        trend = view.trends[0]
        self.assertEqual((trend.statuses, trend.peak_items, trend.peak_z, trend.first_index), ((None, "RISING"), 40, 12.5, 1))

    def test_load_view_without_runs(self) -> None:
        """A runs file pointing at nothing is an error."""

        with self.assertRaises(ValueError):
            load_view(database(), "series", ["missing"])

    def test_render_escapes_and_counts(self) -> None:
        """Values from the database are escaped and the page carries the counts and local times."""

        page = render_view(load_view(database(), "series <v4>", ["r0", "r1"]))
        self.assertIn("Giá vàng &lt;tăng&gt;", page)
        self.assertNotIn("<tăng>", page)
        self.assertIn("series &lt;v4&gt;", page)
        self.assertIn("Chưa có tóm tắt", page)
        self.assertIn("21/10 00h", page)
        self.assertIn("12.5", page)
        self.assertEqual(page.count("<details class=topic"), 2)


if __name__ == "__main__":
    unittest.main()
