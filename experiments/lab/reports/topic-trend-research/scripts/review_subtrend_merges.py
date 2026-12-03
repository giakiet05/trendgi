"""Audit every seed-42 satellite merge using immutable corpus, graph, and label caches."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import numpy as np
from scipy import sparse
from trend_processor.processing import graph_clustering as production_graph

sys.path.insert(0, "/gt")
from trend_scoring import parse_labels  # noqa: E402
from subtrend_candidates import merge_same_story  # noqa: E402


def file_hash(path: Path) -> str:
    """Stream a SHA-256 source or corpus fingerprint; propagate filesystem errors."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_text(text: str) -> str:
    """Return the candidate's NFC/casefold/whitespace text identity."""

    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def find_label_cache(work: Path, manifest: dict[str, str], config: dict[str, Any], graph_hash: str, seed: int) -> Path:
    """Locate an existing baseline label cache with matching source, config, corpus, and seed.

    Args:
        work: Offline report directory mounted at /work.
        manifest: SHA-256 values of the three exported corpus files.
        config: Exact production ValleyCarveConfig representation.
        graph_hash: SHA-256 of the loaded production graph source.
        seed: Required baseline clustering seed.

    Returns:
        Matching cache directory; this function never creates or rebuilds a cache.

    Raises:
        ValueError: If no single matching existing cache is present.
        OSError: If an identity file cannot be read.
    """

    expected = {"production_graph_sha256": graph_hash, "config": config,
                "corpus_manifest_sha256": manifest, "seed": seed}
    matches = [path.parent for path in (work / ".cache/subtrend-dedup/labels").glob("*/identity.json")
               if json.loads(path.read_text(encoding="utf-8")) == expected]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one existing baseline label cache; found {matches}")
    return matches[0]


def load_run_features(path: Path) -> production_graph.RunFeatures:
    """Load original centered/lexical feature arrays only, without rebuilding or loading graph edges."""

    with np.load(path, allow_pickle=False) as archive:
        terms = sparse.csr_matrix((archive["t_data"], archive["t_indices"], archive["t_indptr"]),
                                  shape=tuple(int(value) for value in archive["t_shape"]))
        return production_graph.RunFeatures(archive["emb_c"], terms)


def summarize_group(indices: np.ndarray, docs: list[dict[str, Any]], truth: dict) -> dict[str, Any]:
    """Describe real members, duplicate evidence, labeled purity, and representative public text.

    Args:
        indices: Member positions in the current window.
        docs: Exported records in current window order.
        truth: Validated ground-truth labels indexed by content item ID.

    Returns:
        Counts, stable membership hash, up to eight repeated texts and four unique samples.
    """

    selected = [docs[int(index)] for index in indices]
    counts = Counter(normalize_text(doc.get("analysis_text") or "") for doc in selected)
    nonempty = {text: count for text, count in counts.items() if text}
    repeated = [(text, count) for text, count in nonempty.items() if count > 1]
    repeated.sort(key=lambda row: (-row[1], row[0]))
    labeled = Counter()
    for doc in selected:
        label = truth.get(doc["content_item_id"])
        labeled["unlabeled" if label is None else "unsure" if label.unsure else label.label] += 1
    item_ids = sorted(doc["content_item_id"] for doc in selected)
    samples = []
    seen = set()
    for doc in selected:
        text = doc.get("analysis_text") or ""
        key = normalize_text(text)
        if key and key not in seen:
            seen.add(key)
            samples.append({"content_item_id": doc["content_item_id"], "text": text[:650]})
            if len(samples) == 4:
                break
    return {
        "size": len(selected), "sources": dict(Counter(doc["source"] for doc in selected)),
        "channels": len({doc.get("channel") for doc in selected if doc.get("channel")}),
        "membership_sha256": hashlib.sha256("\n".join(item_ids).encode()).hexdigest(),
        "unique_nonempty_normalized_texts": len(nonempty), "empty_texts": counts.get("", 0),
        "duplicate_share": (sum(nonempty.values()) - len(nonempty)) / len(selected),
        "reviewed_labels": dict(labeled.most_common()),
        "repeated_texts": [{"count": count, "text": text[:950],
                            "text_sha256": hashlib.sha256(text.encode()).hexdigest()} for text, count in repeated[:8]],
        "unique_text_samples": samples,
    }


