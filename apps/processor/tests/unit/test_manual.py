"""Human decisions read by the pipeline (v0.4 round 3)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.manual import ManualGate, dismissed_by_user, manual_gate

T = datetime(2026, 11, 23, tzinfo=timezone.utc)


class ManualGateTests(unittest.TestCase):
    """Hidden, category overrides and dismissal blocks."""

    def test_topics_without_decisions(self) -> None:
        """Topics written before round 3, or without decisions, are not gated."""

        self.assertEqual(manual_gate(None, T), ManualGate())
        self.assertEqual(manual_gate({"name": "x", "category_override": None, "hidden": None}, T), ManualGate())
        self.assertTrue(manual_gate({}, T).may_open)

    def test_hidden_and_noise_suppress(self) -> None:
        """A hidden topic or one a user set to NOISE is suppressed."""

        self.assertTrue(manual_gate({"hidden": {"reason": "SPAM"}}, T).suppressed)
        noise = manual_gate({"category_override": {"value": "NOISE"}}, T)
        self.assertEqual((noise.suppressed, noise.scope_override, noise.may_open), (True, None, False))

    def test_scope_override(self) -> None:
        """EVENT and GENERAL set by a user replace the LLM scope."""

        self.assertEqual(manual_gate({"category_override": {"value": "EVENT"}}, T).scope_override, "EVENT")
        self.assertEqual(manual_gate({"category_override": {"value": "GENERAL"}}, T).scope_override, "GENERAL")

    def test_dismissal_block_expires(self) -> None:
        """A block holds until trend_blocked_until; naive stored times are UTC."""

        blocked = manual_gate({"trend_blocked_until": T + timedelta(days=7)}, T)
        self.assertEqual((blocked.blocked, blocked.may_open, blocked.suppressed), (True, False, False))
        self.assertFalse(manual_gate({"trend_blocked_until": (T - timedelta(seconds=1)).replace(tzinfo=None)}, T).blocked)

    def test_dismissed_by_user(self) -> None:
        """Only trends a user dismissed are protected from runs."""

        self.assertTrue(dismissed_by_user({"dismissed_by": "USER"}))
        self.assertFalse(dismissed_by_user({"status": "DISMISSED"}))
        self.assertFalse(dismissed_by_user(None))


if __name__ == "__main__":
    unittest.main()
