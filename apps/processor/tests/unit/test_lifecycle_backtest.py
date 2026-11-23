"""Lifecycle ground truth (waves) and lifecycle scores of a lab series."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_processor.lifecycle_backtest import (
    TrendPath,
    Wave,
    load_waves,
    propose_waves,
    score_lifecycle,
    window_start,
)

VN = timezone(timedelta(hours=7))
DAY0 = datetime(2026, 10, 15, tzinfo=VN)


def at(day: int, hour: int = 0) -> datetime:
    """Return day `day` after 15/10 at `hour` local time, in UTC."""

    return (DAY0 + timedelta(days=day, hours=hour)).astimezone(timezone.utc)


def series(shares: list[float], total: int = 1000, peak_hour: int = 18) -> tuple[dict[datetime, int], dict[datetime, int]]:
    """Return 6-hour counts whose daily share of matching items follows `shares`, busiest at `peak_hour`."""

    counts, totals = {}, {}
    for day, share in enumerate(shares):
        for hour in (0, 6, 12, 18):
            totals[at(day, hour)] = total // 4
            counts[at(day, hour)] = round(share * total / 4 * (1.6 if hour == peak_hour else 0.8))
    return counts, totals


class WaveTests(unittest.TestCase):
    """Waves follow the daily share of matching items."""

    def test_three_waves_without_end(self) -> None:
        """Dips under 0.67 of the peak followed by a 1.5x rise start new waves; no day falls to the end level."""

        shares = [0.002, 0.002, 0.002, 0.24, 0.13, 0.07, 0.07, 0.14, 0.08, 0.06, 0.07, 0.14, 0.05]
        counts, totals = series(shares)
        waves = propose_waves(counts, totals, onset=at(3, 18), data_end=at(12, 18))
        self.assertEqual([wave.start for wave in waves], [at(3, 18), at(7), at(11)])
        self.assertEqual([wave.peak for wave in waves], [at(3, 18), at(7, 18), at(11, 18)])
        self.assertEqual([wave.end for wave in waves], [None, None, None])

    def test_wave_ends_back_at_pre_event_level(self) -> None:
        """The wave ends at the start of the first day under twice the pre-event share."""

        counts, totals = series([0.01, 0.01, 0.01, 0.2, 0.3, 0.1, 0.015, 0.05])
        waves = propose_waves(counts, totals, onset=at(3, 6), data_end=at(7, 18))
        self.assertEqual(waves[0], Wave(at(3, 6), at(4, 18), at(6)))
        self.assertEqual(len(waves), 2)
        self.assertEqual(waves[1].start, at(7))

    def test_incomplete_last_day_is_ignored(self) -> None:
        """A last day without its 18h window does not end the wave."""

        counts, totals = series([0.01, 0.01, 0.01, 0.2, 0.2, 0.0])
        waves = propose_waves(counts, totals, onset=at(3), data_end=at(5, 12))
        self.assertEqual([wave.end for wave in waves], [None])

    def test_window_start_follows_runs(self) -> None:
        """A run at T counts (T - 6h, T]; the window is named by T - 6h."""

        anchor = at(5)
        self.assertEqual(window_start(at(4, 18) + timedelta(minutes=1), anchor), at(4, 18))
        self.assertEqual(window_start(at(5), anchor), at(4, 18))
        self.assertEqual(window_start(at(5) + timedelta(seconds=1), anchor), at(5))

    def test_load_waves(self) -> None:
        """Waves are read from events.json; events without waves are left out."""

        raw = {"match_share": 0.3, "events": [
            {"id": "a", "start": "2026-10-21T18:00:00+07:00", "rule": "a",
             "waves": [{"start": "2026-10-21T18:00:00+07:00", "peak": "2026-10-22T12:00:00+07:00", "end": None}]},
            {"id": "b", "start": "2026-10-21T18:00:00+07:00", "rule": "b"}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "events.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            waves = load_waves(path)
        self.assertEqual(list(waves), ["a"])
        self.assertEqual(waves["a"][0].peak, at(7, 12))


class ScoreTests(unittest.TestCase):
    """Trend statuses are scored against the waves."""

    def test_scores(self) -> None:
        """Detection, peak and end delays, false ENDED, extra rises and split trends."""

        waves = {"gold": (Wave(at(1), at(1, 12), None), Wave(at(4), at(4, 12), at(6))), "storm": (Wave(at(2), at(2, 6), at(3)),)}
        paths = [
            TrendPath("t1", "gold", ((at(1, 6), "RISING"), (at(1, 18), "PEAKED"), (at(2), "FALLING"), (at(2, 6), "ENDED"))),
            TrendPath("t2", "gold", ((at(4, 6), "CANDIDATE"), (at(4, 12), "RISING"), (at(4, 18), "RISING"), (at(5), "PEAKED"),
                                     (at(5, 6), "FALLING"), (at(5, 12), "RISING"), (at(6, 6), "FALLING"), (at(6, 12), "ENDED"))),
            TrendPath("t3", None, ((at(2), "RISING"),)),
        ]
        wave_rows, event_rows, summary = score_lifecycle(waves, paths, at(7))
        gold = [row for row in wave_rows if row["event"] == "gold"]
        self.assertEqual([row["detected"] for row in gold], [True, True])
        self.assertEqual([row["detection_delay_hours"] for row in gold], [6.0, 12.0])
        self.assertEqual([row["peak_delay_hours"] for row in gold], [6.0, 12.0])
        storm = next(row for row in event_rows if row["event"] == "storm")
        self.assertEqual((storm["waves_detected"], storm["trends"]), (0, 0))
        row = next(row for row in event_rows if row["event"] == "gold")
        self.assertEqual((row["rises"], row["trends"], row["false_ended"], row["end_delay_hours"]), (3, 2, 1, 12.0))
        self.assertEqual(summary["extra_rises"], 1)
        self.assertEqual((summary["waves"], summary["waves_detected"], summary["events_split"]), (3, 2, 1))


if __name__ == "__main__":
    unittest.main()
