"""Time EMBED_DOCUMENTS with 1, 2 and 4 calls in flight and check that the vectors do not depend on it.

Encodes the same posts at every level with the production batching. Nothing is written to the database.

    python embed_calls.py SERIES POSTS OUT_JSON
"""

from __future__ import annotations

import json
import os
import sys
import time

import numpy as np
from pymongo import MongoClient
from trend_processor.config import Settings
from trend_processor.processing.embedding import build_embedder, identity_of
from trend_processor.steps.batching import chunked
from trend_processor.steps.embed_documents import encode_batches
from trend_processor.storage.processing import EMBEDDINGS, load_embeddings, selected_documents

LEVELS = (4, 1, 2, 4)


def main() -> None:
    """Encode the newest run's posts once per level and compare times and vectors."""

    series, limit, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    embedding = Settings.from_env().embedding
    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], tz_aware=True)[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    run_id = db["backtest_series"].find_one({"name": series})["run_ids"][-1]
    documents = selected_documents(db, run_id)[:limit]
    stored = load_embeddings(db[EMBEDDINGS], [document.id for document in documents], identity_of(embedding).key)
    embedder = build_embedder(embedding)
    # The first call pays for the container start, which is not what is measured.
    embedder.encode([document.text for document in documents[:16]])
    rounds, reference = [], None
    for level in LEVELS:
        vectors: dict[str, np.ndarray] = {}

        def store(batch: list, encoded: np.ndarray, into: dict = vectors) -> None:
            """Keep one batch in memory."""

            into.update(zip([document.id for document in batch], encoded, strict=True))

        started = time.perf_counter()
        encode_batches(embedder, list(chunked(documents, embedding.chunk_size)), store, concurrency=level, checkpoint=lambda: None)
        seconds = time.perf_counter() - started
        matrix = np.stack([vectors[document.id] for document in documents])
        reference = matrix if reference is None else reference
        old = np.stack([stored.get(document.id, np.full(matrix.shape[1], np.nan, np.float32)) for document in documents])
        rounds.append({"calls": level, "seconds": round(seconds, 1), "posts_per_second": round(len(documents) / seconds, 1),
                       "min_cosine_to_first_round": round(float((matrix * reference).sum(axis=1).min()), 6),
                       "min_cosine_to_stored": round(float(np.nanmin((matrix * old).sum(axis=1))), 6)})
        print(rounds[-1], flush=True)
    report = {"posts": len(documents), "batch": embedding.chunk_size, "with_stored_vector": len(stored), "rounds": rounds}
    with open(out, "w") as handle:
        json.dump(report, handle, indent=2)


if __name__ == "__main__":
    main()
