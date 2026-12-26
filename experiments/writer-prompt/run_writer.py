"""Write every topic with the running and the proposed prompt on the free model and store the raw answers.

Usage: SANDBASE_API_KEY=... python3 run_writer.py <set.json> <answers dir>

Stdlib only. An answer already on disk is not asked again, so an interrupted run resumes.
"""

import concurrent.futures
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

from prompt import revise

URL = "https://api.sandbase.ai/v1/chat/completions"
MODEL = "deepseek/deepseek-v4.1-flash:free"
VERSIONS, DRAWS, WORKERS, ATTEMPTS = ("old", "new"), (1, 2), 2, 6
RETRYABLE = {0, 429, 500, 502, 503, 504, 520, 522, 524}


def answer_path(folder, topic_id, version, draw):
    """Return where one answer is stored."""

    return pathlib.Path(folder) / f"{topic_id}__{version}__{draw}.json"


def request_body(data, case, version, model=MODEL):
    """Build one chat request.

    Raises:
        ValueError: The model is not a free one; this experiment must cost nothing.
    """

    if not model.endswith(":free"):
        raise ValueError(f"only free models are allowed: {model}")
    instructions = data["instructions"] if version == "old" else revise(data["instructions"])
    return {"model": model, "reasoning_effort": "none", "max_tokens": 4000,
            "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": case["input"]}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "TopicBirth", "strict": True, "schema": data["schema"]}}}


def ask(body):
    """POST one request; return `(status, payload, seconds, attempts)`. A final failure is returned, not raised."""

    request = urllib.request.Request(URL, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {os.environ['SANDBASE_API_KEY']}",
        "User-Agent": "writer-benchmark/1.0"})
    for attempt in range(1, ATTEMPTS + 1):
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=240) as response:
                return response.status, json.load(response), time.monotonic() - started, attempt
        except urllib.error.HTTPError as error:
            status, payload = error.code, error.read().decode(errors="replace")[:400]
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as error:
            status, payload = 0, str(error)
        print("retry", attempt, status, payload[:200].replace("\n", " "), flush=True)
        if status not in RETRYABLE:
            break
        if attempt < ATTEMPTS:
            time.sleep(min(10 * 2 ** (attempt - 1), 120))
    return status, payload, 0.0, attempt


def main():
    """Ask every missing question; the decisive first draw runs before the second."""

    data, out = json.loads(pathlib.Path(sys.argv[1]).read_text()), pathlib.Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    todo = [(case, version, draw) for draw in DRAWS for case in data["topics"] for version in VERSIONS
            if not answer_path(out, case["id"], version, draw).exists()]

    def run(job):
        """Ask once and store the answer; failures stay off disk, so a rerun tries them again."""

        case, version, draw = job
        status, payload, seconds, attempts = ask(request_body(data, case, version))
        if status != 200:
            print("FAILED", case["id"], version, draw, status, flush=True)
            return False
        answer_path(out, case["id"], version, draw).write_text(json.dumps(
            {"seconds": seconds, "attempts": attempts, "response": payload}, ensure_ascii=False))
        print("ok", case["id"], version, draw, f"{seconds:.0f}s", payload.get("model"), flush=True)
        return True

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        done = list(pool.map(run, todo))
    print("asked", len(done), "failed", done.count(False), flush=True)


if __name__ == "__main__":
    main()
