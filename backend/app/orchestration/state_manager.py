"""Run and stage state machine.

This is the single authority over run/stage status. It guarantees the UI's
Execution Room shows *real* progress:

* Stages run strictly in order: a stage can only start once every earlier
  stage is completed or skipped.
* Stage status follows PENDING -> RUNNING -> COMPLETED | FAILED, or
  PENDING -> SKIPPED. Nothing can be marked complete without having started.
* A failed stage fails the whole run (no silently skipped failures).
* Terminal runs (completed/failed/cancelled) cannot be modified.

Every transition is recorded through the EventLogger.
"""

from sqlalchemy.orm import Session

from app.core.exceptions import InvalidStateTransitionError, ValidationFailedError
from app.core.ids import new_run_id
from app.models.base import utcnow
from app.models.enums import EventLevel, RunStatus, StageKey, StageStatus
from app.models.factory_run import FactoryRun, RunStage
from app.orchestration.event_logger import EventLogger
from app.orchestration.stages import STAGE_BY_KEY, STAGES
from app.repositories.run_repository import RunRepository
from app.services.reporting.artifact_manager import ArtifactManager

ALLOWED_RUN_TRANSITIONS: dict[RunStatus, set[RunStatus]] = {
    RunStatus.CREATED: {RunStatus.INTERVIEWING, RunStatus.FAILED, RunStatus.CANCELLED},
    RunStatus.INTERVIEWING: {RunStatus.AWAITING_APPROVAL, RunStatus.FAILED, RunStatus.CANCELLED},
    # A reviewer may send requirements back to the interview before approving.
    RunStatus.AWAITING_APPROVAL: {RunStatus.RUNNING, RunStatus.INTERVIEWING, RunStatus.FAILED, RunStatus.CANCELLED},
    RunStatus.RUNNING: {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED},
    RunStatus.COMPLETED: set(),
    RunStatus.FAILED: set(),
    RunStatus.CANCELLED: set(),
}

_DONE_STATES = {StageStatus.COMPLETED, StageStatus.SKIPPED}
TITLE_MAX_LENGTH = 80


def derive_title(brief: str) -> str:
    first_line = brief.strip().splitlines()[0].strip()
    if len(first_line) <= TITLE_MAX_LENGTH:
        return first_line
    return first_line[: TITLE_MAX_LENGTH - 1].rsplit(" ", 1)[0] + "…"


