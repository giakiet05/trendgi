"""ordered_map: bounded parallel calls with results in input order (plan v0.7, S1)."""

from __future__ import annotations

import threading
import time
import unittest

from trend_processor.processing.parallel import ordered_map


class OrderedMapTests(unittest.TestCase):
    """Order, the in-flight bound, errors and cancellation."""

    def test_results_keep_input_order_and_bound(self) -> None:
        """Slow early items still come first, and never more than `concurrency` calls run at once."""

        lock, running, peak = threading.Lock(), [0], [0]

        def call(item: int) -> int:
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.05 if item % 3 == 0 else 0.01)
            with lock:
                running[0] -= 1
            return item * 10

        results = list(ordered_map(range(10), call, concurrency=3))
        self.assertEqual(results, [(item, item * 10) for item in range(10)])
        self.assertLessEqual(peak[0], 3)
        self.assertGreater(peak[0], 1)

    def test_runs_in_parallel(self) -> None:
        """Four 0.1 s calls with concurrency 4 take about one call, not four."""

        started = time.monotonic()
        list(ordered_map(range(4), lambda _item: time.sleep(0.1), concurrency=4))
        self.assertLess(time.monotonic() - started, 0.3)

    def test_error_keeps_earlier_results_and_raises(self) -> None:
        """Items before the failing one are yielded; the error surfaces at the failing item's turn."""

        def call(item: int) -> int:
            if item == 2:
                raise RuntimeError("provider failed")
            return item

        seen: list[int] = []
        with self.assertRaisesRegex(RuntimeError, "provider failed"):
            for item, _result in ordered_map(range(6), call, concurrency=2):
                seen.append(item)
        self.assertEqual(seen, [0, 1])

    def test_cancellation_starts_nothing_new_and_awaits_running_calls(self) -> None:
        """When the check before a submission raises, no further call starts and running calls finish."""

        started: list[int] = []
        finished: list[int] = []
        checks = [0]

        def before_submit() -> None:
            checks[0] += 1
            if checks[0] > 3:
                raise InterruptedError("cancelled")

        def call(item: int) -> int:
            started.append(item)
            time.sleep(0.05)
            finished.append(item)
            return item

        with self.assertRaises(InterruptedError):
            list(ordered_map(range(10), call, concurrency=2, before_submit=before_submit))
        self.assertEqual(sorted(started), [0, 1, 2])
        self.assertEqual(sorted(finished), sorted(started))

    def test_rejects_zero_concurrency(self) -> None:
        """At least one call must be allowed."""

        with self.assertRaises(ValueError):
            list(ordered_map([1], lambda item: item, concurrency=0))


if __name__ == "__main__":
    unittest.main()
