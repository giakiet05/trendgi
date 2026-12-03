"""Validate backtest population controls and prove disabled analysis never constructs models."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from pydantic import ValidationError

from trend_processor.config import LLMSettings
from trend_processor.detection_backtest import load_series
from trend_processor.steps.analyze_topics import AnalyzeTopicsStep
from trend_processor.steps.analyze_trends import AnalyzeTrendsStep
from trend_processor.steps.base import StepContext
from trend_processor.worker.schemas import JobInput, ProcessingParameters

PARAMETERS = {
    "max_item_age_hours": 720, "cluster_window_hours": 48, "trend_window_hours": 6, "baseline_windows": 4,
    "min_cluster_size": 5, "min_samples": 2, "umap_neighbors": 5, "umap_components": 2,
    "seed": 42, "topic_match_threshold": 0.8, "score": {},
    "lifecycle": {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5,
                  "stable_observations": 3, "falling_windows_to_end": 2}, "detection": {"baseline_days": 1},
}
T = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)


def job(**overrides: object) -> JobInput:
    """Return an EVALUATE input with parameter overrides, raising on invalid values."""

    return JobInput(kind="EVALUATE", evaluated_at=T, parameters={**PARAMETERS, **overrides})


class BacktestParameterTests(unittest.TestCase):
    """Defaults preserve full analysis and all data; explicit subsets are closed and distinct."""

    def test_legacy_defaults_and_five_sources(self) -> None:
        """Legacy parameters keep their behavior and every supported source is accepted."""

        params = ProcessingParameters.model_validate(PARAMETERS)
        self.assertEqual((params.analysis_mode, params.data_sources, params.discovery_scope), ("full", None, "all"))
        for source in ("threads", "tiktok", "youtube", "news", "facebook"):
            self.assertEqual(job(data_sources=[source]).parameters.data_sources, [source])

    def test_invalid_filters_and_modes(self) -> None:
        """Reject empty, duplicate and unknown platforms and unsupported mode/scope values."""

        for overrides in ({"data_sources": []}, {"data_sources": ["news", "news"]}, {"data_sources": ["unknown"]},
                          {"analysis_mode": "topics"}, {"discovery_scope": "expanded_only"}):
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                job(**overrides)

    def test_snapshot_round_trip(self) -> None:
        """Run input serialization retains all selected controls for retry and replay."""

        original = job(analysis_mode="topics_only", data_sources=["news", "facebook"], discovery_scope="seed_only")
        self.assertEqual(JobInput.model_validate_json(original.model_dump_json()), original)


class AnalysisModeTests(unittest.TestCase):
    """Step mode checks run before configuration access, DB access, or model construction."""

    def test_none_never_reads_llm_or_constructs_models(self) -> None:
        """Even LLM_ASSISTED review cannot cause spending when analysis is disabled."""

        factory, reviewer = Mock(side_effect=AssertionError("model constructed")), Mock(side_effect=AssertionError("reviewer constructed"))
        settings = SimpleNamespace()  # Missing llm/mongo proves the skip happens first.
        for step in (AnalyzeTopicsStep(settings, factory, reviewer), AnalyzeTrendsStep(settings, factory)):
            with self.subTest(step=type(step).__name__):
                result = step(job(analysis_mode="none", keyword_review_mode="LLM_ASSISTED"), StepContext(job_id="j", run_id="r"))
                self.assertEqual(result.output, {"skipped_reason": "ANALYSIS_MODE_NONE"})
                self.assertTrue(all(value == 0 for value in result.counts.values()))
        factory.assert_not_called()
        reviewer.assert_not_called()

    def test_topics_only_skips_trend_model(self) -> None:
        """Topic-only runs skip trend analysis even when no LLM configuration can be read."""

        factory = Mock(side_effect=AssertionError("trend model constructed"))
        result = AnalyzeTrendsStep(SimpleNamespace(), factory)(job(analysis_mode="topics_only"), StepContext(job_id="j", run_id="r"))
        self.assertEqual(result.output, {"skipped_reason": "ANALYSIS_MODE_TOPICS_ONLY"})
        factory.assert_not_called()

    def test_enabled_modes_reach_topic_factory(self) -> None:
        """Both full and topic-only modes still initialize the topic analyzer normally."""

        llm = LLMSettings.from_env({"LLM_PROVIDER": "openai", "LLM_MODEL": "fake-model", "LLM_REASONING_EFFORT": "low",
                                    "LLM_MAX_OUTPUT_TOKENS": "1000", "LLM_TIMEOUT_SECONDS": "10",
                                    "LLM_REANALYZE_JACCARD": "0.7", "LLM_INCOHERENT_FLAG_MIN": "0.5"})
        settings = SimpleNamespace(llm=llm, mongo=SimpleNamespace(database="test"))
        for mode in ("full", "topics_only"):
            client = MagicMock()
            client.__enter__.return_value["test"]["topics"].find.return_value.sort.return_value = []
            factory = Mock()
            with self.subTest(mode=mode), patch("trend_processor.steps.analyze_topics.connect", return_value=client):
                result = AnalyzeTopicsStep(settings, factory)(job(analysis_mode=mode), StepContext(job_id="j", run_id="r"))
            factory.assert_called_once_with(llm)
            self.assertNotIn("skipped_reason", result.output)

    def test_exported_series_respects_analysis_mode(self) -> None:
        """Offline rescoring ignores stale topic LLM gates only for runs that disabled analysis."""

        db = MagicMock()
        collections = {name: MagicMock() for name in ("run_documents", "topic_assignments", "item_documents", "topics", "pipeline_runs")}
        db.__getitem__.side_effect = collections.__getitem__
        db["run_documents"].find.return_value = [{"published_at": T}]
        db["topic_assignments"].find.return_value = [{"topic_id": "topic", "document_id": "doc", "content_item_id": "item",
                                                     "source": "news", "published_at": T}]
        db["item_documents"].find.return_value = [{"_id": "doc", "analysis_text": "Stored article text"}]
        db["topics"].find.return_value = [{"_id": "topic", "name": "raw keywords", "analysis": {
            "name": "LLM name", "flagged": True, "scope": "GENERAL", "scope_probabilities": {"GENERAL": 1.0}}}]
        for mode in ("none", "full", "topics_only"):
            db["pipeline_runs"].find.return_value = [{"_id": "run", "evaluated_at": T, "parameters": {**PARAMETERS, "analysis_mode": mode}}]
            with self.subTest(mode=mode), patch("trend_processor.detection_backtest.item_channels", return_value={}):
                loaded = load_series(db, ["run"], [], 0.5)[0].topics[0]
                if mode == "none":
                    self.assertEqual((loaded.name, loaded.flagged, loaded.scope, loaded.scope_probabilities), ("raw keywords", None, None, {}))
                else:
                    self.assertEqual((loaded.name, loaded.flagged, loaded.scope, loaded.scope_probabilities),
                                     ("LLM name", True, "GENERAL", {"GENERAL": 1.0}))


if __name__ == "__main__":
    unittest.main()
