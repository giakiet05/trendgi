"""Ask the Decisions API for the cluster kind and, per candidate topic, whether the cluster is the same story.

Runs inside the processor container: python judge.py cases.json out.jsonl REPEATS
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from trend_processor.config import LLMSettings
from trend_processor.processing.llm_clients import build_llm_client

KIND = {"type": "choice", "name": "kind",
        "instructions": "The input describes a new cluster of social media posts made by automatic clustering. Judge what the main body of posts is about.",
        "choices": [
            {"value": "ONE_STORY", "description": "Most posts are about one specific event, case, competition or matter, including its later developments and reactions."},
            {"value": "ONE_FIELD", "description": "Posts share a field or theme but are about many separate events, cases or people."},
            {"value": "MIXED", "description": "Posts have no common event and no common field."}]}


def same_question(number):
    """Build the same-story question of one candidate topic."""
    return {"type": "choice", "name": f"same_{number}",
            "instructions": f"Compare the new cluster with existing topic {number}. Judge the main body of the cluster, not a few posts.",
            "choices": [
                {"value": "SAME", "description": "Same main subject and same main matter. Later developments, reactions, confirmation or denial of that matter count as the same. "
                                                 "If the topic is a general field, the cluster covers that same general field."},
                {"value": "NOT_SAME", "description": "Another matter, even if the field, people or place overlap; or a broad cluster in which the topic's specific matter is only a part."}]}


def render(case):
    """Render the evidence and return it with the candidate numbers that have an identity."""
    lines = [f"New cluster: {case['size']} posts", "Keywords: " + ", ".join(case["keywords"]), "Sample posts:"]
    lines += [f"{i}. {' '.join(p.split())}" for i, p in enumerate(case["posts"], 1)]
    numbers = []
    for i, topic in enumerate(case["candidates"], 1):
        if topic["name"]:
            numbers.append(i)
            lines.append(f"Existing topic {i}: {topic['name']}. {' '.join(topic['summary'].split())}")
    return "\n".join(lines), numbers


def main():
    """Judge every case REPEATS times and write one JSON line per call."""
    settings = LLMSettings.from_env(os.environ)
    client = build_llm_client(settings)
    model = settings.resolved_decision_model
    jobs = [(case, r) for r in range(int(sys.argv[3])) for case in json.load(open(sys.argv[1]))]

    def run(job):
        case, repeat = job
        text, numbers = render(case)
        started = time.time()
        result = client.decisions.create(model=model, input=text, questions=[KIND, *map(same_question, numbers)])
        answers = {a.name: {p.value: round(p.probability, 4) for p in (a.probabilities or ())} if a.type == "choice" else None for a in result.answers}
        return {"id": case["id"], "repeat": repeat, "model": model, "answers": answers, "input_tokens": result.usage.input_tokens,
                "output_tokens": result.usage.output_tokens, "seconds": round(time.time() - started, 2)}

    with ThreadPoolExecutor(4) as pool, open(sys.argv[2], "w") as out:
        for row in pool.map(run, jobs):
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
