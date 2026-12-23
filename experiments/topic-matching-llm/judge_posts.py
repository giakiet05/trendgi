"""Ask the Decisions API about single posts and post pairs; code counts the shares afterwards.

Runs inside the processor container: python judge_posts.py cases.json out.jsonl
Two calls per cluster: `member` (does post i belong to topic t) and `pair` (do two posts tell the same story).
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from trend_processor.config import LLMSettings
from trend_processor.processing.llm_clients import build_llm_client

MIN_COSINE = 0.6  # Candidates below this are not asked; every labelled same pair is above it.


def question(name, instructions, yes, no):
    """Build one YES/NO question."""
    return {"type": "choice", "name": name, "instructions": instructions,
            "choices": [{"value": "YES", "description": yes}, {"value": "NO", "description": no}]}


def render(case):
    """Return the numbered posts and the numbered topics of one case as text, plus usable topic numbers."""
    posts = "\n".join(f"Post {i}: {' '.join(p.split())}" for i, p in enumerate(case["posts"], 1))
    topics = {i: f"Topic {i}: {t['name']}. {' '.join(t['summary'].split())}" for i, t in enumerate(case["candidates"], 1)
              if t["name"] and (t["cos"] is None or t["cos"] >= MIN_COSINE)}
    return posts, topics


def main():
    """Judge every case and write one JSON line per case."""
    settings = LLMSettings.from_env(os.environ)
    client, model = build_llm_client(settings), settings.resolved_decision_model

    def ask(text, questions):
        started = time.time()
        result = client.decisions.create(model=model, input=text, questions=questions)
        answers = {a.name: next((p.probability for p in a.probabilities if p.value == "YES"), None) if a.type == "choice" else None for a in result.answers}
        return answers, result.usage.input_tokens, round(time.time() - started, 2)

    def run(case):
        posts, topics = render(case)
        n = len(case["posts"])
        member, tokens_m, sec_m = ({}, 0, 0.0) if not topics else ask("\n".join([*topics.values(), posts]), [
            question(f"p{i}_t{t}", f"Is post {i} about topic {t}?", "It is about the topic's own subject as named.", "It is about something else, even in the same field.")
            for t in topics for i in range(1, n + 1)])
        pair, tokens_p, sec_p = ask(posts, [
            question(f"p{i}_p{i % n + 1}", f"Are posts {i} and {i % n + 1} about the same specific story?",
                     "Same event, case, competition or matter, including its developments and reactions.", "Different stories, even in the same field.")
            for i in range(1, n + 1)])
        return {"id": case["id"], "model": model, "posts": n, "member": member, "pair": pair, "tokens": [tokens_m, tokens_p], "seconds": [sec_m, sec_p]}

    with ThreadPoolExecutor(4) as pool, open(sys.argv[2], "w") as out:
        for row in pool.map(run, json.load(open(sys.argv[1]))):
            out.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
