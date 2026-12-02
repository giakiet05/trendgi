"""Tests of the structured-output compliance counting (plan v0.9 P2)."""

from __future__ import annotations

import unittest

from parse_rate import ALL, LIVE, TOPIC_SITE, TREND_SITE, call_outcomes, namespace_filter, render_markdown, run_counters, tally

PAID = {"input_tokens": 1200, "output_tokens": 300}
CACHED = {"input_tokens": 0, "output_tokens": 0}


class CallOutcomeTests(unittest.TestCase):
    """One history record split into its calls."""

    def test_uses_stored_judgement_status(self) -> None:
        """New records carry statuses and the incomplete reason directly."""

        record = {"description_status": "INCOMPLETE", "incomplete_reason": "max_output_tokens",
                  "judgement_status": {"coherence": "OK", "scope": "REFUSED"}, "coherence": "COHERENT", "scope": None}
        self.assertEqual(call_outcomes(record, TOPIC_SITE), [
            ("ANALYZE_TOPICS responses", "INCOMPLETE", "max_output_tokens"),
            ("ANALYZE_TOPICS decisions.coherence", "OK", None),
            ("ANALYZE_TOPICS decisions.scope", "REFUSED", None)])

    def test_infers_refusal_from_missing_choice(self) -> None:
        """Older records without `judgement_status` count a missing answer as refused."""

        record = {"description_status": "OK", "sentiment_choice": "NEGATIVE", "risk": None}
        self.assertEqual([status for _, status, _ in call_outcomes(record, TREND_SITE)], ["OK", "OK", "REFUSED"])

    def test_counts_optional_questions_only_when_asked(self) -> None:
        """`on_story` is counted when the record says it was asked, never inferred for older records."""

        asked = {"description_status": "OK", "judgement_status": {"sentiment": "OK", "risk": "OK", "on_story": "REFUSED"}}
        self.assertEqual([call for call, _, _ in call_outcomes(asked, TREND_SITE)][-1], "ANALYZE_TRENDS decisions.on_story")
        self.assertEqual(call_outcomes(asked, TREND_SITE)[-1][1], "REFUSED")
        legacy = {"description_status": "OK", "sentiment_choice": "NEUTRAL", "risk": "LOW"}
        self.assertEqual(len(call_outcomes(legacy, TREND_SITE)), 3)

    def test_missing_description_status(self) -> None:
        """A record without a description status is reported, not counted as OK."""

        self.assertEqual(call_outcomes({"coherence": "COHERENT", "scope": "EVENT"}, TOPIC_SITE)[0][1], "MISSING")


class TallyTests(unittest.TestCase):
    """Counting over many records."""

    def test_api_rate_excludes_cache_hits(self) -> None:
        """Cache hits count in `all` only; reasons are counted for API calls only."""

        records = [
            {"description_status": "OK", "coherence": "COHERENT", "scope": "EVENT", "usage": PAID},
            {"description_status": "INCOMPLETE", "incomplete_reason": "max_output_tokens", "coherence": "COHERENT",
             "scope": "EVENT", "usage": PAID},
            {"description_status": "REFUSED", "coherence": None, "scope": "EVENT", "usage": PAID},
            {"description_status": "OK", "coherence": "COHERENT", "scope": "EVENT", "usage": CACHED},
        ]
        result = tally(records, TOPIC_SITE)
        responses = result["ANALYZE_TOPICS responses"]
        self.assertEqual({key: responses["api"][key] for key in ("calls", "OK", "REFUSED", "INCOMPLETE")},
                         {"calls": 3, "OK": 1, "REFUSED": 1, "INCOMPLETE": 1})
        self.assertAlmostEqual(responses["api"]["ok_rate"], 1 / 3, places=5)
        self.assertEqual(responses["all"]["calls"], 4)
        self.assertEqual(responses["incomplete_reasons"], {"max_output_tokens": 1})
        self.assertEqual(result["ANALYZE_TOPICS decisions.coherence"]["api"]["REFUSED"], 1)

    def test_empty(self) -> None:
        """No records gives no calls."""

        self.assertEqual(tally([], TREND_SITE), {})


class RunCounterTests(unittest.TestCase):
    """Run counters as a cross-check."""

    def test_sums_latest_completed_attempt(self) -> None:
        """A failed retry is ignored and only the latest completed attempt of a step counts."""

        run = {"stages": [{"steps": [
            {"attempts": [{"status": "COMPLETED", "counts": {"topics_analyzed": 5}},
                          {"status": "COMPLETED", "counts": {"topics_analyzed": 7, "topics_refused": 1, "other": 9}}]},
            {"attempts": [{"status": "FAILED", "counts": {"trends_analyzed": 3}}]},
        ]}]}
        totals = run_counters([run, {"stages": []}])
        self.assertEqual((totals["runs"], totals["topics_analyzed"], totals["topics_refused"]), (2, 7, 1))
        self.assertNotIn("trends_analyzed", totals)
        self.assertNotIn("other", totals)

    def test_reads_flat_mongo_steps(self) -> None:
        """Runs read straight from Mongo keep a flat `steps` list."""

        run = {"steps": [{"attempts": [{"status": "COMPLETED", "counts": {"trends_analyzed": 4, "trends_incomplete": 1}}]}]}
        totals = run_counters([run])
        self.assertEqual((totals["trends_analyzed"], totals["trends_incomplete"]), (4, 1))


class FilterAndRenderTests(unittest.TestCase):
    """Mongo filter and the markdown report."""

    def test_live_matches_null_or_missing(self) -> None:
        """Live data has no namespace; a series matches by name."""

        self.assertEqual(namespace_filter(LIVE, "namespace"), {"$or": [{"namespace": None}, {"namespace": {"$exists": False}}]})
        self.assertEqual(namespace_filter("bt-1", "parameters.topic_namespace"), {"parameters.topic_namespace": "bt-1"})
        self.assertEqual(namespace_filter(ALL, "namespace"), {})

    def test_render(self) -> None:
        """Every call becomes a table row with its OK rate."""

        calls = tally([{"description_status": "OK", "sentiment_choice": "NEUTRAL", "risk": "LOW", "usage": PAID}], TREND_SITE)
        text = render_markdown({"namespaces": {"live": {"calls": calls, "run_counters": {"runs": 1}}}})
        self.assertIn("| ANALYZE_TRENDS responses | 1 | 1 | 0 | 0 | 100.00% | 1 |", text)
        self.assertIn("`runs` 1", text)


if __name__ == "__main__":
    unittest.main()
