"""Verify item_observations index migration decouples deduplication from broker Kafka offsets."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from trend_processor.storage.mongo import (
    COMMENTS,
    DOCUMENTS,
    ITEMS,
    OBSERVATIONS,
    ensure_indexes,
)


class ObservationIndexMigrationTests(unittest.TestCase):
    """Ensure legacy unique uq_kafka_coordinates is replaced with a non-unique lookup index."""

    def test_ensure_indexes_drops_legacy_unique_kafka_coordinates_index(self) -> None:
        """Drop unique uq_kafka_coordinates when present and create non-unique kafka_coordinates."""

        obs = MagicMock()
        obs.index_information.return_value = {
            "_id_": {"key": [("_id", 1)]},
            "uq_kafka_coordinates": {"key": [("kafka.topic", 1), ("kafka.partition", 1), ("kafka.offset", 1)], "unique": True},
        }
        db = {OBSERVATIONS: obs, ITEMS: MagicMock(), DOCUMENTS: MagicMock(), COMMENTS: MagicMock()}

        ensure_indexes(db)

        obs.drop_index.assert_called_once_with("uq_kafka_coordinates")
        created_models = obs.create_indexes.call_args.args[0]
        kafka_index = next(model for model in created_models if model.document["name"] == "kafka_coordinates")
        self.assertFalse(kafka_index.document.get("unique", False))

    def test_ensure_indexes_is_noop_for_drop_when_legacy_index_absent(self) -> None:
        """Do not attempt to drop uq_kafka_coordinates on fresh or already-migrated databases."""

        obs = MagicMock()
        obs.index_information.return_value = {"_id_": {"key": [("_id", 1)]}}
        db = {OBSERVATIONS: obs, ITEMS: MagicMock(), DOCUMENTS: MagicMock(), COMMENTS: MagicMock()}

        ensure_indexes(db)

        obs.drop_index.assert_not_called()


if __name__ == "__main__":
    unittest.main()
