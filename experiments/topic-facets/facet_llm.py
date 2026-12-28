"""Send chat jobs to DeepSeek on Sandbase. Runs in a lab container, which holds the key.

Stdin: `model`, `schema` and `jobs` (`key`, `instructions`, `input`). Stdout: one JSON line per answer.
"""

import concurrent.futures
import json
import os
import sys
import time
import urllib.error
import urllib.request

URL = "https://api.sandbase.ai/v1/chat/completions"
WORKERS, ATTEMPTS = 4, 8


def ask(job, data):
    """POST one request; a final failure is returned under `error`, not raised."""

    body = {"model": data["model"], "reasoning_effort": "none", "max_tokens": 3000,
            "messages": [{"role": "system", "content": job["instructions"]}, {"role": "user", "content": job["input"]}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "Facets", "strict": True, "schema": data["schema"]}}}
    request = urllib.request.Request(URL, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {os.environ['SANDBASE_API_KEY']}", "User-Agent": "facet-trial/1.0"})
    error = None
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=240) as response:
                payload = json.load(response)
            return {"key": job["key"], "answer": json.loads(payload["choices"][0]["message"]["content"]), "usage": payload.get("usage"), "tries": attempt + 1}
        except urllib.error.HTTPError as failure:
            error = f"{failure.code} {failure.read().decode(errors='replace')[:200]}"
            if failure.code not in {429, 500, 502, 503, 504, 520, 522, 524}:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError, KeyError) as failure:
            error = repr(failure)[:200]
        time.sleep(min(3 * 2 ** attempt, 45))
    return {"key": job["key"], "error": error}


data = json.load(sys.stdin)
with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
    for line in pool.map(lambda job: ask(job, data), data["jobs"]):
        print(json.dumps(line, ensure_ascii=False), flush=True)