class RunStateManager:
    def __init__(self, session: Session, artifacts: ArtifactManager) -> None:
        self.session = session
        self.runs = RunRepository(session)
        self.artifacts = artifacts
        self.events = EventLogger(session, artifacts)

    # --- runs -------------------------------------------------------------

    def create_run(self, brief: str, title: str | None = None) -> FactoryRun:
        brief = brief.strip()
        if not brief:
            raise ValidationFailedError("The agent brief must not be empty.")

        run = FactoryRun(id=new_run_id(), title=(title or derive_title(brief)).strip(), brief=brief)
        run.stages = [RunStage(key=s.key, position=s.number) for s in STAGES]
        self.runs.add(run)
        self.session.commit()

        self.artifacts.initialize_run(run.id)
        self.artifacts.write_text(run.id, "input/brief.txt", brief + "\n")
        self.events.log(run.id, "run_created", f"Factory run created: {run.title}")
        return run

    def transition_run(self, run_id: str, new_status: RunStatus, *, error: str | None = None) -> FactoryRun:
        run = self.runs.get_or_raise(run_id)
        if new_status not in ALLOWED_RUN_TRANSITIONS[run.status]:
            raise InvalidStateTransitionError(
                f"Run cannot move from '{run.status.value}' to '{new_status.value}'.",
                details={"run_id": run_id, "from": run.status.value, "to": new_status.value},
            )
        previous = run.status
        run.status = new_status
        if new_status.is_terminal:
            run.completed_at = utcnow()
            run.current_stage = None
        if error:
            run.error_message = error
        self.session.commit()

        level = EventLevel.ERROR if new_status == RunStatus.FAILED else EventLevel.INFO
        self.events.log(
            run_id,
            "run_status_changed",
            f"Run status: {previous.value} → {new_status.value}",
            level=level,
            payload={"from": previous.value, "to": new_status.value, "error": error},
        )
        return run

    def record_llm_usage(self, run_id: str, *, calls: int = 1, prompt_tokens: int = 0, completion_tokens: int = 0) -> None:
        run = self.runs.get_or_raise(run_id)
        run.llm_calls += calls
        run.prompt_tokens += prompt_tokens
        run.completion_tokens += completion_tokens
        self.session.commit()

    # --- stages -----------------------------------------------------------

    def _active_run(self, run_id: str) -> FactoryRun:
        run = self.runs.get_or_raise(run_id)
        if run.status.is_terminal:
            raise InvalidStateTransitionError(
                f"Run '{run_id}' is {run.status.value}; its stages can no longer change."
            )
        return run

    def _require_stage_status(self, stage: RunStage, expected: StageStatus, action: str) -> None:
        if stage.status != expected:
            raise InvalidStateTransitionError(
                f"Cannot {action} stage '{stage.key.value}' while it is '{stage.status.value}'.",
                details={"stage": stage.key.value, "status": stage.status.value},
            )

    def start_stage(self, run_id: str, key: StageKey) -> RunStage:
        run = self._active_run(run_id)
        stage = self.runs.get_stage(run_id, key)
        self._require_stage_status(stage, StageStatus.PENDING, "start")

        unfinished = [s.key.value for s in run.stages if s.position < stage.position and s.status not in _DONE_STATES]
        if unfinished:
            raise InvalidStateTransitionError(
                f"Cannot start '{key.value}' before earlier stages finish.",
                details={"unfinished_stages": unfinished},
            )

        stage.status = StageStatus.RUNNING
        stage.started_at = utcnow()
        run.current_stage = key
        self.session.commit()
        self.events.log(run_id, "stage_started", f"{_label(key)} started", stage=key)
        return stage

    def complete_stage(
        self, run_id: str, key: StageKey, *, output_artifact: str | None = None, summary: str | None = None
    ) -> RunStage:
        self._active_run(run_id)
        stage = self.runs.get_stage(run_id, key)
        self._require_stage_status(stage, StageStatus.RUNNING, "complete")

        stage.status = StageStatus.COMPLETED
        stage.completed_at = utcnow()
        stage.output_artifact = output_artifact
        stage.summary = summary
        self.session.commit()
        self.events.log(
            run_id,
            "stage_completed",
            f"{_label(key)} completed" + (f": {summary}" if summary else ""),
            stage=key,
            payload={"duration_ms": stage.duration_ms, "output_artifact": output_artifact},
        )
        return stage

    def fail_stage(self, run_id: str, key: StageKey, error: str) -> RunStage:
        """Mark the stage failed and fail the run with the same error."""
        self._active_run(run_id)
        stage = self.runs.get_stage(run_id, key)
        self._require_stage_status(stage, StageStatus.RUNNING, "fail")

        stage.status = StageStatus.FAILED
        stage.completed_at = utcnow()
        stage.error_message = error
        self.session.commit()
        self.events.log(run_id, "stage_failed", f"{_label(key)} failed: {error}", stage=key, level=EventLevel.ERROR)
        self.transition_run(run_id, RunStatus.FAILED, error=f"{_label(key)} failed: {error}")
        return stage

    def skip_stage(self, run_id: str, key: StageKey, reason: str) -> RunStage:
        """Skip a stage with an explicit, logged reason (e.g. no failures to optimize)."""
        self._active_run(run_id)
        stage = self.runs.get_stage(run_id, key)
        self._require_stage_status(stage, StageStatus.PENDING, "skip")

        stage.status = StageStatus.SKIPPED
        stage.summary = reason
        self.session.commit()
        self.events.log(run_id, "stage_skipped", f"{_label(key)} skipped: {reason}", stage=key, level=EventLevel.WARNING)
        return stage


def _label(key: StageKey) -> str:
    definition = STAGE_BY_KEY[key]
    return f"{definition.number:02d} {definition.title}"
