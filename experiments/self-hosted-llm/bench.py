"""Check the self-hosted Qwen endpoint: basic calls, speed, and agreement with stored gpt-6-luna decisions.

Usage: LLM_URL=https://... LLM_KEY_FILE=... LLM_CASES=cases-old58.json python bench.py PATH_TO_topic-matching-llm
Standard library only. Raw post text is read from the local case file and never written to the results.
"""
import json
import math
import os
import statistics
import sys
import time
import types
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LAB = Path(sys.argv[1])
URL = os.environ["LLM_URL"].rstrip("/")
KEY = Path(os.environ["LLM_KEY_FILE"]).read_text().strip()
MODEL = "Qwen/Qwen3.6-35B-A3B-FP8"


def lab_prompts():
    """Load the question texts of the earlier lab without its processor imports."""
    for name in ("trend_processor", "trend_processor.config", "trend_processor.processing", "trend_processor.processing.llm_clients"):
        sys.modules[name] = types.ModuleType(name)
    sys.modules["trend_processor.config"].LLMSettings = None
    sys.modules["trend_processor.processing.llm_clients"].build_llm_client = None
    sys.path.insert(0, str(LAB))
    import judge
    import judge_ads
    return judge, judge_ads.ADVERTISING


def post(path, body=None, key=KEY, timeout=1500):
    """Send one request and return (status, payload, seconds)."""
    headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {key}"} if key else {})
    request = urllib.request.Request(URL + path, json.dumps(body).encode() if body is not None else None, headers)
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read() or b"null"), time.time() - started
    except urllib.error.HTTPError as error:
        return error.code, error.read()[:200].decode(errors="replace"), time.time() - started


def chat(messages, **extra):
    """Call chat completions and raise on any non-200 answer."""
    status, data, seconds = post("/v1/chat/completions", {"model": MODEL, "messages": messages, "temperature": 0, **extra})
    if status != 200:
        raise RuntimeError(f"HTTP {status}: {data}")
    return data, seconds


def decide(text, question):
    """Answer one choice question with a single letter and return its normalised probabilities."""
    letters = "ABC"[: len(question["choices"])]
    options = "\n".join(f"{l}. {c['value']}: {c['description']}" for l, c in zip(letters, question["choices"]))
    # Evidence goes first so questions about the same cluster share the cached prefix.
    prompt = f"{text}\n\nQuestion: {question['instructions']}\n{options}\nAnswer with one letter only."
    data, seconds = chat([{"role": "user", "content": prompt}], max_tokens=1, logprobs=True, top_logprobs=20)
    mass = dict.fromkeys(letters, 0.0)
    for item in data["choices"][0]["logprobs"]["content"][0]["top_logprobs"]:
        if item["token"].strip() in mass:
            mass[item["token"].strip()] += math.exp(item["logprob"])
    total = sum(mass.values())
    if total < 0.5:
        raise RuntimeError(f"letters hold only {total:.2f} of the probability")
    probabilities = {c["value"]: round(mass[l] / total, 4) for l, c in zip(letters, question["choices"])}
    return probabilities, data["usage"], seconds


def score(cases, judged, labels):
    """Score decisions against the draft labels with the 0.7 threshold used by the pipeline."""
    answers = {k: r["answers"] for k, r in judged.items()}
    keep = {k: a["kind"]["ONE_STORY"] >= 0.7 and a["advertising"]["ADVERTISING"] < 0.7 for k, a in answers.items()}
    kind = [(labels[k][0] == "ONE") == (answers[k]["kind"]["ONE_STORY"] >= 0.7) for k in cases if labels[k][0] != "?"]
    pairs = [(want, answers[k][f"same_{i}"]["SAME"] >= 0.7) for k, c in cases.items() if keep[k]
             for i, (t, want) in enumerate(zip(c["candidates"], labels[k][1]), 1) if t["name"] and want in "YN"]
    one = [k for k in cases if labels[k][0] == "ONE"]
    return {"kind_right": f"{sum(kind)}/{len(kind)}", "one_story_kept": f"{sum(answers[k]['kind']['ONE_STORY'] >= 0.7 for k in one)}/{len(one)}",
            "clusters_kept": sum(keep.values()), "same_found": f"{sum(p for w, p in pairs if w == 'Y')}/{sum(w == 'Y' for w, _ in pairs)}",
            "same_wrong": f"{sum(p for w, p in pairs if w == 'N')}/{sum(w == 'N' for w, _ in pairs)}"}


