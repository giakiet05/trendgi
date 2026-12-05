"""Deterministic checks of the topic naming rules (v0.9.1 plan 3.17).

A topic name is also the name of its trends, so it must name one thing in a stable, readable way. These checks
cover the mechanical rules only (rules 2 and 3 of the plan); whether a name is accurate or stable is judged by
reviewing samples, not here.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

CONJUNCTION = "CONJUNCTION"
LIST_COMMA = "LIST_COMMA"
COLON = "COLON"
BANNED_PREFIX = "BANNED_PREFIX"
RULES = (CONJUNCTION, LIST_COMMA, COLON, BANNED_PREFIX)

# Openers that announce a container ("Các ...", "Tin tức ...") or a framing ("Vụ ...", "Diễn biến ...")
# instead of naming the event itself.
BANNED_PREFIXES = ("vụ", "các", "tin tức", "tin", "diễn biến", "không khí", "nghi vấn")

_CONJUNCTION_RE = re.compile(r"(?<!\w)và(?!\w)", re.IGNORECASE)
# A comma between two digits is a Vietnamese decimal separator ("2,5 tỷ"), not a list.
_LIST_COMMA_RE = re.compile(r"(?<!\d),|,(?!\d)")


def name_violations(name: str) -> tuple[str, ...]:
    """Return the naming rules a topic name breaks.

    Args:
        name: Topic name as shown to users.

    Returns:
        Violated rule codes in `RULES` order; empty when the name passes every check.
    """

    text = " ".join(name.split())
    lowered = text.casefold()
    found = set()
    if _CONJUNCTION_RE.search(text):
        found.add(CONJUNCTION)
    if _LIST_COMMA_RE.search(text):
        found.add(LIST_COMMA)
    if ":" in text:
        found.add(COLON)
    if any(lowered == prefix or lowered.startswith(prefix + " ") for prefix in BANNED_PREFIXES):
        found.add(BANNED_PREFIX)
    return tuple(rule for rule in RULES if rule in found)


@dataclass(frozen=True)
class NamingReport:
    """Rule compliance of a set of names.

    Attributes:
        total: Number of names checked.
        violating: Names breaking at least one rule.
        per_rule: Number of names breaking each rule.
        examples: `(name, violations)` of every violating name, in input order.
    """

    total: int
    violating: int
    per_rule: dict[str, int]
    examples: Sequence[tuple[str, tuple[str, ...]]]

    @property
    def violation_rate(self) -> float:
        """Return the share of names breaking at least one rule, 0.0 for an empty set."""

        return self.violating / self.total if self.total else 0.0


def naming_report(names: Iterable[str]) -> NamingReport:
    """Check many names at once.

    Args:
        names: Topic names; blank names are skipped.

    Returns:
        Aggregate compliance with per-rule counts.
    """

    checked = [name for name in names if name and name.strip()]
    examples = [(name, found) for name in checked if (found := name_violations(name))]
    per_rule = Counter(rule for _, found in examples for rule in found)
    return NamingReport(len(checked), len(examples), {rule: per_rule.get(rule, 0) for rule in RULES}, examples)
