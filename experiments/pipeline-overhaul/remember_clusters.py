"""Let later series reuse the clusters of series that ran before `PROCESSOR_CLUSTER_CACHE` existed; run inside the processor image.

    python remember_clusters.py SERIES [SERIES ...]
"""

from __future__ import annotations

import sys
from datetime import timezone

from trend_processor.config import Settings
from trend_processor.processing.embedding import identity_of
from trend_processor.steps.embed_documents import require_embedding
from trend_processor.storage.cluster_cache import fingerprint, remember
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import selected_documents, vector_key
from trend_processor.worker.schemas import ProcessingParameters


def main() -> None:
    """Index every finished CLUSTER_DOCUMENTS step of the given series by its input."""

    settings = Settings.from_env()
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        for series in sys.argv[1:]:
            found = 0
            for run in db.pipeline_runs.find({"parameters.topic_namespace": series}).sort("evaluated_at", 1):
                step = next((step for step in run["steps"] if step["name"] == "CLUSTER_DOCUMENTS" and step["status"] == "COMPLETED"), None)
                if not step or not (counts := step["attempts"][-1].get("counts")):
                    continue
                params = ProcessingParameters.model_validate(run["parameters"])
                identity = identity_of(require_embedding(settings, params))
                moment = run["evaluated_at"]
                moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
                documents = [document.id for document in selected_documents(db, run["_id"], kept_only=True)]
                remember(db, fingerprint(documents, vector_key(identity.key, params.compose_recipe), params, moment.isoformat()), run["_id"], counts)
                found += 1
            print(series, found, "runs")


if __name__ == "__main__":
    main()
