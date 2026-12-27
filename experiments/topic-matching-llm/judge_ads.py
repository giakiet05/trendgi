"""Ask the advertising question in the same Decisions call as the cluster kind and the same-story questions.

Runs inside the processor container: python judge_ads.py cases.json out.jsonl
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from judge import KIND, render, same_question
from trend_processor.config import LLMSettings
from trend_processor.processing.llm_clients import build_llm_client

ADVERTISING = {"type": "choice", "name": "advertising",
               "instructions": "Judge who is speaking in most of the sample posts and why. Naming a brand or a product does not make a post advertising.",
               "choices": [
                   {"value": "ADVERTISING", "description": "Most posts are published by or for a seller, brand, shop, agent or affiliate to promote its products, deals, vouchers, sales campaign or promotional event."},
                   {"value": "NOT_ADVERTISING", "description": "Most posts are news, opinions, reactions or entertainment content, including the press or the public discussing a brand, product, scandal, boycott, price or business."}]}


def main():
    """Judge every case once and write one JSON line per case."""
    settings = LLMSettings.from_env(os.environ)
    client = build_llm_client(settings)
    model = settings.resolved_decision_model

    def run(case):
        text, numbers = render(case)
        result = client.decisions.create(model=model, input=text, questions=[KIND, ADVERTISING, *map(same_question, numbers)])
        answers = {a.name: {p.value: round(p.probability, 4) for p in (a.probabilities or ())} for a in result.answers if a.type == "choice"}
        return {"id": case["id"], "model": model, "answers": answers, "input_tokens": result.usage.input_tokens}

    with ThreadPoolExecutor(6) as pool, open(sys.argv[2], "w") as out:
        for row in pool.map(run, json.load(open(sys.argv[1]))):
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
