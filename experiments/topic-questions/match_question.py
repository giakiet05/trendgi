"""Try one other wording of the question whether a cluster continues an existing topic (call 1), on half of the stories.

The criteria are in `MATCH-QUESTION.md` and were committed before the first call. Only half B decides.

Usage:
    python3 match_question.py split <old answers dir>                              write match_split.json
    python3 match_question.py ask check|B|aside <texts.json> <new answers dir> --dry-run
    SANDBASE_API_KEY=... python3 match_question.py ask check|B|aside <texts.json> <new answers dir> --max-usd 0.20
    python3 match_question.py score B|aside <old answers dir> <new answers dir>
"""

import argparse
import collections
import json
import pathlib
import random

import common
import rules
import run_jev
import score
from trend_processor.processing.matching import JOINED

SEED, CHECK_CASES = 42, 20
SPLIT = common.HERE / "match_split.json"
GROUPS = ("loose", "clean", "mixed_trend", "benchmark")
# The two stories known to suffer most from the old question; reported apart and never part of the verdict.
ASIDE = ("Cục Trẻ em lấy ý kiến hiến tạng", "Mr Pips lừa đảo")
# Stories that go on in both series under different names, so that one story never lands in both halves.
ACROSS = (("Hoa Kỳ và Iran căng thẳng quân sự", "Hoa Kỳ và Iran đối đầu tại eo biển Hormuz"), ("Quán Nhà Haha ra mắt", "Quán Nhà Haha lên sóng"),
          ("Nga và Ukraine đàm phán hòa bình", "Nga Ukraine đàm phán hòa bình"))
QUESTION = (
    "Most posts of the new cluster are about the matter of existing topic {n}. The matter and the anchor posts were written "
    "when the topic began, so the cluster may show a later stage of it. A post is about the matter when it covers the same "
    "event, case, product, show or competition, including new developments, reactions, consequences, confirmation or denial, "
    "and another side of it. A post is not about the matter when it only shares the field, a person, an organisation or a "
    "place with it."
)


def stories_of(labels):
    """Group topics that tell one story: labelled the same or a part of each other, equally named, or listed in `ACROSS`.

    Args:
        labels: `score.Labels`.

    Returns:
        `{topic ID: story ID}`, where a story is named by its first topic ID.
    """

    parent = {topic_id: topic_id for topic_id in labels.topics}

    def root(topic_id):
        """Follow the links to the topic that stands for the group."""

        while parent[topic_id] != topic_id:
            topic_id = parent[topic_id]
        return topic_id

    def link(first, second):
        """Put two topics into one group."""

        low, high = sorted((root(first), root(second)))
        parent[high] = low

    named = collections.defaultdict(list)
    for topic_id, topic in labels.topics.items():
        named[topic["name"]].append(topic_id)
    for same in named.values():
        for topic_id in same[1:]:
            link(same[0], topic_id)
    for first, second in ACROSS:
        link(named[first][0], named[second][0])
    for row in common.read_json(common.HERE / "labels/pairs.json")["pairs"]:
        if row["label"] in ("SAME", "PART"):
            link(row["older"], row["newer"])
    return {topic_id: root(topic_id) for topic_id in parent}


def halve(weights, seed):
    """Split stories into halves: neighbours in weight are paired and a seeded coin decides who goes where.

    Args:
        weights: `{story: sortable weight}`.
        seed: Seed of the coin.

    Returns:
        `{story: "A" or "B"}`.
    """

    coin, half = random.Random(seed), {}
    ranked = sorted(sorted(weights), key=lambda story: weights[story], reverse=True)
    for start in range(0, len(ranked), 2):
        for story, side in zip(ranked[start:start + 2], coin.choice(("AB", "BA"))):
            half[story] = side
    return half


def scored_clusters(cases):
    """Return the cluster cases that carry labels."""

    return [case for case in cases["clusters"] if case["group"] in GROUPS]


def split(cases, labels, old):
    """Assign every story to half A, half B or the set apart.

    Halves are balanced on how many right joins the old question lost on production data, then on the number of cases.
    """

    story, lost, size = stories_of(labels), collections.Counter(), collections.Counter()
    for case in scored_clusters(cases) + cases["births"]:
        size[story[case["topic_id"]]] += 1
    for case in scored_clusters(cases):
        if case["series"] == common.PROD and labels.truth(case) and not score.joins(decide(old.cluster(case), case), case):
            lost[story[case["topic_id"]]] += 1
    aside = {story[topic_id] for topic_id, topic in labels.topics.items() if topic["name"] in ASIDE}
    half = halve({key: (lost[key], size[key]) for key in size if key not in aside}, SEED)
    return [{"story": key, "half": half.get(key, "aside"), "topics": sorted({topic["name"] for topic_id, topic in labels.topics.items() if story[topic_id] == key}),
             "cases": size[key], "lost": lost[key]} for key in sorted(size)]


