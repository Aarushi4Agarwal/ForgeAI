"""Startup recovery for runs whose background job died with the server.

Background jobs live in this process's thread pool. If the server stops
mid-job, ``run.active_job`` would stay set forever and the UI would show
"working" indefinitely. On startup we mark such runs as failed with an
explicit reason, which is honest and lets the user start again (documents
are never locked by failed runs).
"""

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.enums import RunStatus, StageStatus
from app.models.factory_run import FactoryRun
from app.orchestration.state_manager import RunStateManager
from app.services.reporting.artifact_manager import ArtifactManager

logger = get_logger(__name__)
INTERRUPTED = "Interrupted: the server stopped while this job was running."


def recover_interrupted_runs(session_factory: Callable[[], Session], artifacts: ArtifactManager) -> list[str]:
    session = session_factory()
    try:
        state = RunStateManager(session, artifacts)
        stale = list(session.scalars(select(FactoryRun).where(FactoryRun.active_job.is_not(None))))
        recovered = []
        for run in stale:
            job = run.active_job
            run.active_job = None
            session.commit()
            if run.status.is_terminal:
                continue
            running = next((s for s in run.stages if s.status == StageStatus.RUNNING), None)
            reason = f"{INTERRUPTED} (job '{job}')"
            if running is not None:
                state.fail_stage(run.id, running.key, reason)
            else:
                state.transition_run(run.id, RunStatus.FAILED, error=reason)
            recovered.append(run.id)
        if recovered:
            logger.warning("Recovered interrupted runs", extra={"context": {"runs": recovered}})
        return recovered
    finally:
        session.close()
