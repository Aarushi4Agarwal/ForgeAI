"""Execution event logging.

Every event is persisted twice, deliberately:
* SQLite ``run_events`` – queried by the UI (live progress, activity feed).
* ``logs/execution.jsonl`` in the run directory – a portable, committable
  record that survives independently of the database.
"""

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.enums import EventLevel, StageKey
from app.models.factory_run import RunEvent
from app.repositories.run_repository import RunRepository
from app.services.reporting.artifact_manager import EXECUTION_LOG, ArtifactManager

logger = get_logger(__name__)


class EventLogger:
    def __init__(self, session: Session, artifacts: ArtifactManager) -> None:
        self.session = session
        self.runs = RunRepository(session)
        self.artifacts = artifacts

    def log(
        self,
        run_id: str,
        event_type: str,
        message: str,
        *,
        stage: StageKey | None = None,
        level: EventLevel = EventLevel.INFO,
        payload: dict[str, Any] | None = None,
    ) -> RunEvent:
        event = self.runs.add_event(
            RunEvent(
                run_id=run_id,
                stage=stage,
                level=level,
                event_type=event_type,
                message=message,
                payload=payload or {},
            )
        )
        # Commit immediately so pollers see progress while the pipeline runs.
        self.session.commit()

        self.artifacts.append_jsonl(
            run_id,
            EXECUTION_LOG,
            {
                "id": event.id,
                "ts": event.created_at.isoformat(),
                "level": level.value,
                "stage": stage.value if stage else None,
                "event": event_type,
                "message": message,
                "payload": event.payload,
            },
        )
        logger.log(
            _LEVELS[level],
            message,
            extra={"context": {"run_id": run_id, "event": event_type, "stage": stage.value if stage else None}},
        )
        return event


_LEVELS = {
    EventLevel.DEBUG: logging.DEBUG,
    EventLevel.INFO: logging.INFO,
    EventLevel.WARNING: logging.WARNING,
    EventLevel.ERROR: logging.ERROR,
}