def centroid_scores(features: production_graph.RunFeatures, first: np.ndarray, second: np.ndarray) -> dict[str, float]:
    """Independently measure original pair centroids using float64 embeddings and sparse lexical sums."""

    left = features.emb_centered[first].sum(axis=0, dtype=np.float64)
    right = features.emb_centered[second].sum(axis=0, dtype=np.float64)
    semantic_norm = float(np.linalg.norm(left) * np.linalg.norm(right))
    lt = sparse.csr_matrix(features.tfidf[first].sum(axis=0))
    rt = sparse.csr_matrix(features.tfidf[second].sum(axis=0))
    lexical_norm = float(np.sqrt(lt.multiply(lt).sum()) * np.sqrt(rt.multiply(rt).sum()))
    return {"centered_cos": float(left @ right) / semantic_norm if semantic_norm else 0.0,
            "lexical_cos": float((lt @ rt.T)[0, 0]) / lexical_norm if lexical_norm else 0.0}


def label_risks(satellite: dict[str, Any], anchor: dict[str, Any]) -> list[dict[str, Any]]:
    """Flag known event majorities diluted by the destination, without using labels to alter a merge."""

    event_counts = [(label, count) for label, count in satellite["reviewed_labels"].items()
                    if label not in {"unlabeled", "unsure", "noise"}]
    risks = []
    for label, count in event_counts:
        anchor_hits = anchor["reviewed_labels"].get(label, 0)
        if count >= 3 and count / satellite["size"] >= 0.5 and anchor_hits / anchor["size"] < 0.2:
            risks.append({"kind": "known_event_majority_diluted", "label": label,
                          "satellite_hits": count, "satellite_size": satellite["size"],
                          "anchor_hits": anchor_hits, "anchor_size": anchor["size"]})
    return risks


def review_corpus(args: argparse.Namespace, corpus_name: str, config: dict, graph_hash: str, truth: dict) -> dict[str, Any]:
    """Audit all cached baseline windows for one corpus, without writing any input or cache.

    Args:
        args: Candidate settings and mounted paths.
        corpus_name: Full or flat export name.
        config: Exact baseline graph-clustering config.
        graph_hash: Actual loaded graph-source hash.
        truth: Validated ground-truth labels used only for diagnostic risk flags.

    Returns:
        Every observed satellite-to-anchor merge, growth counts, and family-level review evidence.

    Raises:
        ValueError: If cached identities/orders/labels disagree or a merge violates its gates.
        OSError: If required cached files cannot be read.
    """

    corpus_dir = args.work / ".cache" / f"{corpus_name}-corpus"
    manifest = {name: file_hash(corpus_dir / name) for name in ("runs.json", "docs.jsonl", "embeddings.npy")}
    cache = find_label_cache(args.work, manifest, config, graph_hash, args.seed)
    runs = json.loads((corpus_dir / "runs.json").read_text(encoding="utf-8"))["runs"]
    with (corpus_dir / "docs.jsonl").open(encoding="utf-8") as handle:
        docs = [json.loads(line) for line in handle]
    merges = []
    per_run = []
    families: dict[str, list[int]] = defaultdict(list)
    for run_index, run in enumerate(runs):
        kept = np.asarray(run["kept_indices"], dtype=np.int64)
        with np.load(cache / f"run_{run_index:02d}.npz", allow_pickle=False) as archive:
            if not np.array_equal(archive["kept_indices"], kept):
                raise ValueError(f"baseline label order differs at {corpus_name} run {run_index}")
            before = archive["labels"]
        if before.shape != kept.shape or np.any(before < -1):
            raise ValueError(f"invalid baseline labels at {corpus_name} run {run_index}")
        features = load_run_features(args.work / ".cache" / f"exact_{corpus_name}_hybrid" / f"run_{run_index:02d}.npz")
        window_docs = [docs[int(index)] for index in kept]
        texts = [doc.get("analysis_text") or "" for doc in window_docs]
        after = merge_same_story(before, features, min_emb=args.merge_emb, min_lex=args.merge_lex,
                                 mode="anchor", texts=texts, min_duplicate_share=args.min_duplicate_share)
        groups = {int(label): np.flatnonzero(before == label) for label in np.unique(before) if label >= 0}
        count_before = len(merges)
        for label, members in groups.items():
            targets = np.unique(after[members])
            if len(targets) != 1:
                raise ValueError("candidate split an original cluster instead of merging it")
            target = int(targets[0])
            if target == label:
                continue
            anchor_members = groups[target]
            satellite = summarize_group(members, window_docs, truth)
            anchor = summarize_group(anchor_members, window_docs, truth)
            scores = centroid_scores(features, members, anchor_members)
            if (satellite["duplicate_share"] + 1e-7 < args.min_duplicate_share
                    or scores["centered_cos"] + 1e-7 < args.merge_emb
                    or scores["lexical_cos"] + 1e-6 < args.merge_lex):
                raise ValueError("observed merge fails independently checked original-anchor gates")
            row = {"run_index": run_index, "evaluated_at": run["evaluated_at"],
                   "satellite_label": label, "anchor_label": target, **scores,
                   "satellite": satellite, "anchor": anchor, "risks": label_risks(satellite, anchor)}
            merges.append(row)
            family = satellite["repeated_texts"][0]["text_sha256"] if satellite["repeated_texts"] else satellite["membership_sha256"]
            families[family].append(len(merges) - 1)
        per_run.append({"run_index": run_index, "evaluated_at": run["evaluated_at"],
                        "merged_satellites": len(merges) - count_before,
                        "moved_documents": int(np.count_nonzero(before != after)),
                        "clusters_before": len(groups), "clusters_after": len(np.unique(after[after >= 0]))})
        del features
    family_rows = []
    for family, indices in families.items():
        representative_index = max(indices, key=lambda index: merges[index]["satellite"]["size"])
        representative = merges[representative_index]
        family_rows.append({"family": family, "observed_merge_runs": len(indices),
                            "first_run": min(merges[index]["run_index"] for index in indices),
                            "last_run": max(merges[index]["run_index"] for index in indices),
                            "representative_merge_index": representative_index,
                            "max_satellite_size": representative["satellite"]["size"],
                            "satellite_labels": representative["satellite"]["reviewed_labels"],
                            "anchor_labels": representative["anchor"]["reviewed_labels"],
                            "repeated_texts": representative["satellite"]["repeated_texts"],
                            "anchor_samples": representative["anchor"]["unique_text_samples"],
                            "risk_runs": sum(bool(merges[index]["risks"]) for index in indices)})
    return {"runs": len(runs), "corpus_manifest_sha256": manifest, "baseline_label_cache": str(cache),
            "total_satellite_merges_over_runs": len(merges),
            "total_moved_document_observations": sum(row["moved_documents"] for row in per_run),
            "risk_merge_runs": sum(bool(row["risks"]) for row in merges),
            "satellite_families": family_rows, "per_run": per_run, "merges": merges}


