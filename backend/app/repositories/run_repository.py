from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.enums import RunStatus, StageKey
from app.models.factory_run import FactoryRun, RunEvent, RunStage


class RunRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # --- runs -------------------------------------------------------------

    def add(self, run: FactoryRun) -> FactoryRun:
        self.session.add(run)
        self.session.flush()
        return run

    def get(self, run_id: str) -> FactoryRun | None:
        return self.session.get(FactoryRun, run_id)

    def get_or_raise(self, run_id: str) -> FactoryRun:
        run = self.get(run_id)
        if run is None:
            raise NotFoundError(f"Factory run '{run_id}' was not found.", details={"run_id": run_id})
        return run

    def list_runs(self, *, limit: int = 20, offset: int = 0, status: RunStatus | None = None) -> list[FactoryRun]:
        query = select(FactoryRun).order_by(FactoryRun.created_at.desc(), FactoryRun.id.desc())
        if status is not None:
            query = query.where(FactoryRun.status == status)
        return list(self.session.scalars(query.limit(limit).offset(offset)))

    def count(self, *, status: RunStatus | None = None) -> int:
        query = select(func.count()).select_from(FactoryRun)
        if status is not None:
            query = query.where(FactoryRun.status == status)
        return self.session.scalar(query) or 0

    # --- stages -----------------------------------------------------------

    def get_stage(self, run_id: str, key: StageKey) -> RunStage:
        stage = self.session.scalar(
            select(RunStage).where(RunStage.run_id == run_id, RunStage.key == key)
        )
        if stage is None:
            raise NotFoundError(f"Stage '{key.value}' not found for run '{run_id}'.")
        return stage

    # --- events -----------------------------------------------------------

    def add_event(self, event: RunEvent) -> RunEvent:
        self.session.add(event)
        self.session.flush()
        return event

    def list_events(self, run_id: str, *, after_id: int = 0, limit: int = 200,
                    stage: StageKey | None = None) -> list[RunEvent]:
        """Events with id > after_id, oldest first (supports incremental polling), optionally of one stage."""
        query = select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.id > after_id)
        if stage is not None:
            query = query.where(RunEvent.stage == stage)
        query = query.order_by(RunEvent.id).limit(limit)
        return list(self.session.scalars(query))
