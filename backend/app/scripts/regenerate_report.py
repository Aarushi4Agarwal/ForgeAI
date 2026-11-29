"""Re-run stage 09 (Final Certification) for a completed run.

Usage (from backend/):  python -m app.scripts.regenerate_report run_20261129_094641_3aca9b

Stage 09 is deterministic and reads only persisted artifacts, so re-running it
after an upgrade of the report generator refreshes the decision and the report
without touching any evaluation data and without calling a model. The run's
stage-09 summary is updated and a ``report_regenerated`` event is logged, so
the regeneration itself is visible in the run history.
"""

from __future__ import annotations

import sys

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.enums import EventLevel, RunStatus, StageKey, StageStatus
from app.orchestration.context import FactoryDeps, JobContext
from app.orchestration.stages_impl.certification import run_final_certification_stage
from app.orchestration.state_manager import RunStateManager
from app.services.reporting.artifact_manager import ArtifactManager


def regenerate(run_id: str) -> str:
    settings = get_settings()
    session = SessionLocal()
    try:
        artifacts = ArtifactManager(settings.runs_dir)
        state = RunStateManager(session, artifacts)
        run = state.runs.get_or_raise(run_id)
        stage = state.runs.get_stage(run_id, StageKey.FINAL_CERTIFICATION)
        if run.status != RunStatus.COMPLETED or stage.status != StageStatus.COMPLETED:
            raise SystemExit(f"{run_id} has not completed stage 09 (run {run.status.value}, stage {stage.status.value}).")
        # Stage 09 needs neither the LLM nor the embedder.
        deps = FactoryDeps(settings=settings, session_factory=SessionLocal, llm=None, embedder=None)  # type: ignore[arg-type]
        ctx = JobContext(deps, session, run_id, artifacts, state)
        ctx.stage = StageKey.FINAL_CERTIFICATION
        previous = stage.summary
        result = run_final_certification_stage(ctx)
        stage.summary = result.summary
        session.commit()
        state.events.log(run_id, "report_regenerated", f"Final report regenerated: {result.summary} (was: {previous})",
                         stage=StageKey.FINAL_CERTIFICATION, level=EventLevel.INFO)
        return result.summary
    finally:
        session.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(regenerate(sys.argv[1]))
