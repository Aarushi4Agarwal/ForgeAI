"""Read side of the Failure Autopsy and Optimization Timeline."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.enums import StageKey, StageStatus
from app.orchestration.context import EVAL_RESULTS
from app.orchestration.stages_impl.optimization import DIAGNOSIS_TEMPLATE, ITERATION_TEMPLATE, OUTCOME
from app.repositories.run_repository import RunRepository
from app.schemas.evaluation import EvaluationSummary
from app.schemas.optimization import Diagnosis, IterationRecord, OptimizationOutcome, OptimizationOverview
from app.services.optimization.iteration_manager import MAX_ITERATIONS
from app.services.reporting.artifact_manager import ArtifactManager


class OptimizationQueries:
    def __init__(self, session: Session, artifacts: ArtifactManager) -> None:
        self.runs = RunRepository(session)
        self.artifacts = artifacts

    def _status(self, run_id: str) -> str:
        diagnosis = self.runs.get_stage(run_id, StageKey.FAILURE_DIAGNOSIS).status
        optimization = self.runs.get_stage(run_id, StageKey.TARGETED_OPTIMIZATION).status
        if StageStatus.FAILED in (diagnosis, optimization):
            return "failed"
        if diagnosis == StageStatus.RUNNING:
            return "diagnosing"
        if diagnosis != StageStatus.COMPLETED:
            return "not_started"
        if optimization == StageStatus.RUNNING:
            return "optimizing"
        return "completed" if optimization == StageStatus.COMPLETED else "diagnosed"

    def overview(self, run_id: str) -> OptimizationOverview:
        self.runs.get_or_raise(run_id)
        read = lambda rel: self.artifacts.read_json(run_id, rel) if self.artifacts.exists(run_id, rel) else None  # noqa: E731
        diagnoses: dict[int, list[Diagnosis]] = {}
        iterations: list[IterationRecord] = []
        for number in range(0, MAX_ITERATIONS + 1):
            data = read(DIAGNOSIS_TEMPLATE.format(iteration=number))
            if data is not None:
                diagnoses[number] = [Diagnosis.model_validate(d) for d in data["diagnoses"]]
            record = read(ITERATION_TEMPLATE.format(iteration=number)) if number else None
            if record is not None:
                iterations.append(IterationRecord.model_validate(record))
        outcome = read(OUTCOME)
        history = read(EVAL_RESULTS)
        return OptimizationOverview(
            run_id=run_id,
            status=self._status(run_id),  # type: ignore[arg-type]
            diagnoses=diagnoses,
            iterations=iterations,
            outcome=OptimizationOutcome.model_validate(outcome) if outcome else None,
            summaries=[EvaluationSummary.model_validate(h) for h in (history or {}).get("iterations", [])],
        )
