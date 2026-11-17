"""SELECT_DOCUMENTS: freeze the documents that take part in Processing at T."""

from __future__ import annotations

import logging
from datetime import timedelta

from trend_processor.config import Settings
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import (
    RUN_DOCUMENTS,
    eligible_documents,
    excluded_flag_counts,
    write_run_documents,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.select_documents")


class SelectDocumentsStep:
    """Apply the rule filters (version, junk flags, cluster window) once and store the result per run.

    Later steps read `run_documents` instead of re-querying `item_documents`, so every step of a run
    and every retry sees the same input.
    """

    def __init__(self, settings: Settings, version: str = PREPROCESSING_VERSION) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            version: Document version to select; experiments compare versions, the worker uses its own.
        """

        self._settings = settings
        self._version = version

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Select eligible documents of the cluster window ending at T.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters `documents_selected` and `documents_excluded_<flag>` for every excluding flag.
        """

        params, evaluated_at = job_input.parameters, job_input.evaluated_at
        start = evaluated_at - timedelta(hours=params.cluster_window_hours)
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            documents = eligible_documents(db, version=self._version, start=start, end=evaluated_at)
            context.checkpoint()
            selected = write_run_documents(db[RUN_DOCUMENTS], documents, run_id=context.run_id, evaluated_at=evaluated_at)
            excluded = excluded_flag_counts(db, version=self._version, start=start, end=evaluated_at)
        counts = {"documents_selected": selected, **{f"documents_excluded_{name}": count for name, count in excluded.items()}}
        logger.info("documents selected", extra={"run_id": context.run_id, "step": "SELECT_DOCUMENTS", "counts": counts})
        return StepResult(counts, {"preprocessing_version": self._version})
