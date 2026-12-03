"""Diagnose organ-donation subclusters from immutable offline corpus and graph caches.

Run in the existing Processor Docker image with network disabled. No database, model
provider, or mutable deployment state is used. The baseline module is a git snapshot.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

import numpy as np
from scipy import sparse

from harness import SMALL_LABELS, load_corpus


FAMILIES = {
    "151c68d5": "việc hiến phải đáp ứng các điều kiện",
    "98aead66": "đó là giá trị nhân văn của dự thảo luật",
    "1a5cb99b": "người chết não, chết tuần hoàn",
}
WATCH_TIMES = ("2026-10-28T11:00", "2026-11-02T17:00", "2026-11-05T05:00")


def normalize_text(text: str) -> str:
    """Return case-folded whitespace-normalized text for exact duplicate diagnostics."""

    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip().casefold()


def load_baseline(path: Path):
    """Import the snapshotted baseline module, raising when it cannot be loaded."""

    spec = importlib.util.spec_from_file_location("subtrend_baseline_graph", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load baseline module: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def load_cached_graph(path: Path, module):
    """Load one exact graph and its original centered/lexical features without writing cache."""

    with np.load(path) as data:
        tfidf = sparse.csr_matrix((data["t_data"], data["t_indices"], data["t_indptr"]),
                                 shape=tuple(data["t_shape"]))
        adj = sparse.csr_matrix((data["a_data"], data["a_indices"], data["a_indptr"]),
                               shape=tuple(data["a_shape"]))
        return adj, module.RunFeatures(data["emb_c"], tfidf)


def centroid_cos(features, first: np.ndarray, second: np.ndarray) -> dict:
    """Return centered embedding and lexical centroid cosine between two nonempty groups."""

    def unit_mean(values):
        """Normalize the mean row vector, preserving a zero vector."""

        center = np.asarray(values.mean(axis=0)).ravel()
        norm = np.linalg.norm(center)
        return center / norm if norm else center

    return {"centered_cos": float(unit_mean(features.emb_centered[first]) @ unit_mean(features.emb_centered[second])),
            "lex_cos": float(unit_mean(features.tfidf[first]) @ unit_mean(features.tfidf[second]))}


def graph_boundary(adj, group: np.ndarray) -> dict:
    """Measure actual cached symmetric SNN edges and weighted one-versus-rest conductance."""

    block = adj[group]
    internal = block[:, group]
    cut = float(block.sum() - internal.sum())
    volume = float(block.sum())
    return {"internal_directed_edges": int(internal.nnz), "external_directed_edges": int(block.nnz - internal.nnz),
            "volume": volume, "cut": cut, "conductance": cut / volume if volume else 0.0,
            "external_neighbors": int(len(set(block.indices) - set(group.tolist())))}


def neighbor_diagnostics(features, adj, group: np.ndarray, config) -> dict:
    """Recompute directed top-k only for selected documents and compare with cached SNN edges."""

    sims = (features.emb_centered[group] @ features.emb_centered.T) * np.float32(1 - config.lexical_weight)
    sims += (features.tfidf[group] @ features.tfidf.T).toarray() * np.float32(config.lexical_weight)
    sims[np.arange(len(group)), group] = -np.inf
    k = min(config.k, len(sims[0]) - 1)
    neighbors = np.argpartition(-sims, k, axis=1)[:, :k]
    values = np.take_along_axis(sims, neighbors, axis=1)
    kept = values >= config.sim_min
    inside = np.isin(neighbors, group) & kept
    count_inside, count_kept = inside.sum(axis=1), kept.sum(axis=1)
    return {"documents": len(group), "k": k, "inside_neighbor_count_min": int(count_inside.min()),
            "inside_neighbor_count_max": int(count_inside.max()), "inside_neighbor_count_mean": float(count_inside.mean()),
            "all_k_inside_documents": int((count_inside == k).sum()),
            "outside_neighbor_count": int((count_kept - count_inside).sum()),
            "cached_snn_boundary": graph_boundary(adj, group)}


def summarize_group(corpus, run, group: np.ndarray, label_of: dict[str, str]) -> dict:
    """Summarize duplicate support, channels, sources, reviewed labels, and public evidence."""

    docs = [corpus.docs[run.kept_indices[int(position)]] for position in group]
    text_counts = Counter(normalize_text(doc.analysis_text) for doc in docs)
    pairs = np.array([], dtype=np.float32)
    if len(docs) <= 256:
        raw = corpus.embeddings[[doc.index for doc in docs]]
        raw /= np.maximum(np.linalg.norm(raw, axis=1, keepdims=True), 1e-12)
        similarities = raw @ raw.T
        pairs = similarities[np.triu_indices(len(docs), k=1)]
    return {"size": len(docs), "sources": dict(Counter(doc.source for doc in docs)),
            "channels": len({doc.channel for doc in docs if doc.channel}), "unique_normalized_texts": len(text_counts),
            "duplicate_share": 1 - len(text_counts) / len(docs),
            "largest_exact_text_group": text_counts.most_common(1)[0][1],
            "largest_exact_text_share": text_counts.most_common(1)[0][1] / len(docs),
            "raw_pair_cos_min": float(pairs.min()) if len(pairs) else None,
            "raw_pair_cos_median": float(np.median(pairs)) if len(pairs) else None,
            "raw_pair_fraction_ge_0985": float((pairs >= 0.985).mean()) if len(pairs) else None,
            "raw_pairs_evaluated": len(docs) <= 256,
            "reviewed_labels": dict(Counter(label_of.get(doc.content_item_id, "unlabeled") for doc in docs)),
            "top_texts": [{"count": count, "text": text[:450]} for text, count in text_counts.most_common(3)],
            "content_item_ids": [doc.content_item_id for doc in docs]}


def merge_candidates(corpus, run, labels: np.ndarray, features, label_of: dict[str, str]) -> list[dict]:
    """List baseline cluster pairs passing a proposed 0.80/0.30 merge and reviewed-label risks."""

    groups = {int(label): np.flatnonzero(labels == label) for label in np.unique(labels) if label >= 0}
    order = list(groups)
    if len(order) < 2:
        return []
    centers = np.asarray([features.emb_centered[groups[label]].mean(axis=0) for label in order])
    centers /= np.maximum(np.linalg.norm(centers, axis=1, keepdims=True), 1e-12)
    lexical = sparse.vstack([sparse.csr_matrix(features.tfidf[groups[label]].sum(axis=0)) for label in order])
    norms = np.sqrt(np.asarray(lexical.multiply(lexical).sum(axis=1)).ravel())
    lexical = sparse.diags(1 / np.maximum(norms, 1e-12)) @ lexical
    emb_cos, lex_cos = centers @ centers.T, (lexical @ lexical.T).toarray()
    rows = []
    for first in range(len(order)):
        for second in range(first + 1, len(order)):
            if emb_cos[first, second] < 0.80 or lex_cos[first, second] < 0.30:
                continue
            summaries = []
            for position in (first, second):
                group = groups[order[position]]
                docs = [corpus.docs[run.kept_indices[int(index)]] for index in group]
                counts = Counter(label_of.get(doc.content_item_id, "unlabeled") for doc in docs)
                summaries.append({"label": order[position], "size": len(group), "reviewed_labels": dict(counts),
                                  "duplicate_share": 1 - len({normalize_text(doc.analysis_text) for doc in docs}) / len(docs),
                                  "largest_duplicate_family_share": max(Counter(normalize_text(doc.analysis_text) for doc in docs).values()) / len(docs),
                                  "samples": [doc.analysis_text[:200] for doc in docs[:2]]})
            risks = []
            for side, other in ((summaries[0], summaries[1]), (summaries[1], summaries[0])):
                for small in SMALL_LABELS:
                    hits = side["reviewed_labels"].get(small, 0)
                    if hits >= 5 and other["reviewed_labels"].get(small, 0) < 0.20 * other["size"]:
                        risks.append({"small_label": small, "hits": hits, "cluster_size": side["size"],
                                      "other_size": other["size"], "other_hits": other["reviewed_labels"].get(small, 0)})
            rows.append({"centered_cos": float(emb_cos[first, second]), "lex_cos": float(lex_cos[first, second]),
                         "clusters": summaries, "reviewed_small_event_risks": risks})
    return rows


def inspect_stages(module, adj, features, groups_to_trace: list[np.ndarray], config, seed: int) -> list[dict]:
    """Reproduce baseline stages and record candidate-versus-rest metrics for traced communities."""

    coarse_raw = module.louvain_communities(adj, resolution=config.coarse_res, seed=seed)
    grouped = defaultdict(list)
    for position, label in enumerate(coarse_raw):
        grouped[int(label)].append(position)
    coarse = [np.asarray(items, dtype=np.int32) for items in grouped.values() if len(items) >= config.min_sub_size]
    coarse = module.conductance_agglomerative_merge(
        coarse, adj, features, merge_min_cond=config.coarse_merge_cond,
        merge_emb_cos=config.coarse_merge_emb, merge_lex_cos=config.coarse_merge_lex)
    traces = []
    for coarse_number, parent in enumerate(sorted(coarse, key=lambda items: -len(items))):
        overlaps = [len(np.intersect1d(parent, group)) for group in groups_to_trace]
        if not any(overlaps):
            continue
        row = {"coarse_number": coarse_number, "size": len(parent), "traced_group_overlap": overlaps,
               "raw_louvain_parts": dict(Counter(int(coarse_raw[position]) for position in parent)),
               "coarse_boundary": graph_boundary(adj, parent), "candidates": []}
        traces.append(row)
        if len(parent) < config.min_sub_size * 2:
            row["short_circuit"] = "coarse_too_small_for_two_subclusters"
            continue
        local_adj = adj[parent][:, parent].tocsr()
        local_features = module.RunFeatures(features.emb_centered[parent], features.tfidf[parent])
        degrees = np.asarray(local_adj.sum(axis=1)).ravel()
        raw_cpm = module.cpm_communities(local_adj, gamma_cpm=config.sub_gamma_cpm, seed=seed)
        micros = defaultdict(list)
        for position, label in enumerate(raw_cpm):
            micros[int(label)].append(position)
        micros = [np.asarray(items, dtype=np.int32) for items in micros.values() if len(items) >= config.sub_min_micro]
        if len(micros) <= 1:
            row["short_circuit"] = "one_cpm_microcluster"
            continue
        merged = module.conductance_agglomerative_merge(
            micros, local_adj, local_features, merge_min_cond=config.sub_merge_cond,
            merge_emb_cos=config.sub_merge_emb, merge_lex_cos=config.sub_merge_lex)
        row["merged_candidates"] = len(merged)
        for candidate in sorted(merged, key=lambda items: -len(items)):
            overlap = [len(np.intersect1d(parent[candidate], group)) for group in groups_to_trace]
            if not any(overlap):
                continue
            rest = np.setdiff1d(np.arange(len(parent)), candidate)
            volume = float(degrees[candidate].sum())
            cut = float(local_adj[candidate][:, rest].sum())
            cohesion, _ = module.community_cohesion(local_features.emb_centered, candidate)
            cos = centroid_cos(local_features, candidate, rest) if len(rest) else {}
            gates = {"size": len(candidate) >= config.min_sub_size,
                     "share": len(candidate) <= int(config.max_carve_share * len(parent)),
                     "remainder_size": len(rest) >= config.min_sub_size,
                     "cohesion": cohesion >= config.min_sub_cohesion,
                     "conductance": (cut / volume if volume else 0.0) <= config.max_cond_r,
                     "centered_cos": cos.get("centered_cos", 1.0) <= config.max_emb_r,
                     "lex_cos": cos.get("lex_cos", 1.0) <= config.max_lex_r}
            row["candidates"].append({"size": len(candidate), "traced_group_overlap": overlap, "cohesion": float(cohesion),
                                      "conductance_to_parent_rest": cut / volume if volume else 0.0,
                                      **cos, "carve_gates": gates, "carved": all(gates.values())})
    return traces


def inspect_run(corpus, module, cache: Path, run, families: dict[str, list[int]], label_of: dict[str, str], seed: int,
                *, detailed: bool = True, labels_cache: Path | None = None) -> dict:
    """Inspect one run, tracing family-hit final clusters back to Stage 1 and Stage 2."""

    adj, features = load_cached_graph(cache / f"run_{run.index:02d}.npz", module)
    config = module.ValleyCarveConfig()
    if labels_cache is not None:
        with np.load(labels_cache / f"run_{run.index:02d}.npz") as stored:
            if not np.array_equal(stored["kept_indices"], np.asarray(run.kept_indices)):
                raise ValueError(f"label cache kept indices differ for run {run.index}")
            labels = stored["labels"]
    else:
        labels = module.valley_carve_cluster(adj, features, seed=seed, config=config)
    item_pos = {index: position for position, index in enumerate(run.kept_indices)}
    family_pos = {key: np.asarray([item_pos[index] for index in values if index in item_pos], dtype=np.int32)
                  for key, values in families.items()}
    organ_pos = [position for position, index in enumerate(run.kept_indices)
                 if label_of.get(corpus.docs[index].content_item_id) == "organ_donation"]
    organ_counts = Counter(int(labels[position]) for position in organ_pos if labels[position] >= 0)
    main_label = organ_counts.most_common(1)[0][0] if organ_counts else -1
    target_labels = {int(label) for group in family_pos.values() for label in labels[group] if label >= 0}
    if main_label >= 0:
        target_labels.add(main_label)
    target_groups = {label: np.flatnonzero(labels == label) for label in sorted(target_labels)}
    row = {"run_index": run.index, "evaluated_at": run.evaluated_at.isoformat(), "seed": seed,
           "kept_documents": len(run.kept_indices), "organ_reviewed": len(organ_pos), "main_cluster_label": main_label,
           "families": {}, "clusters": {}, "trace_cluster_order": list(target_groups)}
    for key, positions in family_pos.items():
        row["families"][key] = {"hits": len(positions), "final_labels": dict(Counter(int(labels[p]) for p in positions))}
        if len(positions):
            row["families"][key]["summary"] = summarize_group(corpus, run, positions, label_of)
            if detailed:
                row["families"][key]["neighbors"] = neighbor_diagnostics(features, adj, positions, config)
    for label, group in target_groups.items():
        item = summarize_group(corpus, run, group, label_of)
        item["boundary"] = graph_boundary(adj, group)
        if label != main_label and main_label >= 0:
            item["versus_main_cluster"] = centroid_cos(features, group, target_groups[main_label])
        row["clusters"][str(label)] = item
    row["merge_candidates_080_030"] = merge_candidates(corpus, run, labels, features, label_of)
    if detailed:
        row["stage_traces"] = inspect_stages(module, adj, features, list(target_groups.values()), config, seed)
    return row


def attach_summary(report: dict, series_path: Path | None) -> None:
    """Add compact family traces, observed similarity ranges, merge risks, and optional stable topic IDs."""

    series_trace = {}
    if series_path is not None:
        payload = json.loads(series_path.read_text(encoding="utf-8"))
        records = payload["corpora"][report.get("corpus", "full")]["per_seed"][0]["organ_donation_diagnostics"]
        series_trace = {run["evaluated_at"]: run for run in records["run_trace"]}
        report["stable_topic_mapping_source"] = str(series_path)
        report["offline_trend_openings"] = records["trend_openings"]
    family_trace = {key: [] for key in FAMILIES}
    risk_pairs = []
    for run in report["runs"]:
        series = series_trace.get(run["evaluated_at"], {})
        for label, cluster in run["clusters"].items():
            ids = set(cluster["content_item_ids"])
            matches = [group["topic_id"] for group in series.get("groups", [])
                       if group["size"] == cluster["size"]
                       and group["organ_label_items"] == cluster["reviewed_labels"].get("organ_donation", 0)
                       and any(sample["item_id"] in ids for sample in group["samples"])]
            cluster["stable_topic_id"] = matches[0] if len(matches) == 1 else None
            if len(matches) > 1:
                cluster["ambiguous_topic_candidates"] = matches
            if "stage_traces" in run:
                position = run["trace_cluster_order"].index(int(label))
                for stage in run["stage_traces"]:
                    if stage["traced_group_overlap"][position] != cluster["size"]:
                        continue
                    if stage["size"] == cluster["size"]:
                        cluster["measured_origin"] = "stage1_coarse_cluster_kept_whole"
                    elif any(candidate["traced_group_overlap"][position] == cluster["size"] and candidate["carved"]
                             for candidate in stage["candidates"]):
                        cluster["measured_origin"] = "stage2_carved_from_another_coarse_cluster"
                    else:
                        cluster["measured_origin"] = "stage2_remainder"
        main = run["clusters"].get(str(run["main_cluster_label"]), {})
        for key, family in run["families"].items():
            if not family["hits"]:
                continue
            dominant = max(family["final_labels"], key=family["final_labels"].get)
            group = run["clusters"].get(str(dominant), {})
            family_trace[key].append({"run_index": run["run_index"], "evaluated_at": run["evaluated_at"],
                                      "hits": family["hits"], "dominant_label": int(dominant),
                                      "dominant_hits": family["final_labels"][dominant],
                                      "dominant_cluster_size": group.get("size"),
                                      "main_cluster_size": main.get("size"),
                                      "same_as_main": int(dominant) == run["main_cluster_label"],
                                      "main_topic_id": main.get("stable_topic_id"),
                                      "family_topic_id": group.get("stable_topic_id"),
                                      "largest_exact_text_share": family["summary"]["largest_exact_text_share"],
                                      "raw_pair_fraction_ge_0985": family["summary"]["raw_pair_fraction_ge_0985"],
                                      "measured_origin": group.get("measured_origin"),
                                      "cluster_duplicate_share": group.get("duplicate_share"),
                                      "cluster_largest_duplicate_family_share": group.get("largest_exact_text_share"),
                                      **group.get("versus_main_cluster", {})})
        for pair in run["merge_candidates_080_030"]:
            if pair["reviewed_small_event_risks"]:
                risk_pairs.append({"run_index": run["run_index"], "evaluated_at": run["evaluated_at"], **pair})
    summary = {}
    for key, rows in family_trace.items():
        separate = [row for row in rows if row["dominant_label"] >= 0 and not row["same_as_main"]]
        cos = [row["centered_cos"] for row in separate if "centered_cos" in row]
        lex = [row["lex_cos"] for row in separate if "lex_cos" in row]
        summary[key] = {"runs_present": len(rows), "runs_dominantly_in_main": sum(row["same_as_main"] for row in rows),
                        "runs_separate": len(separate), "runs_dominantly_outlier": sum(row["dominant_label"] < 0 for row in rows),
                        "centered_cos_range_when_separate": [min(cos), max(cos)] if cos else None,
                        "lex_cos_range_when_separate": [min(lex), max(lex)] if lex else None,
                        "cluster_duplicate_share_range_when_separate": [min(row["cluster_duplicate_share"] for row in separate),
                                                                        max(row["cluster_duplicate_share"] for row in separate)]
                        if separate and all(row["cluster_duplicate_share"] is not None for row in separate) else None,
                        "exact_largest_group_share_range": [min(row["largest_exact_text_share"] for row in rows),
                                                            max(row["largest_exact_text_share"] for row in rows)] if rows else None,
                        "trace": rows}
    report["family_summary"] = summary
    report["proposed_merge_reviewed_small_event_risks"] = risk_pairs


def refresh_duplicate_metrics(report: dict, corpus_path: Path) -> None:
    """Recompute NFC-normalized exact duplicate statistics from stored item IDs without loading graphs."""

    texts = {}
    for line in (corpus_path / "docs.jsonl").read_text(encoding="utf-8").splitlines():
        document = json.loads(line)
        texts[document["content_item_id"]] = normalize_text(document.get("analysis_text") or "")
    for run in report["runs"]:
        summaries = [*run["clusters"].values(),
                     *(family["summary"] for family in run["families"].values() if "summary" in family)]
        for summary in summaries:
            counts = Counter(texts[item] for item in summary["content_item_ids"])
            summary["unique_normalized_texts"] = len(counts)
            summary["duplicate_share"] = 1 - len(counts) / summary["size"]
            summary["largest_exact_text_group"] = max(counts.values())
            summary["largest_exact_text_share"] = max(counts.values()) / summary["size"]
    report["exact_duplicate_normalization"] = "Unicode NFC, whitespace collapse, strip, casefold"


def main() -> int:
    """Read offline artifacts and write a new JSON diagnostic report; fail on missing inputs."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/work"))
    parser.add_argument("--labels", type=Path, default=Path("/gt/sets/trend-labels-20261127/labels.jsonl"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--corpus", choices=("full", "flat"), default="full", help="Offline corpus and exact graph cache.")
    parser.add_argument("--labels-cache", type=Path, help="Optional raw baseline cluster-label cache with kept_indices.")
    parser.add_argument("--trace-all", action="store_true", help="Trace family labels and merge candidates on all 59 runs.")
    parser.add_argument("--existing-report", type=Path, help="Summarize an existing diagnostic JSON without reclustering.")
    parser.add_argument("--series-report", type=Path, help="Baseline harness JSON used only to map stable topic IDs.")
    parser.add_argument("--runs", type=int, nargs="+", help="Explicit run indexes to inspect.")
    parser.add_argument("--refresh-duplicates", action="store_true", help="Recompute exact duplicate metrics from corpus text.")
    args = parser.parse_args()
    if args.existing_report is not None:
        report = json.loads(args.existing_report.read_text(encoding="utf-8"))
        if args.refresh_duplicates:
            refresh_duplicate_metrics(report, args.root / f".cache/{args.corpus}-corpus")
        attach_summary(report, args.series_report)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"family_summary": {key: {field: value for field, value in item.items() if field != "trace"}
                                            for key, item in report["family_summary"].items()},
                          "small_event_risk_pairs": len(report["proposed_merge_reviewed_small_event_risks"])}), flush=True)
        return 0
    started = time.perf_counter()
    module_path = args.root / ".cache/subtrend-dedup/baseline_graph_clustering.py"
    module = load_baseline(module_path)
    corpus = load_corpus(args.root / f".cache/{args.corpus}-corpus")
    label_of = {}
    for line in args.labels.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        if not entry.get("unsure", False):
            label_of[entry["content_item_id"]] = entry["label"]
    normalized = [normalize_text(doc.analysis_text) for doc in corpus.docs]
    families = {key: [index for index, text in enumerate(normalized) if snippet in text]
                for key, snippet in FAMILIES.items()}
    duplicate_counts = Counter(normalized)
    report = {"corpus": args.corpus, "baseline_commit": "959e277", "baseline_module_sha256": hashlib.sha256(module_path.read_bytes()).hexdigest(),
              "config": asdict(module.ValleyCarveConfig()), "corpus_documents": len(corpus.docs),
              "duplicate_summary": {"unique_normalized_texts": len(duplicate_counts),
                                    "documents_in_exact_duplicate_groups": sum(count for count in duplicate_counts.values() if count > 1),
                                    "groups_ge_20": sum(count >= 20 for count in duplicate_counts.values())},
              "matched_families": {key: len(values) for key, values in families.items()}, "runs": []}
    print(json.dumps({key: report[key] for key in ("corpus_documents", "duplicate_summary", "matched_families")}), flush=True)
    selected = [run for run in corpus.runs if (run.index in args.runs if args.runs else
                                             args.trace_all or run.evaluated_at.strftime("%Y-%m-%dT%H:%M") in WATCH_TIMES)]
    if not args.runs and corpus.runs[-1] not in selected:
        selected.append(corpus.runs[-1])
    for run in selected:
        detailed = run.evaluated_at.strftime("%Y-%m-%dT%H:%M") in WATCH_TIMES or run.index == len(corpus.runs) - 1
        record = inspect_run(corpus, module, args.root / f".cache/exact_{args.corpus}_hybrid", run, families, label_of, args.seed,
                             detailed=detailed, labels_cache=args.labels_cache)
        report["runs"].append(record)
        print(json.dumps({"run": run.index, "at": record["evaluated_at"], "main": record["main_cluster_label"],
                          "families": {key: {"hits": value["hits"], "labels": value["final_labels"]}
                                       for key, value in record["families"].items()},
                          "seconds": round(time.perf_counter() - started, 2)}), flush=True)
        report["seconds"] = round(time.perf_counter() - started, 2)
        attach_summary(report, args.series_report)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
