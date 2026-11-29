"""Quality assurance, final assembly, stability scoring, and blind review export for trend labels.

Standard-library only. Operates on exported texts, batch checkpoints, optional manual/QA
corrections, and stability re-label outputs inside a set directory (e.g.
`sets/trend-labels-20261127/`).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import random
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from trend_taxonomy import (
    ALL_LABELS,
    NOISE_LABEL,
    PROMPT_VERSION,
    TREND_LABELS,
    compile_regex_rules,
    match_regex_rules,
    sorted_ids_sha256,
    validate_label_item,
    vn_date_string,
)

logger = logging.getLogger("ground_truth.qa_trend_labels")

# Blind review columns MUST NEVER contain LLM label, unsure, reason, or regex_matches.
BLIND_REVIEW_COLUMNS: tuple[str, ...] = (
    "review_id",
    "content_item_id",
    "source",
    "channel",
    "published_at",
    "title",
    "text",
    "transcript",
    "tags",
    "reviewer_label",
    "reviewer_unsure",
    "reviewer_note",
)
REVIEW_KEY_COLUMNS: tuple[str, ...] = (
    "review_id",
    "content_item_id",
    "stratum",
    "priority_reason",
    "llm_label",
    "llm_unsure",
    "llm_reason",
    "corrected",
    "regex_matches",
)


def read_jsonl(path: Path) -> list[dict]:
    """Read a UTF-8 JSON Lines file into a list of dicts.

    Args:
        path: Path to `.jsonl` file.

    Returns:
        List of parsed JSON objects.
    """

    rows: list[dict] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if stripped:
                rows.append(json.loads(stripped))
    return rows


def load_batch_predictions(batches_dir: Path) -> dict[str, dict[str, object]]:
    """Load and validate all completed batch checkpoint files from `batches_dir`.

    Args:
        batches_dir: Directory containing `batch_*.json` files.

    Returns:
        Mapping from `content_item_id` to normalized prediction dict.

    Raises:
        ValueError: A prediction fails schema validation or duplicates an ID inconsistently.
    """

    predictions: dict[str, dict[str, object]] = {}
    for path in sorted(batches_dir.glob("batch_*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        items = payload.get("items") if isinstance(payload, Mapping) else payload
        if not isinstance(items, list):
            raise ValueError(f"{path.name}: expected list of items")
        for raw in items:
            normalized, error = validate_label_item(raw)
            if error is not None or normalized is None:
                raise ValueError(f"{path.name}: invalid item ({error})")
            item_id = str(normalized["content_item_id"])
            if item_id in predictions:
                raise ValueError(f"{path.name}: duplicate content_item_id {item_id}")
            predictions[item_id] = normalized
    return predictions


def load_batch_predictions_from_dirs(batches_dirs: Sequence[Path]) -> dict[str, dict[str, object]]:
    """Merge validated batch checkpoints from several directories.

    Used when one annotator's batches were written to more than one directory (for example an
    agent run and an API run of the same model).

    Args:
        batches_dirs: Directories containing `batch_*.json` files.

    Returns:
        Mapping from `content_item_id` to normalized prediction dict.

    Raises:
        ValueError: A directory is missing, a prediction is invalid, or an ID appears in two directories.
    """

    merged: dict[str, dict[str, object]] = {}
    for batches_dir in batches_dirs:
        if not batches_dir.is_dir():
            raise ValueError(f"batches directory not found: {batches_dir}")
        predictions = load_batch_predictions(batches_dir)
        overlap = merged.keys() & predictions.keys()
        if overlap:
            raise ValueError(f"{batches_dir.name}: {len(overlap)} content_item_ids already loaded from another directory")
        merged.update(predictions)
        logger.info("loaded batch predictions dir=%s count=%d", batches_dir.name, len(predictions))
    return merged


def load_corrections(corrections_path: Path) -> dict[str, dict[str, object]]:
    """Load Step 5 QA corrections (if file exists), keeping the latest entry per `content_item_id`.

    Each line in `corrections.jsonl` must specify `content_item_id`, `label`, `unsure`, `reason`,
    and optional `original_label` / `correction_note`.

    Args:
        corrections_path: Path to `.work/corrections.jsonl`.

    Returns:
        Mapping from `content_item_id` to validated correction dict.

    Raises:
        ValueError: A correction line fails schema validation.
    """

    if not corrections_path.exists():
        return {}
    corrections: dict[str, dict[str, object]] = {}
    for row in read_jsonl(corrections_path):
        normalized, error = validate_label_item(row)
        if error is not None or normalized is None:
            raise ValueError(f"invalid correction row: {error}")
        normalized["original_label"] = row.get("original_label")
        normalized["correction_note"] = row.get("correction_note")
        corrections[str(normalized["content_item_id"])] = normalized
    return corrections


def assemble_final_labels(
    texts: Sequence[Mapping[str, object]],
    predictions: Mapping[str, Mapping[str, object]],
    corrections: Mapping[str, Mapping[str, object]],
    *,
    annotator: str,
) -> list[dict[str, object]]:
    """Merge texts, raw LLM predictions, and QA corrections into the exact `labels.jsonl` schema.

    Args:
        texts: Exported corpus documents sorted by `content_item_id`.
        predictions: Raw LLM predictions covering every document in `texts`.
        corrections: QA corrections overriding raw predictions (`corrected: true`).
        annotator: Single model identifier stored in every record.

    Returns:
        List of final label records in the exact format required by section 5.

    Raises:
        ValueError: Missing or extra `content_item_id`s relative to `texts`.
    """

    expected_ids = {str(doc["content_item_id"]) for doc in texts}
    pred_ids = set(predictions.keys())
    if expected_ids != pred_ids:
        missing = sorted(expected_ids - pred_ids)
        extra = sorted(pred_ids - expected_ids)
        raise ValueError(
            f"prediction coverage mismatch: missing={len(missing)} (sample {missing[:5]}), "
            f"extra={len(extra)} (sample {extra[:5]})"
        )

    final_rows: list[dict[str, object]] = []
    for doc in texts:
        item_id = str(doc["content_item_id"])
        raw = predictions[item_id]
        corr = corrections.get(item_id)
        if corr is not None and (
            corr["label"] != raw["label"] or bool(corr["unsure"]) != bool(raw["unsure"])
        ):
            chosen = corr
            corrected = True
        else:
            chosen = raw
            corrected = False
        final_rows.append(
            {
                "content_item_id": item_id,
                "label": str(chosen["label"]),
                "unsure": bool(chosen["unsure"]),
                "reason": str(chosen["reason"]),
                "annotator": annotator,
                "source": str(doc["source"]),
                "published_at": doc.get("published_at"),
                "corrected": corrected,
            }
        )
    return final_rows


def compute_regex_mismatches(
    labels: Sequence[Mapping[str, object]],
    regex_hits_by_id: Mapping[str, Sequence[str]],
) -> tuple[dict[str, dict[str, int]], dict[str, list[str]], dict[str, list[str]]]:
    """Cross-check assigned labels against regex pre-screen matches per trend label.

    For each trend label `X`:
    - `both`: regex matched `X` AND label == `X`.
    - `regex_only`: regex matched `X` BUT label != `X`.
    - `llm_only`: label == `X` BUT regex did NOT match `X`.

    Args:
        labels: Label records (`content_item_id`, `label`).
        regex_hits_by_id: Mapping from `content_item_id` to matching regex trend labels.

    Returns:
        Tuple `(summary_per_label, regex_only_ids_by_label, llm_only_ids_by_label)`.
    """

    summary = {label: {"both": 0, "regex_only": 0, "llm_only": 0} for label in TREND_LABELS}
    regex_only_ids: dict[str, list[str]] = {label: [] for label in TREND_LABELS}
    llm_only_ids: dict[str, list[str]] = {label: [] for label in TREND_LABELS}

    for row in labels:
        item_id = str(row["content_item_id"])
        assigned = str(row["label"])
        hits = set(regex_hits_by_id.get(item_id, ()))
        for trend in TREND_LABELS:
            in_regex = trend in hits
            is_assigned = assigned == trend
            if in_regex and is_assigned:
                summary[trend]["both"] += 1
            elif in_regex and not is_assigned:
                summary[trend]["regex_only"] += 1
                regex_only_ids[trend].append(item_id)
            elif not in_regex and is_assigned:
                summary[trend]["llm_only"] += 1
                llm_only_ids[trend].append(item_id)

    return summary, regex_only_ids, llm_only_ids


def compute_daily_curves(
    labels: Sequence[Mapping[str, object]],
) -> dict[str, dict[str, int]]:
    """Aggregate per-day (UTC+7 Vietnam date) document counts for every label.

    Documents with `published_at: null` are counted under the key `"unknown"`.

    Args:
        labels: Final label records (`label`, `published_at`).

    Returns:
        Nested dict `{label: {date_str: count}}` with dates sorted chronologically.
    """

    raw: dict[str, Counter[str]] = {label: Counter() for label in ALL_LABELS}
    for row in labels:
        label = str(row["label"])
        day = vn_date_string(row.get("published_at") if isinstance(row.get("published_at"), str) else None)
        raw[label][day or "unknown"] += 1
    return {label: dict(sorted(counts.items())) for label, counts in raw.items()}


def select_stability_sample_ids(
    content_item_ids: Sequence[str],
    *,
    fraction: float = 0.02,
    seed: int = 20261127,
) -> list[str]:
    """Deterministically draw a uniform random sample of IDs for stability re-labeling.

    Args:
        content_item_ids: Complete corpus `content_item_id`s.
        fraction: Share of documents to re-label (default 0.02 = 2%).
        seed: Fixed PRNG seed.

    Returns:
        Sorted list of sampled `content_item_id`s.

    Raises:
        ValueError: Invalid fraction or empty corpus.
    """

    if not content_item_ids:
        raise ValueError("cannot sample from empty corpus")
    if not 0.0 < fraction <= 1.0:
        raise ValueError("fraction must be in (0, 1]")
    ordered = sorted(content_item_ids)
    k = max(1, round(len(ordered) * fraction))
    rng = random.Random(seed)
    return sorted(rng.sample(ordered, k))


def compute_stability_metrics(
    first_pass: Mapping[str, Mapping[str, object]],
    second_pass: Mapping[str, Mapping[str, object]],
) -> dict[str, object]:
    """Compute exact agreement, Cohen's kappa, and per-label agreement between two labeling passes.

    Args:
        first_pass: Initial predictions keyed by `content_item_id`.
        second_pass: Independent re-label predictions keyed by `content_item_id`.

    Returns:
        Metrics dict including `count`, `exact_matches`, `agreement_rate`, `cohens_kappa`,
        `per_label`, and `top_disagreements`.

    Raises:
        ValueError: Empty overlap between passes.
    """

    common_ids = sorted(set(first_pass.keys()) & set(second_pass.keys()))
    if not common_ids:
        raise ValueError("no overlapping IDs between first and second pass")

    n = len(common_ids)
    exact_matches = 0
    first_counts: Counter[str] = Counter()
    second_counts: Counter[str] = Counter()
    per_label_total: Counter[str] = Counter()
    per_label_agree: Counter[str] = Counter()
    disagreement_pairs: Counter[tuple[str, str]] = Counter()
    unsure_flip = 0

    for item_id in common_ids:
        l1 = str(first_pass[item_id]["label"])
        l2 = str(second_pass[item_id]["label"])
        first_counts[l1] += 1
        second_counts[l2] += 1
        per_label_total[l1] += 1
        if l1 == l2:
            exact_matches += 1
            per_label_agree[l1] += 1
        else:
            disagreement_pairs[(l1, l2)] += 1
        if bool(first_pass[item_id]["unsure"]) != bool(second_pass[item_id]["unsure"]):
            unsure_flip += 1

    p_o = exact_matches / n
    p_e = sum((first_counts[label] / n) * (second_counts[label] / n) for label in ALL_LABELS)
    kappa = 1.0 if p_e >= 1.0 else (p_o - p_e) / (1.0 - p_e)

    per_label = {}
    for label in ALL_LABELS:
        total = per_label_total[label]
        if total > 0:
            per_label[label] = {
                "first_pass_count": total,
                "agreed": per_label_agree[label],
                "agreement_rate": round(per_label_agree[label] / total, 4),
            }

    return {
        "count": n,
        "exact_matches": exact_matches,
        "agreement_rate": round(p_o, 4),
        "cohens_kappa": round(kappa, 4),
        "unsure_flip_count": unsure_flip,
        "per_label": per_label,
        "top_disagreements": [
            {"first": pair[0], "second": pair[1], "count": count}
            for pair, count in disagreement_pairs.most_common(20)
        ],
    }


def _stable_rank(seed: int, item_id: str) -> str:
    """Deterministic tie-break hash for stratified selection."""

    return hashlib.sha256(f"{seed}:{item_id}".encode("utf-8")).hexdigest()


def select_blind_review_sample(
    labels: Sequence[Mapping[str, object]],
    regex_hits_by_id: Mapping[str, Sequence[str]],
    *,
    total_target: int = 300,
    per_trend_quota: int = 15,
    seed: int = 20261127,
) -> list[dict[str, object]]:
    """Select a ~300-document stratified blind review sample prioritizing unsure and regex mismatches.

    Strategy (per section 4 step 6):
    - For each of the 14 trend labels, draw up to `per_trend_quota` (default 15) documents whose
      final label is that trend, prioritizing: (1) `unsure` AND regex mismatch, (2) `unsure`,
      (3) regex mismatch (`llm_only`), (4) normal matches, with deterministic hash ordering inside
      each priority bucket (capping `unsure`/mismatch priority to at most two-thirds of the trend
      quota when normal docs exist so the reviewer also sees typical positives).
    - Fill the remaining quota (`total_target - trend_count`) from `noise` documents, prioritizing
      `unsure` and `regex_only` (where regex hit a trend but LLM chose `noise`), plus regular
      `noise` documents across sources.
    - Shuffle the combined list with `seed` so the reviewer sees no stratum or label grouping.

    Args:
        labels: Final label records.
        regex_hits_by_id: Regex hits per `content_item_id`.
        total_target: Total sample size (default 300).
        per_trend_quota: Target count per trend label (default 15).
        seed: Fixed seed for deterministic sampling and shuffling.

    Returns:
        Shuffled list of dicts containing `content_item_id`, `stratum`, and `priority_reason`.
    """

    by_label: dict[str, list[Mapping[str, object]]] = defaultdict(list)
    for row in labels:
        by_label[str(row["label"])].append(row)

    selected: list[dict[str, object]] = []
    chosen_ids: set[str] = set()

    for trend in TREND_LABELS:
        pool = by_label.get(trend, [])
        if not pool:
            continue
        priority_rows: list[tuple[int, str, Mapping[str, object], str]] = []
        normal_rows: list[tuple[str, Mapping[str, object]]] = []
        for row in pool:
            item_id = str(row["content_item_id"])
            unsure = bool(row.get("unsure"))
            hits = set(regex_hits_by_id.get(item_id, ()))
            mismatch = trend not in hits
            rank = _stable_rank(seed, item_id)
            if unsure and mismatch:
                priority_rows.append((0, rank, row, "unsure+regex_mismatch"))
            elif unsure:
                priority_rows.append((1, rank, row, "unsure"))
            elif mismatch:
                priority_rows.append((2, rank, row, "regex_mismatch"))
            else:
                normal_rows.append((rank, row))

        priority_rows.sort(key=lambda item: (item[0], item[1]))
        normal_rows.sort(key=lambda item: item[0])

        quota = min(per_trend_quota, len(pool))
        # Reserve at least one-third of each trend's review quota for regular positives when available.
        max_priority = quota if not normal_rows else min(len(priority_rows), max(1, (quota * 2) // 3))
        picked_priority = priority_rows[:max_priority]
        remaining = quota - len(picked_priority)
        picked_normal = normal_rows[:remaining]
        if len(picked_priority) + len(picked_normal) < quota:
            extra_needed = quota - (len(picked_priority) + len(picked_normal))
            picked_priority.extend(priority_rows[max_priority : max_priority + extra_needed])

        for _, _, row, reason in picked_priority:
            item_id = str(row["content_item_id"])
            chosen_ids.add(item_id)
            selected.append({"content_item_id": item_id, "stratum": trend, "priority_reason": reason})
        for _, row in picked_normal:
            item_id = str(row["content_item_id"])
            chosen_ids.add(item_id)
            selected.append({"content_item_id": item_id, "stratum": trend, "priority_reason": "regular"})

    noise_quota = max(0, total_target - len(selected))
    noise_pool = [row for row in by_label.get(NOISE_LABEL, []) if str(row["content_item_id"]) not in chosen_ids]
    noise_priority: list[tuple[int, str, Mapping[str, object], str]] = []
    noise_regular: list[tuple[str, Mapping[str, object]]] = []
    for row in noise_pool:
        item_id = str(row["content_item_id"])
        unsure = bool(row.get("unsure"))
        hits = regex_hits_by_id.get(item_id, ())
        rank = _stable_rank(seed, item_id)
        if unsure and hits:
            noise_priority.append((0, rank, row, "unsure+regex_hit"))
        elif unsure:
            noise_priority.append((1, rank, row, "unsure"))
        elif hits:
            noise_priority.append((2, rank, row, "regex_hit_noise"))
        else:
            noise_regular.append((rank, row))

    noise_priority.sort(key=lambda item: (item[0], item[1]))
    noise_regular.sort(key=lambda item: item[0])

    # Balance noise review: up to two-thirds high-signal (unsure / regex-hit), remainder random noise.
    max_noise_priority = min(len(noise_priority), (noise_quota * 2) // 3)
    picked_noise_prio = noise_priority[:max_noise_priority]
    picked_noise_reg = noise_regular[: noise_quota - len(picked_noise_prio)]
    if len(picked_noise_prio) + len(picked_noise_reg) < noise_quota:
        extra = noise_quota - (len(picked_noise_prio) + len(picked_noise_reg))
        picked_noise_prio.extend(noise_priority[max_noise_priority : max_noise_priority + extra])

    for _, _, row, reason in picked_noise_prio:
        selected.append({"content_item_id": str(row["content_item_id"]), "stratum": NOISE_LABEL, "priority_reason": reason})
    for _, row in picked_noise_reg:
        selected.append({"content_item_id": str(row["content_item_id"]), "stratum": NOISE_LABEL, "priority_reason": "regular"})

    rng = random.Random(seed)
    rng.shuffle(selected)
    return selected


def write_blind_review_files(
    set_dir: Path,
    sampled: Sequence[Mapping[str, object]],
    texts_by_id: Mapping[str, Mapping[str, object]],
    labels_by_id: Mapping[str, Mapping[str, object]],
    regex_hits_by_id: Mapping[str, Sequence[str]],
) -> None:
    """Write blind `review.csv` (no LLM predictions) and private `review-key.csv`.

    Args:
        set_dir: Set directory (`sets/trend-labels-20261127`).
        sampled: Output of `select_blind_review_sample`.
        texts_by_id: Exported text records keyed by `content_item_id`.
        labels_by_id: Final label records keyed by `content_item_id`.
        regex_hits_by_id: Regex matches keyed by `content_item_id`.
    """

    review_path = set_dir / "review.csv"
    key_path = set_dir / "review-key.csv"

    with (
        review_path.open("w", encoding="utf-8", newline="") as review_file,
        key_path.open("w", encoding="utf-8", newline="") as key_file,
    ):
        review_writer = csv.DictWriter(review_file, fieldnames=BLIND_REVIEW_COLUMNS)
        key_writer = csv.DictWriter(key_file, fieldnames=REVIEW_KEY_COLUMNS)
        review_writer.writeheader()
        key_writer.writeheader()

        for review_id, entry in enumerate(sampled, start=1):
            item_id = str(entry["content_item_id"])
            doc = texts_by_id[item_id]
            lbl = labels_by_id[item_id]
            tags = doc.get("tags") or []
            tags_str = ", ".join(str(t) for t in tags) if isinstance(tags, Sequence) else ""

            review_writer.writerow(
                {
                    "review_id": review_id,
                    "content_item_id": item_id,
                    "source": doc.get("source") or "",
                    "channel": doc.get("channel") or "",
                    "published_at": doc.get("published_at") or "",
                    "title": doc.get("title") or "",
                    "text": (doc.get("text") or "")[:2000],
                    "transcript": (doc.get("transcript") or "")[:1500],
                    "tags": tags_str,
                    "reviewer_label": "",
                    "reviewer_unsure": "",
                    "reviewer_note": "",
                }
            )
            key_writer.writerow(
                {
                    "review_id": review_id,
                    "content_item_id": item_id,
                    "stratum": entry["stratum"],
                    "priority_reason": entry["priority_reason"],
                    "llm_label": lbl["label"],
                    "llm_unsure": int(bool(lbl["unsure"])),
                    "llm_reason": lbl["reason"],
                    "corrected": int(bool(lbl["corrected"])),
                    "regex_matches": ",".join(regex_hits_by_id.get(item_id, ())),
                }
            )


def render_qa_markdown(
    *,
    labels: Sequence[Mapping[str, object]],
    texts_by_id: Mapping[str, Mapping[str, object]],
    mismatch_summary: Mapping[str, Mapping[str, int]],
    daily_curves: Mapping[str, Mapping[str, int]],
    stability_metrics: Mapping[str, object] | None,
    corrections_summary: Mapping[str, object],
    review_sample: Sequence[Mapping[str, object]],
    model_name: str,
    notes_markdown: str = "",
) -> str:
    """Render the Step 5 QA report (`qa.md`) in concise Markdown.

    Args:
        labels: Final label records.
        texts_by_id: Exported corpus documents keyed by `content_item_id`.
        mismatch_summary: Output of `compute_regex_mismatches`.
        daily_curves: Output of `compute_daily_curves`.
        stability_metrics: Output of `compute_stability_metrics`, or None if not yet run.
        corrections_summary: Counts and breakdown of QA corrections applied.
        review_sample: Selected blind review items.
        model_name: Annotator model identifier.
        notes_markdown: Optional extra qualitative audit observations.

    Returns:
        Complete Markdown report text.
    """

    total = len(labels)
    label_counts = Counter(str(row["label"]) for row in labels)
    window_counts = Counter(
        str(row["label"]) for row in labels if texts_by_id[str(row["content_item_id"])].get("in_backtest_window")
    )
    unsure_counts = Counter(str(row["label"]) for row in labels if row.get("unsure"))
    corrected_counts = Counter(str(row["label"]) for row in labels if row.get("corrected"))
    source_by_label: dict[str, Counter[str]] = defaultdict(Counter)
    for row in labels:
        source_by_label[str(row["label"])][str(row["source"])] += 1

    lines: list[str] = [
        "# Quality Assurance Report: `trend-labels-20261127`",
        "",
        f"- **Annotator model:** `{model_name}` (single model across full corpus)",
        f"- **Total documents labeled:** {total:,} ({sum(window_counts.values()):,} in backtest window)",
        f"- **Total `unsure: true`:** {sum(unsure_counts.values()):,} ({sum(unsure_counts.values()) / total:.2%})",
        f"- **Total QA corrections (`corrected: true`):** {sum(corrected_counts.values()):,}",
        "",
        "## 1. Label Distribution",
        "",
        "| Label | Total | Share | Backtest window | Unsure | Corrected | Top sources |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for label in ALL_LABELS:
        count = label_counts.get(label, 0)
        win = window_counts.get(label, 0)
        uns = unsure_counts.get(label, 0)
        cor = corrected_counts.get(label, 0)
        top_src = ", ".join(f"{src}:{n}" for src, n in source_by_label[label].most_common(3))
        lines.append(
            f"| `{label}` | {count:,} | {count / total:.2%} | {win:,} | {uns:,} | {cor:,} | {top_src or '-'} |"
        )

    lines.extend(
        [
            "",
            "## 2. Regex Cross-Check Discrepancies",
            "",
            "| Label | Both (regex & LLM) | Regex only (LLM != X) | LLM only (no regex) | Total LLM |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    total_both = total_ro = total_lo = 0
    for trend in TREND_LABELS:
        row = mismatch_summary[trend]
        both, ro, lo = row["both"], row["regex_only"], row["llm_only"]
        total_both += both
        total_ro += ro
        total_lo += lo
        lines.append(f"| `{trend}` | {both:,} | {ro:,} | {lo:,} | {both + lo:,} |")
    lines.append(f"| **Total (14 trends)** | **{total_both:,}** | **{total_ro:,}** | **{total_lo:,}** | **{total_both + total_lo:,}** |")

    lines.extend(
        [
            "",
            "### QA Corrections Applied",
            "",
            f"- Inspected discrepancies and anomalous-date items; applied **{corrections_summary.get('applied', 0):,}** corrections (`corrected: true`).",
        ]
    )
    transitions = corrections_summary.get("transitions") or []
    if transitions:
        lines.extend(["", "| Original label | Corrected label | Count |", "| --- | --- | ---: |"])
        for entry in transitions:
            lines.append(f"| `{entry['from']}` | `{entry['to']}` | {entry['count']:,} |")

    if notes_markdown.strip():
        lines.extend(["", notes_markdown.strip()])

    lines.extend(
        [
            "",
            "## 3. Daily Curves per Trend (UTC+7 Vietnam Time)",
            "",
        ]
    )
    for trend in TREND_LABELS:
        curve = daily_curves.get(trend, {})
        if not curve:
            lines.append(f"- `{trend}`: 0 documents")
            continue
        known_days = [(day, n) for day, n in curve.items() if day != "unknown"]
        peak_day, peak_n = max(known_days, key=lambda pair: pair[1]) if known_days else ("unknown", 0)
        span = f"{known_days[0][0]} .. {known_days[-1][0]}" if known_days else "unknown"
        compact = ", ".join(f"{day[5:] if len(day) == 10 else day}:{n}" for day, n in curve.items())
        lines.append(f"- **`{trend}`** (total {sum(curve.values()):,}, span {span}, peak {peak_day} = {peak_n}): {compact}")

    lines.extend(["", "## 4. Stability Re-labeling (2% Random Sample, Fresh Session)", ""])
    if stability_metrics is None:
        lines.append("Stability re-labeling has not been run yet.")
    else:
        lines.extend(
            [
                f"- **Sample size:** {stability_metrics['count']:,} documents (2%, seed `20261127`)",
                f"- **Exact label agreement:** {stability_metrics['exact_matches']:,} / {stability_metrics['count']:,} (**{stability_metrics['agreement_rate']:.2%}**)",
                f"- **Cohen's kappa:** **{stability_metrics['cohens_kappa']:.4f}**",
                f"- **`unsure` flag flips:** {stability_metrics['unsure_flip_count']:,}",
                "",
                "| Label (pass 1) | Count | Agreed | Agreement |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for label, stats in stability_metrics["per_label"].items():
            lines.append(
                f"| `{label}` | {stats['first_pass_count']:,} | {stats['agreed']:,} | {stats['agreement_rate']:.2%} |"
            )
        disagreements = stability_metrics.get("top_disagreements") or []
        if disagreements:
            lines.extend(["", "Top pass-1 vs pass-2 disagreements:", ""])
            lines.extend(["| Pass 1 | Pass 2 | Count |", "| --- | --- | ---: |"])
            for pair in disagreements[:15]:
                lines.append(f"| `{pair['first']}` | `{pair['second']}` | {pair['count']:,} |")

    review_strata = Counter(str(item["stratum"]) for item in review_sample)
    review_reasons = Counter(str(item["priority_reason"]) for item in review_sample)
    lines.extend(
        [
            "",
            "## 5. Blind Human Review Sample (`review.csv`)",
            "",
            f"- **Sample size:** {len(review_sample):,} documents (seed `20261127`), exported without LLM labels to `review.csv` (matching key stored separately in gitignored `review-key.csv`).",
            "- **Priority mix:** " + ", ".join(f"`{k}`: {v}" for k, v in review_reasons.most_common()),
            "- **Per-stratum counts:** " + ", ".join(f"`{label}`: {review_strata.get(label, 0)}" for label in ALL_LABELS),
            "",
        ]
    )
    return "\n".join(lines)


def build_manifest(
    *,
    export_summary: Mapping[str, object],
    labels: Sequence[Mapping[str, object]],
    model_name: str,
    model_version: str,
    brief_path: str,
    brief_commit: str | None,
    stability_metrics: Mapping[str, object] | None,
    review_sample_count: int,
    seed: int,
) -> dict[str, object]:
    """Assemble the committed `manifest.json` metadata per section 5.

    Args:
        export_summary: Summary produced by `export_corpus.py`.
        labels: Final assembled label records.
        model_name: Single LLM annotator identifier.
        model_version: Detailed model/version label.
        brief_path: Repository-relative path to `trend-labels-brief.md`.
        brief_commit: Git commit hash of the brief, or None.
        stability_metrics: Stability check results, or None.
        review_sample_count: Number of rows exported to `review.csv`.
        seed: Fixed seed used for stability and blind review sampling.

    Returns:
        Manifest dictionary ready for JSON serialization.
    """

    label_counts = Counter(str(row["label"]) for row in labels)
    return {
        "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "source_database": {"container": "deploy-mongodb-1", "database": "trend_detection"},
        "query": export_summary["query"],
        "document_count": len(labels),
        "content_item_ids_sha256": sorted_ids_sha256(str(row["content_item_id"]) for row in labels),
        "backtest_window": export_summary["backtest_window"],
        "source_counts": export_summary["source_counts"],
        "model": model_name,
        "model_version": model_version,
        "batch_size": export_summary["batch_size"],
        "prompt_version": export_summary.get("prompt_version", PROMPT_VERSION),
        "prompt_sha256": export_summary["prompt_sha256"],
        "brief_path": brief_path,
        "brief_commit": brief_commit,
        "label_counts": {label: label_counts.get(label, 0) for label in ALL_LABELS},
        "unsure_count": sum(1 for row in labels if row.get("unsure")),
        "corrected_count": sum(1 for row in labels if row.get("corrected")),
        "stability_check": (
            {
                "fraction": 0.02,
                "seed": seed,
                "sample_count": stability_metrics["count"],
                "agreement_rate": stability_metrics["agreement_rate"],
                "cohens_kappa": stability_metrics["cohens_kappa"],
            }
            if stability_metrics is not None
            else None
        ),
        "blind_review": {
            "seed": seed,
            "sample_count": review_sample_count,
            "blind": True,
        },
    }


def export_mismatches_for_audit(
    set_dir: Path,
    texts_by_id: Mapping[str, Mapping[str, object]],
    labels_by_id: Mapping[str, Mapping[str, object]],
    regex_only_ids: Mapping[str, Sequence[str]],
    llm_only_ids: Mapping[str, Sequence[str]],
) -> dict[str, int]:
    """Write all `regex_only` and `llm_only` discrepancy records into `.work/mismatches.jsonl`.

    Args:
        set_dir: Set directory.
        texts_by_id: Exported document texts.
        labels_by_id: Current assembled labels.
        regex_only_ids: IDs per trend where regex matched but LLM chose another label.
        llm_only_ids: IDs per trend where LLM chose the trend but regex did not match.

    Returns:
        Counts of exported `regex_only` and `llm_only` records.
    """

    out_path = set_dir / ".work" / "mismatches.jsonl"
    ro_count = 0
    lo_count = 0
    with out_path.open("w", encoding="utf-8") as handle:
        for trend in TREND_LABELS:
            for item_id in regex_only_ids[trend]:
                doc = texts_by_id[item_id]
                lbl = labels_by_id[item_id]
                handle.write(
                    json.dumps(
                        {
                            "kind": "regex_only",
                            "trend": trend,
                            "content_item_id": item_id,
                            "llm_label": lbl["label"],
                            "unsure": lbl["unsure"],
                            "reason": lbl["reason"],
                            "source": doc["source"],
                            "channel": doc.get("channel"),
                            "published_at": doc.get("published_at"),
                            "title": doc.get("title"),
                            "text": (doc.get("text") or "")[:1200],
                            "transcript": (doc.get("transcript") or "")[:600],
                            "tags": doc.get("tags") or [],
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                ro_count += 1
            for item_id in llm_only_ids[trend]:
                doc = texts_by_id[item_id]
                lbl = labels_by_id[item_id]
                handle.write(
                    json.dumps(
                        {
                            "kind": "llm_only",
                            "trend": trend,
                            "content_item_id": item_id,
                            "llm_label": lbl["label"],
                            "unsure": lbl["unsure"],
                            "reason": lbl["reason"],
                            "source": doc["source"],
                            "channel": doc.get("channel"),
                            "published_at": doc.get("published_at"),
                            "title": doc.get("title"),
                            "text": (doc.get("text") or "")[:1200],
                            "transcript": (doc.get("transcript") or "")[:600],
                            "tags": doc.get("tags") or [],
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                lo_count += 1
    return {"regex_only": ro_count, "llm_only": lo_count}


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for QA assembly, stability preparation, and final deliverables.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Exit code (`0` on success).
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("set_dir", type=Path, help="Path to set directory (e.g. sets/trend-labels-20261127)")
    parser.add_argument(
        "--action",
        choices=("prepare-stability", "audit-dump", "build-final"),
        required=True,
        help="Operation to run.",
    )
    parser.add_argument("--model", default="gemini-4-neon", help="Annotator model identifier.")
    parser.add_argument("--model-version", default="Gemini 4 Neon (Antigravity XHigh)", help="Full model version.")
    parser.add_argument("--seed", type=int, default=20261127, help="Fixed seed for stability & review sampling.")
    parser.add_argument("--brief-commit", default="04e50c5", help="Git commit SHA of trend-labels-brief.md.")
    parser.add_argument("--notes-file", type=Path, default=None, help="Optional Markdown file with qualitative QA notes.")
    parser.add_argument(
        "--batches-dirs",
        nargs="+",
        default=["batches"],
        help="Checkpoint directories inside .work/ merged into the final labels; an ID may appear in only one.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    set_dir: Path = args.set_dir
    work_dir = set_dir / ".work"

    texts = read_jsonl(set_dir / "texts.jsonl")
    texts_by_id = {str(doc["content_item_id"]): doc for doc in texts}

    if args.action == "prepare-stability":
        sample_ids = select_stability_sample_ids(list(texts_by_id.keys()), fraction=0.02, seed=args.seed)
        batch_size = 50
        batches = [
            {"batch_id": idx, "count": len(sample_ids[off : off + batch_size]), "content_item_ids": sample_ids[off : off + batch_size]}
            for idx, off in enumerate(range(0, len(sample_ids), batch_size))
        ]
        (work_dir / "stability_batches").mkdir(parents=True, exist_ok=True)
        (work_dir / "stability_plan.json").write_text(
            json.dumps({"seed": args.seed, "fraction": 0.02, "count": len(sample_ids), "batches": batches}, indent=2) + "\n",
            encoding="utf-8",
        )
        logger.info("prepared stability sample: %d docs in %d batches", len(sample_ids), len(batches))
        return 0

    raw_preds = load_batch_predictions_from_dirs([work_dir / name for name in args.batches_dirs])
    corrections = load_corrections(work_dir / "corrections.jsonl")
    labels = assemble_final_labels(texts, raw_preds, corrections, annotator=args.model)
    labels_by_id = {str(row["content_item_id"]): row for row in labels}

    regex_path = work_dir / "regex_matches.jsonl"
    if regex_path.exists():
        regex_hits_by_id = {str(row["content_item_id"]): list(row["regex_matches"]) for row in read_jsonl(regex_path)}
    else:
        compiled = compile_regex_rules()
        regex_hits_by_id = {item_id: match_regex_rules(doc, compiled) for item_id, doc in texts_by_id.items()}

    mismatch_summary, regex_only_ids, llm_only_ids = compute_regex_mismatches(labels, regex_hits_by_id)

    if args.action == "audit-dump":
        counts = export_mismatches_for_audit(set_dir, texts_by_id, labels_by_id, regex_only_ids, llm_only_ids)
        daily = compute_daily_curves(labels)
        (work_dir / "audit_stats.json").write_text(
            json.dumps({"mismatches": mismatch_summary, "counts": counts, "daily_curves": daily}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        logger.info("dumped mismatches: regex_only=%d llm_only=%d", counts["regex_only"], counts["llm_only"])
        return 0

    # build-final
    with (set_dir / "labels.jsonl").open("w", encoding="utf-8") as handle:
        for row in labels:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    stability_dir = work_dir / "stability_batches"
    stability_metrics = None
    if stability_dir.exists() and any(stability_dir.glob("batch_*.json")):
        second_pass = load_batch_predictions(stability_dir)
        stability_metrics = compute_stability_metrics(raw_preds, second_pass)

    transition_counter: Counter[tuple[str, str]] = Counter()
    applied_corrections = 0
    for row in labels:
        if row["corrected"]:
            applied_corrections += 1
            orig = str(raw_preds[str(row["content_item_id"])]["label"])
            transition_counter[(orig, str(row["label"]))] += 1
    corrections_summary = {
        "applied": applied_corrections,
        "transitions": [
            {"from": pair[0], "to": pair[1], "count": count}
            for pair, count in transition_counter.most_common()
        ],
    }

    review_sample = select_blind_review_sample(labels, regex_hits_by_id, total_target=300, per_trend_quota=15, seed=args.seed)
    write_blind_review_files(set_dir, review_sample, texts_by_id, labels_by_id, regex_hits_by_id)

    notes_md = args.notes_file.read_text(encoding="utf-8") if args.notes_file and args.notes_file.exists() else ""
    qa_md = render_qa_markdown(
        labels=labels,
        texts_by_id=texts_by_id,
        mismatch_summary=mismatch_summary,
        daily_curves=compute_daily_curves(labels),
        stability_metrics=stability_metrics,
        corrections_summary=corrections_summary,
        review_sample=review_sample,
        model_name=args.model_version,
        notes_markdown=notes_md,
    )
    (set_dir / "qa.md").write_text(qa_md, encoding="utf-8")

    export_summary = json.loads((work_dir / "export_summary.json").read_text(encoding="utf-8"))
    manifest = build_manifest(
        export_summary=export_summary,
        labels=labels,
        model_name=args.model,
        model_version=args.model_version,
        brief_path="experiments/ground-truth/trend-labels-brief.md",
        brief_commit=args.brief_commit,
        stability_metrics=stability_metrics,
        review_sample_count=len(review_sample),
        seed=args.seed,
    )
    (set_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    logger.info(
        "built final deliverables: %d labels, %d corrected, %d blind review rows",
        len(labels),
        applied_corrections,
        len(review_sample),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