def main():
    """Run every check and write results/bench.json."""
    judge, advertising = lab_prompts()
    out = {}
    _, _, cold = post("/health")
    out["first_health_seconds"] = round(cold, 1)
    out["auth"] = {"no_key": post("/v1/models", key=None)[0], "wrong_key": post("/v1/models", key="x")[0],
                   "good_key": post("/v1/models")[0], "invocations_no_key": post("/invocations", {}, key=None)[0], "metrics": post("/metrics", key=None)[0]}
    print(out, flush=True)

    raw = json.load(open(os.environ["LLM_CASES"]))
    cases = {c["id"]: c for c in raw}
    schema = {"type": "object", "additionalProperties": False, "required": ["name", "summary", "key_points"], "properties": {
        "name": {"type": "string", "maxLength": 80}, "summary": {"type": "string"}, "key_points": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 4}}}

    def write(case):
        text, _ = judge.render({**case, "candidates": []})
        data, seconds = chat([{"role": "system", "content": "Viết bằng tiếng Việt, chỉ dùng thông tin có trong bài. Đặt tên ngắn, tóm tắt 2-3 câu và nêu ý chính của chủ đề."},
                              {"role": "user", "content": text}], max_tokens=800, response_format={"type": "json_schema", "json_schema": {"name": "topic", "strict": True, "schema": schema}})
        return {"id": case["id"], "content": json.loads(data["choices"][0]["message"]["content"]), "usage": data["usage"], "seconds": round(seconds, 2)}

    one_story = [cases[k] for k in ("01a2648b:53", "01a2648b:38", "01a29051:10")]
    solo = [write(c) for c in one_story]
    out["write_single"] = [{**s, "tokens_per_second": round(s["usage"]["completion_tokens"] / s["seconds"], 1)} for s in solo]
    for row in out["write_single"]:
        print(json.dumps(row, ensure_ascii=False), flush=True)
    started = time.time()
    with ThreadPoolExecutor(16) as pool:
        many = list(pool.map(write, raw[-32:]))
    wall = time.time() - started
    out["write_16_parallel"] = {"calls": len(many), "wall_seconds": round(wall, 1), "median_call_seconds": round(statistics.median(m["seconds"] for m in many), 1),
                                "output_tokens_per_second": round(sum(m["usage"]["completion_tokens"] for m in many) / wall), "valid_json": len(many)}
    print(out["write_16_parallel"], flush=True)

    def judge_case(case):
        text, numbers = judge.render(case)
        results = {q["name"]: decide(text, q) for q in [judge.KIND, advertising, *map(judge.same_question, numbers)]}
        return {"id": case["id"], "answers": {k: v[0] for k, v in results.items()}, "input_tokens": sum(v[1]["prompt_tokens"] for v in results.values()),
                "seconds": [round(v[2], 2) for v in results.values()]}

    started = time.time()
    with ThreadPoolExecutor(8) as pool:
        judged = {r["id"]: r for r in pool.map(judge_case, raw)}
    wall = time.time() - started
    calls = [s for r in judged.values() for s in r["seconds"]]
    out["decide_8_parallel"] = {"clusters": len(judged), "calls": len(calls), "wall_seconds": round(wall, 1), "median_call_seconds": statistics.median(calls),
                                "input_tokens": sum(r["input_tokens"] for r in judged.values()), "input_tokens_per_second": round(sum(r["input_tokens"] for r in judged.values()) / wall)}
    labels = {**json.load(open(LAB / "labels.json")), **json.load(open(LAB / "labels-holdout.json"))}
    luna = {r["id"]: r for r in map(json.loads, open(LAB / "results/judge-ads-old58.jsonl"))}
    out["score"] = {"qwen": score(cases, judged, labels), "luna_stored": score(cases, luna, labels)}
    votes = [(judged[k]["answers"][q][list(p)[0]] >= 0.7) == (list(p.values())[0] >= 0.7) for k, r in luna.items() for q, p in r["answers"].items()]
    out["agreement_with_luna"] = f"{sum(votes)}/{len(votes)}"
    out["decisions"] = [{"id": k, "answers": r["answers"]} for k, r in judged.items()]
    print(json.dumps({k: out[k] for k in ("decide_8_parallel", "score", "agreement_with_luna")}, indent=1), flush=True)
    (Path(__file__).parent / "results/bench.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
