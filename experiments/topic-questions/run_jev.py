"""Ask Jev the old and the new question about every chosen case.

Usage:
    python3 run_jev.py <texts.json> <answers dir> --dry-run
    SANDBASE_API_KEY=... python3 run_jev.py <texts.json> <answers dir> --max-usd 0.60 [--limit N]

`texts.json` maps document IDs to crawled text and the answers hold raw model output, so both stay outside the repository.
Requests are stored under a hash of what was sent: an interrupted run resumes without paying twice, cases that would send
the same text share one answer, and a changed prompt is never mixed up with an old answer.
"""

import argparse
import collections
import concurrent.futures
import hashlib
import json
import pathlib
import threading

import common
from trend_processor.processing.cluster_judge import ClusterInput, ExistingTopic, clip_text, questions_for, render_cluster
from trend_processor.processing.topic_inspector import MATTER_QUESTION, PAIR_QUESTION, POST_CHARS, TopicView, render_matter, render_pair

MODEL, USD_PER_MILLION = "typesafe/jev-1.16", 0.042
# Measured on the 57 clusters of `experiments/decision-models`: 2.81 characters of request per token for the cluster
# questions and 2.98 for the post questions. The lower one keeps the estimate on the high side.
CHARS_PER_TOKEN = 2.8
WORKERS, MAX_FAILURES = 4, 10
UNDESCRIBED = "(not described yet)"
INDEX = "index.json"


def tokens_of(body):
    """Estimate the input tokens of a request from its length."""

    return round(len(json.dumps(body, ensure_ascii=False)) / CHARS_PER_TOKEN)


def usd(tokens):
    """Return the list price of input tokens; output is free."""

    return tokens * USD_PER_MILLION / 1e6


def input_tokens(payload):
    """Read the billed input tokens of a stored response, 0 when the provider reported none."""

    usage = payload.get("usage") or {}
    return usage.get("total_input_tokens", usage.get("input_tokens", 0))


def key_of(body):
    """Name a request by what it sends."""

    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


class Prompts:
    """Builds the requests from the chosen cases, with the pipeline's own rendering functions."""

    def __init__(self, texts, topics, helpers):
        """Keep the material.

        Args:
            texts: `{document ID: text}`; every document a case names must be there.
            topics: Entries of `topics.json`.
            helpers: Module of `experiments/decision-models/run_models.py`.
        """

        self._texts, self._topics, self._helpers = texts, {topic["id"]: topic for topic in topics}, helpers

    def _read(self, documents):
        """Return the texts of documents, in order."""

        return [self._texts[document] for document in documents]

    def _request(self, state, questions):
        """Wrap evidence and questions the way SandBase expects them."""

        return {"model": MODEL, self._helpers.EVIDENCE_FIELD[MODEL]: state, "questions": questions}

    def cluster(self, case):
        """Call 1: what the cluster is and which of the compared topics it continues."""

        shown = []
        for row in case["compared"]:
            topic = self._topics[row["topic_id"]]
            if row["unwritten"]:
                first = self._read(topic["first_posts"])
                shown.append(ExistingTopic(topic["id"], common.provisional_name(first[0], topic["id"]), None, first))
            else:
                shown.append(ExistingTopic(topic["id"], topic["subject"], topic["matter"], self._read(topic["anchors"])))
        state = render_cluster(ClusterInput(case["size"], self._read(case["posts"]), shown))
        return self._request(state, self._helpers.criteria(questions_for(len(shown))))

    def _view(self, topic_id, posts):
        """Return what the pair question reads about a topic."""

        topic = self._topics[topic_id]
        return TopicView(topic["subject"], topic["matter"], self._read(posts), self._read(topic["anchors"]))

    def pair(self, case):
        """Call 6: are two existing topics one story."""

        state = render_pair(self._view(case["keep"], case["posts"][0]), self._view(case["drop"], case["posts"][1]))
        return self._request(state, self._helpers.criteria([PAIR_QUESTION]))

    def birth(self, case, *, described=False):
        """New call 2: is a cluster that is about to become a topic the same story as an older topic.

        Args:
            case: Birth case.
            described: Show the identity the topic was given afterwards. Only tells how much the missing identity costs.
        """

        older, newer = case["pair_posts"]
        if described:
            second = self._view(case["topic_id"], newer)
        else:
            second = TopicView(UNDESCRIBED, UNDESCRIBED, self._read(newer), self._read(self._topics[case["topic_id"]]["first_posts"]))
        return self._request(render_pair(self._view(case["older"], older), second), self._helpers.criteria([PAIR_QUESTION]))

    def matter_old(self, case):
        """Call 5 as it is: one question with three choices about the whole sample."""

        topic = self._topics[case["topic_id"]]
        return self._request(render_matter(TopicView(topic["subject"], topic["matter"], self._read(case["posts"]))),
                             self._helpers.criteria([MATTER_QUESTION]))

    def matter_new(self, case):
        """New call 5: one yes-or-no question per post, worded as in `experiments/decision-models`."""

        topic, posts = self._topics[case["topic_id"]], self._read(case["posts"])
        state = "\n".join([f"Topic subject: {topic['subject']}", f"Topic matter: {topic['matter']}", self._helpers.MATTER_RULE, "Posts:",
                           *(f"{number}. {clip_text(post, POST_CHARS)}" for number, post in enumerate(posts, start=1))])
        return self._request(state, {f"post_{number}": {"type": "noul", "instructions": f"Post {number} counts as being about the topic's matter."}
                                     for number in range(1, len(posts) + 1)})

    def jobs(self, cases):
        """Yield `(kind, case ID, request)` for every question."""

        for case in cases["births"]:
            yield "birth_new", case["id"], self.birth(case)
            yield "birth_described", case["id"], self.birth(case, described=True)
            yield "cluster", case["id"], self.cluster(case)
        for case in cases["pairs"]:
            yield "pair", case["id"], self.pair(case)
        for case in cases["clusters"]:
            yield "cluster", case["id"], self.cluster(case)
        for case in cases["topics"]:
            yield "matter_old", case["id"], self.matter_old(case)
            yield "matter_new", case["id"], self.matter_new(case)


