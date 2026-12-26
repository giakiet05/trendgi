"""Choose the pairs, clusters and topics to ask about. Writes `cases.json`, which holds IDs and numbers but no post text.

Usage: python3 build_cases.py <dump dir>
"""

import math
import pathlib
import sys

import common
from series import SAMPLE, Series, overlap

from trend_processor.processing.matching import CREATED, JOINED
from trend_processor.processing.review_rules import REMOVED
from trend_processor.processing.sampling import pick

SEED, POSTS, STORY = 42, 30, 0.7
TRIGGER = 0.5
# On the labelled benchmark call 5 is asked about every topic in one run out of four.
BENCHMARK_STEP = 4


def cluster_case(series, cluster, **extra):
    """Describe one judged cluster: the posts the model reads, the topics it was compared with, and the stored answer."""

    decision, run = cluster["decision"], cluster["run"]
    compared = [{**{key: row[key] for key in ("topic_id", "shared", "cluster_share", "topic_share", "similarity", "same")},
                 # Born a moment earlier in the same run: the pipeline had no name, subject or matter for it yet.
                 "unwritten": series.born[row["topic_id"]] == run} for row in decision["compared"]]
    return {"id": f"{series.name}:{run + 1}:{cluster['label']}", "series": series.name, "run": run + 1, "label": cluster["label"],
            "regrouped": cluster["regrouped"], "size": cluster["size"], "action": decision["action"], "topic_id": decision["topic_id"],
            "gemma_one_story": decision["one_story"], "gemma_advertising": decision["advertising"], "compared": compared,
            "posts": pick(series.members(cluster), POSTS, SEED), **extra}


def loose_and_clean(series, trends):
    """Return the clusters joined although they were not one story, and as many that were one story.

    The second group starts with the clusters the clean trends had at their peak, then takes for every loose cluster the one
    of the same run that is closest in size.
    """

    joined = [cluster for cluster in series.clusters if cluster["decision"]["action"] == JOINED]
    loose = [cluster for cluster in joined if cluster["decision"]["one_story"] < STORY]
    sound = [cluster for cluster in joined if cluster["decision"]["one_story"] >= STORY]
    peaks = {(trend["topic_id"], trend["peak_run"] - 1) for trend in trends if trend["verdict"] == "clean"}
    chosen = {}
    for cluster in sorted(sound, key=lambda entry: -entry["size"]):
        key = (cluster["decision"]["topic_id"], cluster["run"])
        if key in peaks and key not in chosen:
            chosen[key] = cluster
    clean = list(chosen.values())[:len(loose)]
    for cluster in loose:
        if len(clean) == len(loose):
            break
        rest = [entry for entry in sound if entry["run"] == cluster["run"] and entry not in clean]
        clean.append(min(rest, key=lambda entry: (abs(math.log(entry["size"] / cluster["size"])), entry["label"])))
    return loose, clean


def births(series):
    """Return the clusters that became a topic although an older topic held at least half of their posts.

    `asked` tells whether the agreed rule would ask: the older topic's own cluster held that half. The others only shared
    that many posts counting every run and the loose posts; they are look-alikes for measuring wrong merges.
    """

    rows = []
    for run, earlier, _ in series.states():
        for cluster in series.clusters:
            if cluster["run"] != run or cluster["decision"]["action"] != CREATED or not run:
                continue
            members = set(series.members(cluster))
            shares = {row["topic_id"]: row["cluster_share"] for row in cluster["decision"]["compared"] if row["topic_id"] in earlier}
            older = max(shares, key=lambda topic_id: (shares[topic_id], topic_id), default=None)
            asked = older is not None and shares[older] >= TRIGGER
            if not asked:
                window = [number for number in series.window(run) if number < run]
                shares = {topic_id: round(len(members & {series.documents[index] for number in window for index in
                                                         series.held(topic_id, number, loose=True, settled=True)}) / len(members), 4) for topic_id in earlier}
                older = max(shares, key=lambda topic_id: (shares[topic_id], topic_id))
                if shares[older] < TRIGGER:
                    continue
            held = {series.documents[index] for index in series.held(older, earlier[older]["seen"], loose=False, settled=True)}
            rows.append(cluster_case(series, cluster, older=older, share=shares[older], asked=asked, shared=round(overlap(members, held), 4),
                                     pair_posts=[earlier[older]["sample"][:SAMPLE], cluster["sample_document_ids"][:SAMPLE]]))
    return rows


def matter_case(series, topic_id, run, why):
    """Describe one topic in one run (from 0) for call 5, or return None when it had no cluster of ten posts there."""

    posts = series.topic_posts(topic_id, run)
    if len(posts) < 10:
        return None
    stored = [check["outcome"] for check in series.checks if check["kind"] == "MATTER" and check["run"] == run and check["topic_id"] == topic_id]
    return {"id": f"{series.name}:{run + 1}:{topic_id[:8]}", "series": series.name, "run": run + 1, "topic_id": topic_id, "why": [why],
            "size": len(posts), "gemma_outcome": stored[0] if stored else None, "posts": pick(posts, POSTS, SEED)}


