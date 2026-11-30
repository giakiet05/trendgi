"""Unit tests for the OpenAI labeling runner (no network access)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from label_openai import (
    BatchResult,
    Prices,
    Usage,
    _backoff_seconds,
    batch_id_from_custom_id,
    build_batch_jsonl,
    encode_multipart,
    estimate_cost,
    load_env_key,
    parse_batch_output,
    pending_batch_ids,
    repair_near_miss_ids,
    build_label_schema,
    build_request_body,
    edit_distance,
    extract_output_items,
    find_completed_batch_ids,
    label_batch,
    write_checkpoint,
)
from trend_taxonomy import ALL_LABELS


def make_doc(item_id: str, text: str = "Bài viết mẫu") -> dict[str, object]:
    """Build a minimal exported document for tests."""

    return {
        "content_item_id": item_id,
        "source": "news",
        "channel": "news:example.vn",
        "published_at": "2026-10-25T04:00:00Z",
        "title": f"Tiêu đề {item_id}",
        "text": text,
    }


def make_item(item_id: str, label: str = "noise") -> dict[str, object]:
    """Build one valid model output item."""

    return {"content_item_id": item_id, "label": label, "unsure": False, "reason": "Lý do ngắn."}


def make_response(items: list[object], status: str = "completed") -> dict[str, object]:
    """Wrap output items in a Responses API payload shape."""

    return {
        "status": status,
        "output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps({"items": items})}]},
        ],
        "usage": {
            "input_tokens": 100,
            "input_tokens_details": {"cached_tokens": 40},
            "output_tokens": 20,
            "output_tokens_details": {"reasoning_tokens": 5},
        },
    }


class FakeClient:
    """Stand-in for ResponsesClient that replays canned responses and records request bodies."""

    def __init__(self, responses: list[dict[str, object]]) -> None:
        self.responses = list(responses)
        self.bodies: list[dict[str, object]] = []

    def create_response(self, body: dict[str, object]) -> dict[str, object]:
        """Record the body and return the next canned response."""

        self.bodies.append(body)
        return self.responses.pop(0)


class SchemaAndBodyTests(unittest.TestCase):
    """Request construction."""

    def test_schema_label_enum_is_closed_taxonomy(self) -> None:
        schema = build_label_schema()
        item_schema = schema["properties"]["items"]["items"]  # type: ignore[index]
        self.assertEqual(item_schema["properties"]["label"]["enum"], list(ALL_LABELS))
        self.assertFalse(item_schema["additionalProperties"])
        self.assertEqual(set(item_schema["required"]), {"content_item_id", "label", "unsure", "reason"})

    def test_body_has_strict_format_and_all_ids(self) -> None:
        docs = [make_doc("a"), make_doc("b")]
        body = build_request_body("gpt-6-luna", "PROMPT", docs, reasoning_effort="low")
        self.assertEqual(body["instructions"], "PROMPT")
        self.assertTrue(body["text"]["format"]["strict"])  # type: ignore[index]
        self.assertEqual(body["reasoning"], {"effort": "low"})
        self.assertIn("content_item_id: a", body["input"])  # type: ignore[operator]
        self.assertIn("content_item_id: b", body["input"])  # type: ignore[operator]
        self.assertIn("Label each of the 2 posts", body["input"])  # type: ignore[operator]

    def test_body_omits_reasoning_when_not_set(self) -> None:
        body = build_request_body("m", "P", [make_doc("a")], reasoning_effort=None)
        self.assertNotIn("reasoning", body)


class ExtractOutputTests(unittest.TestCase):
    """Parsing of Responses API payloads."""

    def test_extracts_items_and_skips_non_message_entries(self) -> None:
        items = extract_output_items(make_response([make_item("a")]))
        self.assertEqual(items, [make_item("a")])

    def test_incomplete_response_raises(self) -> None:
        payload = make_response([make_item("a")], status="incomplete")
        payload["incomplete_details"] = {"reason": "max_output_tokens"}
        with self.assertRaisesRegex(ValueError, "incomplete"):
            extract_output_items(payload)

    def test_refusal_raises(self) -> None:
        payload = {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]}
        with self.assertRaisesRegex(ValueError, "refused"):
            extract_output_items(payload)

    def test_invalid_json_raises(self) -> None:
        payload = {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": "{oops"}]}]}
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            extract_output_items(payload)

    def test_missing_text_raises(self) -> None:
        with self.assertRaisesRegex(ValueError, "no output_text"):
            extract_output_items({"status": "completed", "output": []})


class LabelBatchTests(unittest.TestCase):
    """Retry behavior of label_batch."""

    def setUp(self) -> None:
        self.texts = {item_id: make_doc(item_id) for item_id in ("a", "b", "c")}

    def test_retries_only_missing_and_invalid_items(self) -> None:
        first = make_response([make_item("a", "bigbang"), {"content_item_id": "b", "label": "fake", "unsure": False, "reason": "x"}])
        second = make_response([make_item("b"), make_item("c", "ecco")])
        client = FakeClient([first, second])
        result = label_batch(client, "m", "P", 7, ["a", "b", "c"], self.texts, None)  # type: ignore[arg-type]

        self.assertEqual(result.missing, [])
        self.assertEqual([item["content_item_id"] for item in result.items], ["a", "b", "c"])
        self.assertEqual(result.items[2]["label"], "ecco")
        self.assertEqual(result.retried_items, 2)
        self.assertEqual(len(client.bodies), 2)
        retry_input = client.bodies[1]["input"]
        self.assertNotIn("content_item_id: a", retry_input)  # type: ignore[operator]
        self.assertIn("content_item_id: b", retry_input)  # type: ignore[operator]
        self.assertEqual(result.usage.calls, 2)
        self.assertEqual(result.usage.input_tokens, 200)
        self.assertEqual(result.usage.cached_tokens, 80)

    def test_reports_missing_after_retry_rounds(self) -> None:
        responses = [make_response([make_item("a")])] + [make_response([]) for _ in range(2)]
        client = FakeClient(responses)
        result = label_batch(client, "m", "P", 1, ["a", "b"], self.texts, None, retry_rounds=2)  # type: ignore[arg-type]
        self.assertEqual(result.missing, ["b"])
        self.assertEqual(len(client.bodies), 3)

    def test_unusable_response_is_retried(self) -> None:
        bad = make_response([make_item("a")], status="incomplete")
        good = make_response([make_item("a")])
        client = FakeClient([bad, good])
        result = label_batch(client, "m", "P", 1, ["a"], self.texts, None)  # type: ignore[arg-type]
        self.assertEqual(result.missing, [])
        self.assertTrue(any("incomplete" in warning for warning in result.warnings))


class CheckpointTests(unittest.TestCase):
    """Skipping of completed batches and checkpoint format."""

    def test_completed_requires_full_coverage(self) -> None:
        plan = [
            {"batch_id": 0, "content_item_ids": ["a", "b"]},
            {"batch_id": 1, "content_item_ids": ["c", "d"]},
            {"batch_id": 2, "content_item_ids": ["e"]},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            old_dir = Path(tmp) / "batches_codex"
            new_dir = Path(tmp) / "batches_luna"
            old_dir.mkdir()
            (old_dir / "batch_0000.json").write_text(json.dumps({"items": [make_item("a"), make_item("b")]}), encoding="utf-8")
            (old_dir / "batch_0001.json").write_text(json.dumps({"items": [make_item("c")]}), encoding="utf-8")
            result = BatchResult(batch_id=2, items=[make_item("e")])
            write_checkpoint(new_dir, result, "gpt-6-luna")

            completed = find_completed_batch_ids(plan, [new_dir, old_dir, Path(tmp) / "missing"])
            self.assertEqual(completed, {0, 2})

            payload = json.loads((new_dir / "batch_0002.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["model"], "gpt-6-luna")
            self.assertEqual(payload["mode"], "candidate")
            self.assertEqual(payload["count"], 1)
            self.assertFalse((new_dir / "batch_0002.json.tmp").exists())


class BackoffAndUsageTests(unittest.TestCase):
    """Backoff timing and usage accounting."""

    def test_retry_after_header_is_honored_and_capped(self) -> None:
        self.assertEqual(_backoff_seconds(1, "7"), 7.0)
        self.assertEqual(_backoff_seconds(1, "999"), 60.0)

    def test_exponential_backoff_without_header(self) -> None:
        delay = _backoff_seconds(3, None)
        self.assertGreaterEqual(delay, 8.0)
        self.assertLess(delay, 9.0)

    def test_usage_tolerates_missing_fields(self) -> None:
        usage = Usage()
        usage.add_response(None)
        usage.add_response({"input_tokens": 10, "output_tokens": 3})
        self.assertEqual(usage.to_dict(), {"input_tokens": 10, "cached_tokens": 0, "output_tokens": 3, "reasoning_tokens": 0, "calls": 2})



class BatchApiTests(unittest.TestCase):
    """Batch API input building, output parsing, registry and spend."""

    def test_jsonl_has_one_request_per_batch(self) -> None:
        texts = {i: make_doc(i) for i in ("a", "b", "c")}
        plan = [{"batch_id": 3, "content_item_ids": ["a", "b"]}, {"batch_id": 12, "content_item_ids": ["c"]}]
        lines = build_batch_jsonl(plan, texts, "gpt-6-luna", "P", None).decode("utf-8").strip().split("\n")
        self.assertEqual(len(lines), 2)
        first = json.loads(lines[0])
        self.assertEqual(first["custom_id"], "batch_0003")
        self.assertEqual(first["url"], "/v1/responses")
        self.assertEqual(first["body"]["model"], "gpt-6-luna")
        self.assertEqual(batch_id_from_custom_id(json.loads(lines[1])["custom_id"]), 12)

    def test_custom_id_rejects_garbage(self) -> None:
        with self.assertRaises(ValueError):
            batch_id_from_custom_id("job_x")

    def test_parse_output_splits_success_incomplete_and_failure(self) -> None:
        plan = {1: ["a", "b"], 2: ["c"], 3: ["d"]}
        lines = [
            {"custom_id": "batch_0001", "response": {"status_code": 200, "body": make_response([make_item("a"), make_item("b")])}, "error": None},
            {"custom_id": "batch_0002", "response": {"status_code": 200, "body": make_response([])}, "error": None},
            {"custom_id": "batch_0003", "response": {"status_code": 429, "body": {"error": "rate"}}, "error": None},
        ]
        results, failures = parse_batch_output("\n".join(json.dumps(line) for line in lines), plan)
        by_id = {r.batch_id: r for r in results}
        self.assertEqual(by_id[1].missing, [])
        self.assertEqual(len(by_id[1].items), 2)
        self.assertEqual(by_id[2].missing, ["c"])
        self.assertEqual([batch_id for batch_id, _ in failures], [3])
        self.assertEqual(by_id[1].usage.input_tokens, 100)

    def test_pending_ids_ignore_collected_and_failed_jobs(self) -> None:
        jobs = [
            {"batch_ids": [1, 2], "status": "in_progress", "collected": False},
            {"batch_ids": [3], "status": "completed", "collected": True},
            {"batch_ids": [4], "status": "failed", "collected": False},
        ]
        self.assertEqual(pending_batch_ids(jobs), {1, 2})

    def test_estimate_cost_separates_cached_input(self) -> None:
        usage = Usage(input_tokens=1_000_000, cached_tokens=400_000, output_tokens=200_000)
        cost = estimate_cost(usage, Prices(input=0.05, cached_input=0.005, output=0.25))
        self.assertAlmostEqual(cost, 0.6 * 0.05 + 0.4 * 0.005 + 0.2 * 0.25)

    def test_env_key_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text("# c\nOTHER=1\nexport OPENAI_API_KEY=\"sk-test\"\n", encoding="utf-8")
            self.assertEqual(load_env_key(env, "OPENAI_API_KEY"), "sk-test")
            self.assertEqual(load_env_key(env, "MISSING"), "")

    def test_multipart_contains_fields_and_file(self) -> None:
        body, content_type = encode_multipart({"purpose": "batch"}, "file", "x.jsonl", b'{"a":1}\n')
        boundary = content_type.split("boundary=")[1]
        self.assertIn(b'name="purpose"\r\n\r\nbatch', body)
        self.assertIn(b'filename="x.jsonl"', body)
        self.assertTrue(body.endswith(f"--{boundary}--\r\n".encode()))



class RepairIdsTests(unittest.TestCase):
    """Near-miss UUID repair."""

    A = "0ded88b0-641f-5f26-8f16-466e9d882ab9"
    B = "20061b8c-0550-577a-b76a-2ce55447a7a5"

    def test_edit_distance(self) -> None:
        self.assertEqual(edit_distance("abc", "abc", 3), 0)
        self.assertEqual(edit_distance("abc", "abxc", 3), 1)
        self.assertEqual(edit_distance("abc", "xyzuvw", 2), 3)

    def test_repairs_unique_near_miss(self) -> None:
        raw = [make_item(self.A[:-1] + "0"), make_item(self.B)]
        items, warnings = repair_near_miss_ids([self.A, self.B], raw)
        self.assertEqual(items[0]["content_item_id"], self.A)  # type: ignore[index]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(raw[0]["content_item_id"], self.A[:-1] + "0")

    def test_extra_char_is_repaired(self) -> None:
        items, _ = repair_near_miss_ids([self.A], [make_item(self.A + "7")])
        self.assertEqual(items[0]["content_item_id"], self.A)  # type: ignore[index]

    def test_far_or_already_returned_ids_are_not_repaired(self) -> None:
        far = "ffffffff-ffff-ffff-ffff-ffffffffffff"
        items, warnings = repair_near_miss_ids([self.A], [make_item(far)])
        self.assertEqual(items[0]["content_item_id"], far)  # type: ignore[index]
        self.assertEqual(warnings, [])
        # The near-miss target is already present, so the typo must not overwrite it.
        items, warnings = repair_near_miss_ids([self.A], [make_item(self.A), make_item(self.A[:-1] + "0")])
        self.assertEqual(warnings, [])

    def test_two_typos_claiming_same_target_are_skipped(self) -> None:
        raw = [make_item(self.A[:-1] + "0"), make_item(self.A[:-1] + "1")]
        items, warnings = repair_near_miss_ids([self.A], raw)
        self.assertEqual(warnings, [])

    def test_parse_output_uses_repair(self) -> None:
        line = {"custom_id": "batch_0005", "response": {"status_code": 200, "body": make_response([make_item(self.A + "7", "ecco")])}}
        results, failures = parse_batch_output(json.dumps(line), {5: [self.A]})
        self.assertEqual(failures, [])
        self.assertEqual(results[0].missing, [])
        self.assertEqual(results[0].items[0]["label"], "ecco")
        self.assertTrue(any("repaired" in warning for warning in results[0].warnings))


if __name__ == "__main__":
    unittest.main()