class Budget:
    """Counts money already spent and money held for requests under way; safe to share between threads."""

    def __init__(self, limit, spent=0.0):
        """Start from what earlier runs spent."""

        self._limit, self._held, self.spent, self._lock = limit, 0.0, spent, threading.Lock()

    def hold(self, amount):
        """Reserve money for a request; False when it could pass the limit."""

        with self._lock:
            if self.spent + self._held + amount > self._limit:
                return False
            self._held += amount
            return True

    def settle(self, held, cost):
        """Replace a reservation by the real cost."""

        with self._lock:
            self._held -= held
            self.spent += cost


def ask_all(todo, folder, budget, send):
    """Send the missing requests and store every answer as soon as it arrives.

    Stops sending when the budget is used up or after ten failures. A failed request is not stored, so the next run
    tries it again.

    Args:
        todo: `{key: request}`.
        folder: Directory of the stored answers.
        budget: `Budget`.
        send: Function from a request to `(HTTP status, payload)`.

    Returns:
        Counter with `asked`, `failed` and `skipped`.
    """

    count, lock = collections.Counter(), threading.Lock()

    def one(item):
        """Send one request unless the run has to stop."""

        key, body = item
        held = usd(tokens_of(body))
        if count["failed"] >= MAX_FAILURES or not budget.hold(held):
            outcome = "skipped"
        else:
            cost = 0.0
            try:
                status, payload = send(body)
                if status == 200:
                    cost = usd(input_tokens(payload)) or held
                    # Written beside and renamed, so a killed run never leaves half an answer that looks finished.
                    part = folder / f"{key}.part"
                    part.write_text(json.dumps(payload, ensure_ascii=False))
                    part.rename(folder / f"{key}.json")
                    outcome = "asked"
                else:
                    outcome = "failed"
                    print("FAILED", key, status, str(payload)[:300])
            finally:
                budget.settle(held, cost)
        with lock:
            count[outcome] += 1

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one, todo.items()))
    return count


def main():
    """Print the size and price of the test; without `--dry-run`, also ask what is missing."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("texts", type=pathlib.Path)
    parser.add_argument("answers", type=pathlib.Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="build and price every request, send nothing")
    mode.add_argument("--max-usd", type=float, help="stop before all runs together cost more than this")
    parser.add_argument("--limit", type=int, help="send at most this many requests")
    options = parser.parse_args()
    folder = options.answers.resolve()
    if folder.is_relative_to(common.ROOT):
        parser.error("the answers directory must be outside the repository")
    helpers = common.decision_models()
    prompts = Prompts(common.read_json(options.texts), common.read_json(common.HERE / "topics.json")["topics"], helpers)
    requests, index, table = {}, collections.defaultdict(dict), collections.defaultdict(collections.Counter)
    for kind, case, body in prompts.jobs(common.read_json(common.HERE / "cases.json")):
        key = index[kind][case] = key_of(body)
        table[kind]["cases"] += 1
        if key not in requests:
            requests[key] = body
            table[kind].update(requests=1, tokens=tokens_of(body))
    for kind, row in table.items():
        print(f"{kind:16} {row['cases']:5} cases {row['requests']:5} requests {row['tokens']:9} tokens  {usd(row['tokens']):.4f} USD")
    total = sum(row["tokens"] for row in table.values())
    stored = {path.stem for path in folder.glob("*.json")} if folder.exists() else set()
    print(f"{'total':16} {sum(row['cases'] for row in table.values()):5} cases {len(requests):5} requests {total:9} tokens  {usd(total):.4f} USD,"
          f" {len(requests.keys() & stored)} already answered")
    if options.dry_run:
        return
    folder.mkdir(parents=True, exist_ok=True)
    # The scorer finds answers through this file, so it needs no post text.
    (folder / INDEX).write_text(json.dumps(index))
    spent = sum(usd(input_tokens(json.loads(path.read_text()))) for path in folder.glob("*.json") if path.name != INDEX)
    todo = dict(list((key, body) for key, body in requests.items() if key not in stored)[:options.limit])
    budget = Budget(options.max_usd, spent)
    count = ask_all(todo, folder, budget, lambda body: helpers.post("/decisions", body)[:2])
    print(dict(count), f"spent {budget.spent:.4f} USD in all runs")


if __name__ == "__main__":
    main()
