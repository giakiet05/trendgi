"""Deterministic checks of topic and trend analyses against reference cards (plan v0.9 section 3.4 step 2).

No LLM is involved. For each analysis output the script checks:

- the title (trend) or name (topic) contains an alias of the card's primary entity (`must_mention[0]`);
- every `must_mention` entity appears in the title/name or the summary (a reader sees them together, and
  trend summaries describe developments under a title that already names the story);
- the title/name length in Vietnamese syllables lies inside the target range;
- each list field has a count inside the range the prompt asks for.

Entity checks need a reference card, so they only run when the output carries a `card_label` (or, without
that field, a `label`) that has a card.
Length and count checks run on every output.

Input is JSONL, one analysis per line:

    {"item_id": "...", "kind": "trend", "label": "ecco", "flagged": false,
     "output": {"title": "...", "summary": "...", "key_events": [...], "entities": [...], "recommendations": [...]}}

`kind` is `topic` or `trend`; `label` is a card key or null (noise, unmapped); `flagged` marks topics whose
Decisions answer was INCOHERENT or NOISE, which store empty lists by design (ADR-0039), so their list counts
are not checked. A record without `output` is checked on its `stored_output`, so a replay dump of
`dump_inputs.py` can be passed as is. Usage:

    python checks.py --references ../ground-truth/sets/trend-labels-20261127/references.json \
        --outputs outputs.jsonl --report checks.json
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass

logging.basicConfig(level=logging.INFO, format='{"time":"%(asctime)s","level":"%(levelname)s","msg":"%(message)s"}')
logger = logging.getLogger("analysis_checks")

# Target title/name length in syllables (plan 3.4 step 7). Vietnamese writes one syllable per space-separated token.
TITLE_SYLLABLES = (8, 20)

# Count ranges the prompts ask for (topic-analysis-v6, trend-analysis-v4); (min, max) inclusive.
LIST_RANGES: Mapping[str, Mapping[str, tuple[int, int]]] = {
    "topic": {"key_points": (3, 5), "search_queries": (1, 3)},
    "trend": {"key_events": (3, 5), "entities": (0, 8), "recommendations": (2, 4)},
}
TITLE_FIELD = {"topic": "name", "trend": "title"}


@dataclass(frozen=True)
class CheckResult:
    """Outcome of the deterministic checks for one analysis output.

    Attributes:
        item_id: Topic or trend ID.
        kind: `topic` or `trend`.
        label: Reference card key, or None when the output has no card.
        title_syllables: Syllable count of the title/name.
        title_length_ok: Whether the syllable count is inside `TITLE_SYLLABLES`.
        title_has_primary: Whether the title/name contains an alias of the primary entity; None without a card.
        missing_entities: Entities of `must_mention` absent from both title/name and summary; None without a card.
        list_counts: Field -> item count.
        list_counts_ok: Whether every list count is inside its range; None for flagged topics.
    """

    item_id: str
    kind: str
    label: str | None
    title_syllables: int
    title_length_ok: bool
    title_has_primary: bool | None
    missing_entities: list[str] | None
    list_counts: dict[str, int]
    list_counts_ok: bool | None


def normalize(text: str) -> str:
    """Fold text for alias matching: Unicode NFC, case-folded, whitespace collapsed.

    NFC matters because posts and model outputs mix precomposed and combining Vietnamese diacritics.
    The old (`hoà`) and new (`hòa`) tone placements are distinct NFC strings, so cards list both when needed.
    """

    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def syllables(text: str) -> int:
    """Count Vietnamese syllables as space-separated tokens that contain a letter or digit."""

    return sum(1 for token in text.split() if any(ch.isalnum() for ch in token))


def mentions(text: str, aliases: Iterable[str]) -> bool:
    """Return whether any alias occurs in the text after normalization."""

    folded = normalize(text)
    return any(normalize(alias) in folded for alias in aliases)


def check_output(record: Mapping[str, object], cards: Mapping[str, Mapping[str, object]]) -> CheckResult:
    """Run every deterministic check on one analysis record.

    Args:
        record: One input line (`item_id`, `kind`, `label`, `flagged`, `output`).
        cards: Reference cards keyed by label.

    Returns:
        The check outcome.

    Raises:
        ValueError: When `kind` is unknown or the output lacks its title field.
    """

    kind = str(record.get("kind"))
    if kind not in TITLE_FIELD:
        raise ValueError(f"unknown kind {kind!r} for item {record.get('item_id')!r}")
    # Replay dumps (dump_inputs.py) carry the series' own analysis as `stored_output`.
    output = record.get("output") or record.get("stored_output") or {}
    if not isinstance(output, Mapping) or TITLE_FIELD[kind] not in output:
        raise ValueError(f"item {record.get('item_id')!r} has no {TITLE_FIELD[kind]!r} in its output")

    title = str(output.get(TITLE_FIELD[kind]) or "")
    summary = str(output.get("summary") or "")
    count = syllables(title)

    # `card_label` (replay dumps and runs) holds container topics to no card; plain inputs fall back to `label`.
    label = record["card_label"] if "card_label" in record else record.get("label")
    card = cards.get(str(label)) if label else None
    title_has_primary: bool | None = None
    missing_entities: list[str] | None = None
    if card is not None:
        entities: Sequence[Mapping[str, object]] = card["must_mention"]  # type: ignore[assignment]
        title_has_primary = mentions(title, entities[0]["aliases"])  # type: ignore[arg-type]
        missing_entities = [str(entity["name"]) for entity in entities if not mentions(f"{title}\n{summary}", entity["aliases"])]  # type: ignore[arg-type]

    counts = {field: len(output.get(field) or []) for field in LIST_RANGES[kind]}
    counts_ok: bool | None = None
    if not record.get("flagged"):
        counts_ok = all(low <= counts[field] <= high for field, (low, high) in LIST_RANGES[kind].items())

    return CheckResult(
        item_id=str(record.get("item_id")),
        kind=kind,
        label=str(label) if label else None,
        title_syllables=count,
        title_length_ok=TITLE_SYLLABLES[0] <= count <= TITLE_SYLLABLES[1],
        title_has_primary=title_has_primary,
        missing_entities=missing_entities,
        list_counts=counts,
        list_counts_ok=counts_ok,
    )


def summarize(results: Sequence[CheckResult]) -> dict[str, dict[str, object]]:
    """Aggregate pass rates per kind; checks that did not apply (None) are left out of their denominator.

    Args:
        results: Per-output check outcomes.

    Returns:
        Kind -> {outputs, title_length_ok, title_has_primary, entities_complete, list_counts_ok}, each rate as
        `{"pass": n, "of": m}`.
    """

    def rate(values: Iterable[bool | None]) -> dict[str, int]:
        applied = [value for value in values if value is not None]
        return {"pass": sum(applied), "of": len(applied)}

    report: dict[str, dict[str, object]] = {}
    for kind in TITLE_FIELD:
        rows = [result for result in results if result.kind == kind]
        if not rows:
            continue
        report[kind] = {
            "outputs": len(rows),
            "title_length_ok": rate(row.title_length_ok for row in rows),
            "title_has_primary": rate(row.title_has_primary for row in rows),
            "entities_complete": rate(None if row.missing_entities is None else not row.missing_entities for row in rows),
            "list_counts_ok": rate(row.list_counts_ok for row in rows),
        }
    return report


def load_jsonl(path: str) -> list[dict[str, object]]:
    """Read a JSONL file, skipping blank lines.

    Raises:
        ValueError: When a line is not valid JSON (the line number is in the message).
    """

    rows: list[dict[str, object]] = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number}: invalid JSON: {exc}") from exc
    return rows


def main(argv: Sequence[str] | None = None) -> int:
    """Run the checks from the command line and write the report as JSON."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--references", required=True, help="references.json with the reference cards")
    parser.add_argument("--outputs", required=True, help="JSONL of analysis outputs")
    parser.add_argument("--report", required=True, help="where to write the JSON report")
    args = parser.parse_args(argv)

    with open(args.references, encoding="utf-8") as handle:
        cards = json.load(handle)["cards"]
    records = load_jsonl(args.outputs)
    results = [check_output(record, cards) for record in records]
    report = {"summary": summarize(results), "items": [asdict(result) for result in results]}
    with open(args.report, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    logger.info("checked %d outputs, report at %s", len(results), args.report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
