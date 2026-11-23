"""Compare the LLM topic scope with a human review of `scope-audit.csv` (v0.4 round 0).

Usage: python3 -I experiments/trend-detection/scope_review.py <reviewed scope-audit.csv>

The reviewer fills `review_scope` with EVENT, GENERAL or NOISE; empty rows are skipped. LLM scopes from
analyses before topic-analysis-v5 (COMMERCIAL, CHITCHAT) count as NOISE.
Prints the confusion matrix (rows: human, columns: LLM), the precision and recall of the LLM's GENERAL
label, and the benchmark-event topics the LLM scoped GENERAL, which a GENERAL block would lose.
"""

from __future__ import annotations

import csv
import sys
from collections import Counter
from pathlib import Path

SCOPES = ("EVENT", "GENERAL", "NOISE")
LEGACY_NOISE = frozenset({"COMMERCIAL", "CHITCHAT"})


def load(path: Path) -> list[dict[str, str]]:
    """Read reviewed rows.

    Args:
        path: Reviewed `scope-audit.csv`.

    Returns:
        Rows with a non-empty `review_scope`.

    Raises:
        ValueError: A review value is not a known scope.
    """

    with path.open(encoding="utf-8", newline="") as handle:
        rows = [row for row in csv.DictReader(handle) if row.get("review_scope", "").strip()]
    for row in rows:
        row["review_scope"] = row["review_scope"].strip().upper()
        if row.get("scope") in LEGACY_NOISE:
            row["scope"] = "NOISE"
        if row["review_scope"] not in SCOPES:
            raise ValueError(f"unknown review_scope {row['review_scope']!r} for topic {row['topic_id']}")
    return rows


def summarize(rows: list[dict[str, str]]) -> dict:
    """Confusion counts and GENERAL precision/recall.

    Args:
        rows: Reviewed rows.

    Returns:
        `matrix` keyed by (human, llm), `general_precision`, `general_recall` (None without support),
        and `events_scoped_general`: benchmark-event topics the LLM scoped GENERAL.
    """

    matrix = Counter((row["review_scope"], row["scope"] or "NONE") for row in rows)
    llm_general = sum(count for (_human, llm), count in matrix.items() if llm == "GENERAL")
    human_general = sum(count for (human, _llm), count in matrix.items() if human == "GENERAL")
    both = matrix[("GENERAL", "GENERAL")]
    return {
        "matrix": matrix,
        "general_precision": round(both / llm_general, 3) if llm_general else None,
        "general_recall": round(both / human_general, 3) if human_general else None,
        "events_scoped_general": [row["topic"] for row in rows if row.get("event") and row["scope"] == "GENERAL"],
    }


def main(argv: list[str]) -> int:
    """Print the review summary; returns a process exit code."""

    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    try:
        rows = load(Path(argv[1]))
    except (OSError, ValueError) as error:
        print(f"cannot read review: {error}", file=sys.stderr)
        return 1
    result = summarize(rows)
    columns = [*SCOPES, "NONE"]
    print(f"{len(rows)} reviewed topics (rows: human, columns: LLM)")
    print("human \\ llm".ljust(12) + "".join(column.rjust(12) for column in columns))
    for human in SCOPES:
        print(human.ljust(12) + "".join(str(result["matrix"][(human, column)]).rjust(12) for column in columns))
    print(f"GENERAL precision: {result['general_precision']}, recall: {result['general_recall']}")
    print("Benchmark-event topics scoped GENERAL:", result["events_scoped_general"] or "none")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