def decide(verdict, case):
    """Apply the rule in use to a verdict."""

    return rules.cluster_old(verdict, case["compared"])


def chosen(cases, labels, part):
    """Return the `(clusters, births)` of one part: `check` (a few of half A), `B` or `aside`."""

    story, half = stories_of(labels), {row["story"]: row["half"] for row in common.read_json(SPLIT)}
    wanted = {"check": "A"}.get(part, part)
    clusters, born = ([case for case in rows if half[story[case["topic_id"]]] == wanted] for rows in (scored_clusters(cases), cases["births"]))
    if part == "check":
        return random.Random(SEED).sample(clusters, CHECK_CASES), []
    return clusters, born


def request_for(prompts, case):
    """Build call 1 with only the questions about topics replaced; the evidence and the other two questions stay."""

    body = prompts.cluster(case)
    asked = {name: value for name, value in body["questions"].items() if not name.startswith("same_")}
    asked |= {f"same_{number}": {"type": "noul", "instructions": QUESTION.format(n=number)} for number in range(1, len(case["compared"]) + 1)}
    return {**body, "questions": asked}


class NewAnswers(score.JevAnswers):
    """Reads the answers to the new wording."""

    def cluster(self, case):
        """Return the `ClusterVerdict`, or None when any answer is missing."""

        found, ids = self._found("cluster", case), [row["topic_id"] for row in case["compared"]]
        kind, advertising = self._choice(found, "kind", score.STORIES), self._choice(found, "advertising", ("ADVERTISING",))
        same = [(found.get(f"same_{number}") or {}).get("noul") for number in range(1, len(ids) + 1)]
        if not kind or not advertising or not all(isinstance(value, (int, float)) for value in same):
            return None
        return rules.ClusterVerdict(min(1.0, sum(kind.values())), advertising["ADVERTISING"], dict(zip(ids, same)))

    def tokens(self, case):
        """Return the billed input tokens of the call about a case."""

        return run_jev.input_tokens(common.read_json(self._folder / f"{self._index['cluster'][case['id']]}.json"))


def told_apart(labels):
    """Return a function that tells whether two topics are about different things.

    Two parts of one large event share a story for the split, yet a pair labelled different stays different here.
    """

    story = stories_of(labels)
    named = {frozenset((row["older"], row["newer"])) for row in common.read_json(common.HERE / "labels/pairs.json")["pairs"] if row["label"] == "DIFFERENT"}
    return lambda first, second: story[first] != story[second] or frozenset((first, second)) in named


def is_wrong(case, truth, decision, apart):
    """Tell whether a decision puts a cluster into a topic it does not belong to.

    Args:
        case: Cluster case.
        truth: Whether most of its posts are about the topic it joined in the stored series.
        decision: What the rule decided.
        apart: Function from `told_apart`.
    """

    return decision.action == JOINED and (truth is False or apart(decision.topic_id, case["topic_id"]))


def tally(clusters, born, labels, old, new):
    """Compare both wordings on the same cases.

    Returns:
        Counts without any judgement. `[old, new]` wherever a list has two numbers.
    """

    apart, count, lists = told_apart(labels), collections.defaultdict(lambda: [0, 0]), collections.defaultdict(list)
    flips, tokens, unanswered = collections.Counter(), [0, 0], 0
    for case in clusters + born:
        verdicts = old.cluster(case), new.cluster(case)
        if None in verdicts:
            unanswered += 1
            continue
        fresh, name = case["action"] != JOINED, labels.topics[case["topic_id"]]["name"]
        truth = None if fresh else labels.truth(case)
        tokens = [total + NewAnswers.tokens(source, case) for total, source in zip(tokens, (old, new))]
        flips["one_story"] += len({verdict.one_story >= rules.THRESHOLD for verdict in verdicts}) - 1
        flips["advertising"] += len({verdict.advertising >= rules.THRESHOLD for verdict in verdicts}) - 1
        flips["cases"] += 1
        for side, verdict in enumerate(verdicts):
            decision, series = decide(verdict, case), case["series"]
            if fresh:
                bad = is_wrong(case, None, decision, apart)
                count["births joined to another story"][side] += bad
                count["births joined to the same story"][side] += decision.action == JOINED and not bad
                if bad:
                    lists[f"births wrong {('old', 'new')[side]}"].append(f"{case['id']}: {name} -> {labels.topics[decision.topic_id]['name']}")
                continue
            bad = is_wrong(case, truth, decision, apart)
            count["wrong joins"][side] += bad
            if bad:
                lists[f"wrong {('old', 'new')[side]}"].append(f"{case['id']}: {name} -> {labels.topics[decision.topic_id]['name']}")
            if truth is not None:
                count["one-story mistakes"][side] += (verdict.one_story >= rules.THRESHOLD) != truth
            if truth:
                count[f"right clusters {series}"][side] += 1
                count[f"right joins {series}"][side] += score.joins(decision, case)
                count[f"story: {name}"][side] += score.joins(decision, case)
    return {"unanswered": unanswered, "births": len(born), "counts": dict(count), "flips": dict(flips), "tokens": tokens, "lists": dict(lists)}


