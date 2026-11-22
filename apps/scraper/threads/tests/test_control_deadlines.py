"""Verify threads run/target timeout budgets across acknowledged pause."""

import threading
import unittest
from unittest.mock import patch

from scraper_shared.control import PollControl
from threads_scraper.timeouts import Deadline


class PausedDeadlineTests(unittest.TestCase):
    """Retain active-time budgets while wall-clock time advances during pause."""

    def test_pause_excludes_wall_time_from_target_and_poll(self) -> None:
        """A one-hour pause consumes none of the remaining run or target budget."""
        control = PollControl()
        clock = [100.0]
        errors = []

        def resume() -> None:
            """Resume after acknowledgment using a deterministic advanced clock."""
            with control.condition:
                if not control.condition.wait_for(lambda: control.state == "PAUSED", timeout=2):
                    errors.append("owner did not pause")
                    control.shutdown()
                    return
                clock[0] += 3600
                control.request("resume", 2)

        with patch("time.monotonic",side_effect=lambda: clock[0]), control.bind():
            control.start()
            poll = Deadline.after(10)
            target = poll.target(5)
            control.request("pause",1)
            thread = threading.Thread(target=resume)
            thread.start()
            remaining = target.remaining()
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors,[])
            self.assertAlmostEqual(remaining,5)
            self.assertAlmostEqual(poll.remaining(),10)
