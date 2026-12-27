"""Write the identity of topics with one prompt on the paid model the pipeline uses. Runs inside the processor container.

Stdin: one JSON object with `jobs` (`key`, `instructions`, `input`) and `schema`. Stdout: one JSON line per answer.
"""

import concurrent.futures
import json
import os
import sys
import time
import urllib.error
import urllib.request

URL = "https://api.sandbase.ai/v1/chat/completions"
MODEL = "deepseek/deepseek-v4.1-flash"
WORKERS, ATTEMPTS = 10, 6


def ask(job, schema):
    """POST one request and return its answer line; a final failure is returned with `error`, not raised."""

    body = {"model": MODEL, "reasoning_effort": "none", "max_tokens": 4000,
            "messages": [{"role": "system", "content": job["instructions"]}, {"role": "user", "content": job["input"]}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "TopicBirth", "strict": True, "schema": schema}}}
    request = urllib.request.Request(URL, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {os.environ['SANDBASE_API_KEY']}",
        "User-Agent": "writer-benchmark/1.0"})
    error = None
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=240) as response:
                payload = json.load(response)
            return {"key": job["key"], "answer": json.loads(payload["choices"][0]["message"]["content"]), "usage": payload.get("usage")}
        except urllib.error.HTTPError as failure:
            error = f"{failure.code} {failure.read().decode(errors='replace')[:200]}"
            if failure.code not in {429, 500, 502, 503, 504, 520, 522, 524}:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError, KeyError) as failure:
            error = repr(failure)[:200]
        time.sleep(min(5 * 2 ** attempt, 60))
    return {"key": job["key"], "error": error}


def main():
    """Answer every job."""

    data = json.load(sys.stdin)
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        for line in pool.map(lambda job: ask(job, data["schema"]), data["jobs"]):
            print(json.dumps(line, ensure_ascii=False), flush=True)


main()
