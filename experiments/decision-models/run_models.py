"""Send the exported set to the models on SandBase and store the raw answers.

Usage: SANDBASE_API_KEY=... python3 run_models.py <set.json> <answers dir> [limit]

Stdlib only. An answer already on disk is not asked again, so an interrupted run resumes without paying twice.
"""

import concurrent.futures
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

BASE = "https://api.sandbase.ai/v1"
JUDGES = ("typesafe/jev-1.16", "google/gemini-decision-2")
WRITER = "deepseek/deepseek-v4.1-flash:free"
MATTER_RULE = (
    "A post counts when it mentions or clearly refers to the same event, case, product, show or competition as the topic's "
    "matter, whether it reports, reviews, jokes, sells, asks or reacts, and also when it covers another participant, moment "
    "or consequence of it. A post about a different event, case, product or competition that only shares the field does not "
    "count."
)
# SandBase passes each vendor's own field for the evidence through; its Gemini page shows `state`, which is rejected.
EVIDENCE_FIELD = {"typesafe/jev-1.16": "state", "google/gemini-decision-2": "input"}
RETRYABLE = {429, 500, 502, 503, 504}


def post(path, body, attempts=4):
    """POST JSON and return `(status, payload, seconds)`; a final failure is returned, not raised, so it is recorded."""

    request = urllib.request.Request(BASE + path, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {os.environ['SANDBASE_API_KEY']}",
        "User-Agent": "decision-benchmark/1.0"})
    for attempt in range(attempts):
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return response.status, json.load(response), time.monotonic() - started
        except urllib.error.HTTPError as error:
            status, payload = error.code, error.read().decode(errors="replace")[:600]
        except (urllib.error.URLError, TimeoutError) as error:
            status, payload = 0, str(error)
        if status not in RETRYABLE | {0} or attempt == attempts - 1:
            return status, payload, time.monotonic() - started
        time.sleep(5 * 2 ** attempt)


def criteria(questions):
    """Turn the pipeline's question list into the map the endpoint expects, as `JevDecisionsClient` does."""

    return {q["name"]: {"type": q["type"], "instructions": q["instructions"],
                        "criteria": {c["value"]: c["description"] for c in q["choices"]}} for q in questions}


def jobs(data):
    """Yield `(kind, case id, model, path, body)` for every request."""

    for model in JUDGES:
        for case in data["clusters"]:
            yield "cluster", case["id"], model, "/decisions", {
                "model": model, EVIDENCE_FIELD[model]: case["cluster_text"], "questions": criteria(case["questions"])}
            state = "\n".join([f"Topic subject: {case['topic']['subject']}", f"Topic matter: {case['topic']['matter']}", MATTER_RULE,
                               "Posts:", *(f"{n}. {text}" for n, text in enumerate(case["posts"], start=1))])
            yield "posts", case["id"], model, "/decisions", {"model": model, EVIDENCE_FIELD[model]: state, "questions": {
                f"post_{n}": {"type": "noul", "instructions": f"Post {n} counts as being about the topic's matter."}
                for n in range(1, len(case["posts"]) + 1)}}
    for case in data["topics"]:
        yield "writing", case["id"], WRITER, "/chat/completions", {
            "model": WRITER, "reasoning_effort": "none", "max_tokens": 4000,
            "messages": [{"role": "system", "content": data["instructions"]}, {"role": "user", "content": case["input"]}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "TopicBirth", "strict": True, "schema": data["schema"]}}}


def main():
    """Run every missing request, four at a time."""

    data, out = json.loads(pathlib.Path(sys.argv[1]).read_text()), pathlib.Path(sys.argv[2])
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else None
    out.mkdir(parents=True, exist_ok=True)
    todo, seen = [], {}
    for kind, case, model, path, body in jobs(data):
        group = (kind, model)
        seen[group] = seen.get(group, 0) + 1
        target = out / f"{kind}__{model.replace('/', '_').replace(':', '_')}__{case.replace(':', '_')}.json"
        if (limit is None or seen[group] <= limit) and not target.exists():
            todo.append((target, kind, case, model, path, body))

    def run(job):
        """Ask once and store the answer; failures are printed and left off disk, so a rerun tries them again."""

        target, kind, case, model, path, body = job
        status, payload, seconds = post(path, body)
        if status != 200:
            print("FAILED", kind, model, status, payload)
            return False
        target.write_text(json.dumps({"kind": kind, "case": case, "model": model, "seconds": seconds, "response": payload},
                                     ensure_ascii=False))
        return True

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        done = list(pool.map(run, todo))
    print("asked", len(done), "failed", done.count(False))


main()