def main() -> int:
    """Write reproducible merge-review evidence for full and flat seed-42 corpora."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=Path("/work"))
    parser.add_argument("--ground-truth", type=Path, default=Path("/gt"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--merge-emb", type=float, default=0.79)
    parser.add_argument("--merge-lex", type=float, default=0.25)
    parser.add_argument("--min-duplicate-share", type=float, default=0.5)
    parser.add_argument("--out", type=Path, default=Path("/work/results/subtrend-merge-review-s42.json"))
    args = parser.parse_args()
    started = time.perf_counter()
    winner_path = args.work / "scripts/winner_config.json"
    config = asdict(replace(production_graph.ValleyCarveConfig(),
                            **json.loads(winner_path.read_text(encoding="utf-8"))["vc_kwargs"]))
    labels_path = args.ground_truth / "sets/trend-labels-20261127/labels.jsonl"
    truth = parse_labels([json.loads(line) for line in labels_path.read_text(encoding="utf-8").splitlines() if line.strip()])
    paths = {"graph": Path(production_graph.__file__), "candidate": args.work / "scripts/subtrend_candidates.py",
             "review": Path(__file__), "winner_config": winner_path, "ground_truth": labels_path}
    hashes = {name: file_hash(path) for name, path in paths.items()}
    report = {"candidate": {"min_emb": args.merge_emb, "min_lex": args.merge_lex,
                             "min_duplicate_share": args.min_duplicate_share, "mode": "anchor"},
              "seed": args.seed, "source_sha256": hashes,
              "scope": "All baseline-to-candidate cluster merges across both 59-run exports; no DB, LLM, or cache writes.",
              "label_risk_rule": "Flag >=3 known-event hits covering >=50% of a satellite when the original anchor has <20% that event.",
              "corpora": {}}
    for corpus_name in ("full", "flat"):
        report["corpora"][corpus_name] = review_corpus(args, corpus_name, config, hashes["graph"], truth)
        print(json.dumps({"corpus": corpus_name,
                          "merges": report["corpora"][corpus_name]["total_satellite_merges_over_runs"],
                          "risk_runs": report["corpora"][corpus_name]["risk_merge_runs"]}), flush=True)
    if hashes != {name: file_hash(path) for name, path in paths.items()}:
        raise RuntimeError("reviewed source changed during the audit")
    report["seconds"] = round(time.perf_counter() - started, 3)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.out), "seconds": report["seconds"]}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