def matter_cases(series, clusters, trends):
    """Return the topics to ask call 5 about, one entry per topic and run.

    On production data: every topic and run a chosen cluster belongs to, and every trend in the run it opened and the run
    it peaked. On the benchmark: every topic in one run out of four.
    """

    wanted = [(case["topic_id"], case["run"] - 1, "cluster") for case in clusters if case["series"] == series.name and case["group"] != "benchmark"]
    wanted += [(trend["topic_id"], trend[key] - 1, key) for trend in trends for key in ("opened_run", "peak_run")]
    if series.name == common.BENCHMARK:
        wanted = [(topic_id, run, "benchmark") for run in range(BENCHMARK_STEP - 1, len(series.run_ids), BENCHMARK_STEP) for topic_id in series.topics]
    found = {}
    for topic_id, run, why in wanted:
        if (topic_id, run) in found:
            found[topic_id, run]["why"] = sorted({*found[topic_id, run]["why"], why})
        elif case := matter_case(series, topic_id, run, why):
            found[topic_id, run] = case
    return list(found.values())


def trend_rows(series, trends):
    """Describe the trends read by hand: which clusters carried each one in its busiest run.

    Returns:
        One row per trend. `created` tells that a cluster of that run started the topic, which no joining rule can stop.
    """

    rows = []
    for trend in trends:
        peak = [cluster for cluster in series.clusters if cluster["decision"].get("topic_id") == trend["topic_id"] and cluster["run"] == trend["peak_run"] - 1]
        rows.append({**{key: trend[key] for key in ("topic_id", "verdict", "opened_run", "peak_run")},
                     "clusters": [f"{series.name}:{cluster['run'] + 1}:{cluster['label']}" for cluster in peak if cluster["decision"]["action"] == JOINED],
                     "created": any(cluster["decision"]["action"] == CREATED for cluster in peak)})
    return rows


def taken_down(series):
    """Return the topics the matter review removed and that never came back."""

    last, seen = {}, {}
    for check in series.checks:
        if check["kind"] == "MATTER":
            last[check["topic_id"]] = (check["outcome"], check["run"])
    for cluster in series.clusters:
        topic_id = cluster["decision"].get("topic_id")
        if topic_id:
            seen[topic_id] = max(seen.get(topic_id, 0), cluster["run"])
    return {topic_id for topic_id, (outcome, run) in last.items() if outcome == REMOVED and seen[topic_id] <= run}


def main():
    """Write `cases.json` and print how many cases of each kind it holds."""

    dumps = pathlib.Path(sys.argv[1])
    prod, benchmark = (Series(dumps / f"{name}.json") for name in (common.PROD, common.BENCHMARK))
    trends = [trend for trend in common.read_json(common.ROOT / "experiments/pipeline-overhaul/results/overhaul3-prod-reading.json")["trends"]
              if trend["verdict"] in ("clean", "mixed")]
    loose, clean = loose_and_clean(prod, trends)
    clusters = [cluster_case(prod, cluster, group="loose") for cluster in loose] + [cluster_case(prod, cluster, group="clean") for cluster in clean]
    peaks = {(trend["topic_id"], trend["peak_run"] - 1) for trend in trends if trend["verdict"] == "mixed"}
    known = {case["id"] for case in clusters}
    clusters += [case for cluster in prod.clusters if cluster["decision"]["action"] == JOINED
                 and (cluster["decision"]["topic_id"], cluster["run"]) in peaks
                 and (case := cluster_case(prod, cluster, group="mixed_trend"))["id"] not in known]
    stories, known = trend_rows(prod, trends), {case["id"] for case in clusters}
    wanted = {cluster_id for trend in stories for cluster_id in trend["clusters"]} - known
    # Only needed to tell whether a trend is blocked as a whole, so their posts carry no label.
    clusters += [case for cluster in prod.clusters if f"{prod.name}:{cluster['run'] + 1}:{cluster['label']}" in wanted
                 for case in [cluster_case(prod, cluster, group="trend_peak")]]
    clusters += [cluster_case(benchmark, cluster, group="benchmark") for cluster in benchmark.clusters if cluster["decision"]["action"] == JOINED]
    cases = {"pairs": prod.pair_rows() + benchmark.pair_rows(), "births": births(prod) + births(benchmark), "clusters": clusters,
             "topics": matter_cases(prod, [case for case in clusters if case["group"] != "trend_peak"], trends) + matter_cases(benchmark, clusters, []),
             "trends": stories, "population": [
                 {"regrouped": regrouped, "one_story": count} for regrouped in (False, True)
                 for count in [sum(cluster["decision"]["action"] == JOINED and cluster["regrouped"] == regrouped
                                   and cluster["decision"]["one_story"] >= STORY for cluster in prod.clusters)]]}
    common.write_json(common.HERE / "cases.json", cases)
    names = {topic_id: topic for series in (prod, benchmark) for topic_id, topic in series.topics.items()}
    used = {row[key] for row in cases["pairs"] for key in ("keep", "drop")} | {row["topic_id"] for kind in ("births", "clusters", "topics") for row in cases[kind]}
    used |= {entry["topic_id"] for kind in ("births", "clusters") for row in cases[kind] for entry in row["compared"]} | {row["older"] for row in cases["births"]}
    representative, removed = {}, taken_down(prod) | taken_down(benchmark)
    for series in (prod, benchmark):
        for cluster in series.clusters:
            if cluster["decision"].get("topic_id"):
                representative.setdefault(cluster["decision"]["topic_id"], cluster["representative_document_ids"])
    common.write_json(common.HERE / "topics.json", {"topics": [
        {"id": topic_id, "series": series.name, "born_run": series.born[topic_id] + 1, "removed": topic_id in removed, **{key: names[topic_id][key] for key in ("name", "subject", "matter")},
         "anchors": (names[topic_id]["anchor_document_ids"] or [])[:2], "first_posts": representative[topic_id][:2]}
        for series in (prod, benchmark) for topic_id in series.topics if topic_id in used]})
    print({kind: len(rows) for kind, rows in cases.items()})


if __name__ == "__main__":
    main()
