"""Run the real clustering step and optional map storage against isolated MongoDB."""

import os
import unittest
import uuid
from unittest.mock import patch

import test_trend_processing as fixtures
from trend_processor.steps.base import StepContext
from trend_processor.steps.cluster_documents import ClusterDocumentsStep
from trend_processor.steps.embed_documents import EmbedDocumentsStep
from trend_processor.steps.select_documents import SelectDocumentsStep
from trend_processor.worker.schemas import JobInput


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs isolated test MongoDB")
class ClusterMapStepIntegrationTests(unittest.TestCase):
    """Exercise map creation and failed projection without invoking analyzers or encoders."""

    def test_map_output_and_failed_projection(self) -> None:
        """The real step persists a bounded map; a projection error leaves clustering successful."""
        fixture = fixtures.ProcessingIntegrationTests
        fixture.setUpClass()
        try:
            instance = fixture()
            run_id = str(uuid.uuid4())
            context = StepContext(job_id=str(uuid.uuid4()), run_id=run_id)
            job = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": fixtures.T1.isoformat(), "parameters": fixtures.PARAMETERS})
            SelectDocumentsStep(fixture.settings)(job, context)
            EmbedDocumentsStep(fixture.settings, instance.factory)(job, context)
            result = ClusterDocumentsStep(fixture.settings)(job, context)
            artifact = fixture.db["run_cluster_maps"].find_one({"_id": run_id})
            self.assertIsNotNone(artifact)
            self.assertEqual(artifact["total_documents"], result.counts["documents_clustered"])
            self.assertLessEqual(artifact["sampled_documents"], 2500)
            self.assertEqual(len(artifact["points"]), artifact["sampled_documents"])
            self.assertEqual(artifact["projection"], "umap_2d")
            self.assertEqual(set(artifact["projections"]), {"pca_2d", "umap_2d"})
            self.assertTrue(all(set(point["positions"]) == {"pca_2d", "umap_2d"} for point in artifact["points"]))
            with patch("trend_processor.processing.cluster_map.build_cluster_map", side_effect=RuntimeError("projection unavailable")):
                with self.assertLogs("trend_processor.processing.cluster_map", level="WARNING"):
                    retried = ClusterDocumentsStep(fixture.settings)(job, context)
            self.assertEqual(result.counts, retried.counts)
            self.assertGreater(fixture.db["run_clusters"].count_documents({"run_id": run_id}), 0)
        finally:
            fixture.tearDownClass()