def judge(found):
    """Apply the criteria of `MATCH-QUESTION.md` to a tally of half B."""

    count, cases = found["counts"], found["flips"]["cases"]
    before, after = count[f"right joins {common.PROD}"]
    lost = count[f"right clusters {common.PROD}"][0] - before
    births, mistakes, tokens = set(found["lists"].get("births wrong new", ())) - set(found["lists"].get("births wrong old", ())), count["one-story mistakes"], found["tokens"]
    return {"1_wins_back_a_third": [after - before, lost, after - before >= lost / 3],
            "2_at_most_one_more_wrong_join": [count["wrong joins"], count["wrong joins"][1] - count["wrong joins"][0] <= 1],
            "3_no_new_topic_swallowed": [sorted(births), not births],
            "4_other_questions_not_worse": [mistakes, found["flips"], mistakes[1] - mistakes[0] <= 0.02 * cases and found["flips"]["advertising"] <= 0.02 * cases],
            "5_tokens_at_most_30_percent_more": [round(tokens[1] / tokens[0], 4), tokens[1] <= 1.3 * tokens[0]]}


def ask(options, cases, labels):
    """Send the missing calls of one part, within the budget of all parts together."""

    folder = options.new.resolve()
    if folder.is_relative_to(common.ROOT):
        raise SystemExit("the answers directory must be outside the repository")
    helpers = common.decision_models()
    prompts = run_jev.Prompts(common.read_json(options.texts), common.read_json(common.HERE / "topics.json")["topics"], helpers)
    clusters, born = chosen(cases, labels, options.part)
    bodies = {case["id"]: request_for(prompts, case) for case in clusters + born}
    keys = {case_id: run_jev.key_of(body) for case_id, body in bodies.items()}
    requests = {keys[case_id]: body for case_id, body in bodies.items()}
    print(f"{options.part}: {len(clusters)} clusters, {len(born)} births, {len(requests)} requests,"
          f" about {run_jev.usd(sum(map(run_jev.tokens_of, requests.values()))):.4f} USD")
    if options.dry_run:
        return
    folder.mkdir(parents=True, exist_ok=True)
    index = folder / run_jev.INDEX
    known = common.read_json(index)["cluster"] if index.exists() else {}
    index.write_text(json.dumps({"cluster": {**known, **keys}}))
    stored = [path for path in folder.glob("*.json") if path.name != run_jev.INDEX]
    budget = run_jev.Budget(options.max_usd, sum(run_jev.usd(run_jev.input_tokens(common.read_json(path))) for path in stored))
    todo = {key: body for key, body in requests.items() if key not in {path.stem for path in stored}}
    print(dict(run_jev.ask_all(todo, folder, budget, lambda body: helpers.post("/decisions", body)[:2])), f"spent {budget.spent:.4f} USD on this question so far")


def main():
    """Run one step."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("split").add_argument("old", type=pathlib.Path)
    asking = steps.add_parser("ask")
    asking.add_argument("part", choices=("check", "B", "aside"))
    asking.add_argument("texts", type=pathlib.Path)
    asking.add_argument("new", type=pathlib.Path)
    mode = asking.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--max-usd", type=float)
    scoring = steps.add_parser("score")
    scoring.add_argument("part", choices=("check", "B", "aside"))
    scoring.add_argument("old", type=pathlib.Path)
    scoring.add_argument("new", type=pathlib.Path)
    options = parser.parse_args()
    cases, labels = common.read_json(common.HERE / "cases.json"), score.load_labels()
    if options.step == "split":
        rows = split(cases, labels, score.JevAnswers(options.old))
        SPLIT.write_text("[\n" + ",\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n]\n")
        for half in ("A", "B", "aside"):
            print(half, {key: sum(row[key] for row in rows if row["half"] == half) for key in ("cases", "lost")}, "stories", sum(row["half"] == half for row in rows))
    elif options.step == "ask":
        ask(options, cases, labels)
    else:
        found = tally(*chosen(cases, labels, options.part), labels, score.JevAnswers(options.old), NewAnswers(options.new))
        print(json.dumps({**found, **({"criteria": judge(found)} if options.part == "B" else {})}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
