"""Ask in two calls: the cluster alone (kind, advertising), then the cluster against the topics (same story).

Runs inside the processor container: python judge_split.py cases.json out.jsonl
Same questions, posts and model as judge_ads.py, so the only change is the split.
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from judge import KIND, render, same_question
from judge_ads import ADVERTISING
from trend_processor.config import LLMSettings
from trend_processor.processing.llm_clients import build_llm_client


def main():
    """Judge every case once with two calls and write one JSON line per case."""
    settings = LLMSettings.from_env(os.environ)
    client = build_llm_client(settings)
    model = settings.resolved_decision_model

    def run(case):
        text, numbers = render(case)
        alone, _ = render({**case, "candidates": []})
        results = [client.decisions.create(model=model, input=alone, questions=[KIND, ADVERTISING])]
        if numbers:
            results.append(client.decisions.create(model=model, input=text, questions=list(map(same_question, numbers))))
        answers = {a.name: {p.value: round(p.probability, 4) for p in (a.probabilities or ())}
                   for result in results for a in result.answers if a.type == "choice"}
        return {"id": case["id"], "model": model, "answers": answers, "input_tokens": sum(r.usage.input_tokens for r in results)}

    with ThreadPoolExecutor(6) as pool, open(sys.argv[2], "w") as out:
        for row in pool.map(run, json.load(open(sys.argv[1]))):
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
