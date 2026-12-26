"""Score the stored answers against the benchmark labels and print one JSON report without any post text.

Usage: python3 score.py <set.json> <answers dir>
"""

import collections
import json
import pathlib
import statistics
import sys

THRESHOLD, POST_THRESHOLD, HALF = 0.7, 0.5, 0.5
STORY_KINDS = ("ONE_STORY", "NAMED_OCCASION")
PRICE_PER_MILLION = {"typesafe/jev-1.16": 0.042, "google/gemini-decision-2": 0.10}


def confusion(pairs):
    """Count `(predicted, true)` pairs and derive accuracy, recall of each side and their mean."""

    count = collections.Counter((bool(p), bool(t)) for p, t in pairs)
    yes, no = count[True, True] + count[False, True], count[True, False] + count[False, False]
    hit, reject = count[True, True] / yes if yes else None, count[False, False] / no if no else None
    return {"n": yes + no, "wrong": count[True, False] + count[False, True], "false_yes": count[True, False],
            "false_no": count[False, True], "recall_yes": hit, "recall_no": reject,
            "balanced": (hit + reject) / 2 if yes and no else None}


def input_tokens(usage):
    """Read the billed input tokens; Google and TypeSafe name the field differently."""

    return usage["total_input_tokens"] if "total_input_tokens" in usage else usage["input_tokens"]


def zone(share):
    """Return the outcome call 5 gives a topic for this share of on-story posts."""

    return "OK" if share > 1 / 2 else "WATCH" if share >= 1 / 3 else "REMOVE"


def score_model(cases, answers):
    """Score one judge.

    Args:
        cases: Exported clusters.
        answers: `{(kind, case id): stored answer}` of this model.
    """

    posts, kind, same, share_errors, zones = [], [], [], [], collections.Counter()
    for case in cases:
        found = answers["cluster", case["id"]]["response"]["answers"]
        kind.append((sum(found["kind"]["probabilities"][k] for k in STORY_KINDS) >= THRESHOLD, case["share"] > HALF))
        same += [(found[f"same_{n}"]["probabilities"]["SAME"] >= THRESHOLD, share > HALF)
                 for n, share in enumerate(case["same_share"], start=1) if share is not None]
        found = answers["posts", case["id"]]["response"]["answers"]
        said = [found[f"post_{n}"]["noul"] >= POST_THRESHOLD for n in range(1, len(case["posts"]) + 1)]
        posts += zip(said, case["post_is_story"])
        guess, truth = statistics.mean(said), statistics.mean(case["post_is_story"])
        share_errors.append(abs(guess - truth))
        zones[f"{zone(truth)}->{zone(guess)}"] += 1
    return {"M1_posts": confusion(posts), "M2_kind": confusion(kind), "M3_same": confusion(same),
            "share_error": statistics.mean(share_errors), "zones": dict(zones)}


def score_gemma(cases):
    """Score the answers the pipeline stored for the same clusters."""

    return {"M2_kind": confusion((case["gemma"]["one_story"] >= THRESHOLD, case["share"] > HALF) for case in cases),
            "M3_same": confusion((given >= THRESHOLD, share > HALF) for case in cases
                                 for given, share in zip(case["gemma"]["same"], case["same_share"]) if share is not None)}


def main():
    """Print the report: every model on the clusters all of them answered, then each one on everything it answered."""

    data = json.loads(pathlib.Path(sys.argv[1]).read_text())
    stored = [json.loads(path.read_text()) for path in sorted(pathlib.Path(sys.argv[2]).glob("*.json"))]
    by_model = {model: {(row["kind"], row["case"]): row for row in stored if row["model"] == model} for model in PRICE_PER_MILLION}
    answered = {model: {case["id"] for case in data["clusters"] if all((kind, case["id"]) in answers for kind in ("cluster", "posts"))}
                for model, answers in by_model.items()}
    shared = [case for case in data["clusters"] if all(case["id"] in ids for ids in answered.values())]
    report = {"clusters": len(data["clusters"]), "shared_clusters": len(shared), "gemma_shared": score_gemma(shared),
              "gemma_all": score_gemma(data["clusters"])}
    for model, price in PRICE_PER_MILLION.items():
        answers = by_model[model]
        tokens = {kind: sum(input_tokens(answers[kind, case["id"]]["response"]["usage"]) for case in shared) for kind in ("cluster", "posts")}
        own = [case for case in data["clusters"] if case["id"] in answered[model]]
        report[model] = {"unanswered": len(data["clusters"]) - len(own), "shared": score_model(shared, answers), "own": score_model(own, answers),
                         "shared_input_tokens": tokens, "shared_usd_at_list_price": sum(tokens.values()) * price / 1e6,
                         "median_seconds": statistics.median(row["seconds"] for row in answers.values())}
    print(json.dumps(report, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
