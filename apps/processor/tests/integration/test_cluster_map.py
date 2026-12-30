"""Run the real clustering step and its map against an isolated MongoDB."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from scenario import Scenario
from trend_processor.steps.cluster_documents import ClusterDocumentsStep


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class ClusterMapStepIntegrationTests(unittest.TestCase):
    """The map is a picture: it must be complete when drawn and must never fail the run."""

    def test_map_output_and_failed_projection(self) -> None:
        """The real step persists a bounded map; a projection error leaves clustering successful."""

        world = Scenario("processor_cluster_map_it")
        self.addCleanup(world.close)
        world.posts("vang", 30)
        run_id = world.run(until="EMBED_DOCUMENTS").run_id
        job, context = world.job(), world.context(run_id)
        result = ClusterDocumentsStep(world.settings)(job, context)
        artifact = world.db["run_cluster_maps"].find_one({"_id": run_id})
        self.assertEqual((artifact["total_documents"], artifact["sampled_documents"], len(artifact["points"])), (55, 55, 55))
        self.assertEqual(set(artifact["projections"]), {"pca_2d", "umap_2d"})
        self.assertTrue(all(set(point["positions"]) == {"pca_2d", "umap_2d"} for point in artifact["points"]))
        # The step clusters without texts; the map loads the previews of the points it shows.
        self.assertTrue(all(point["preview"] for point in artifact["points"]))
        with patch("trend_processor.processing.cluster_map.build_cluster_map", side_effect=RuntimeError("projection unavailable")):
            with self.assertLogs("trend_processor.processing.cluster_map", level="WARNING"):
                retried = ClusterDocumentsStep(world.settings)(job, context)
        self.assertEqual(result.counts, retried.counts)
        self.assertEqual(world.db["run_clusters"].count_documents({"run_id": run_id}), 2)


if __name__ == "__main__":
    unittest.main()
