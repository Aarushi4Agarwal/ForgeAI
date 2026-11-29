"""Read side of the Evaluation Laboratory: overview and filterable case list."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.enums import EvalCategory, StageKey, StageStatus
from app.models.evaluation import EvaluationCase, EvaluationResult
from app.orchestration.context import EVAL_PROGRESS, EVAL_RESULTS, EVAL_SET
from app.repositories.evaluation_repository import EvaluationRepository
from app.repositories.run_repository import RunRepository
from app.schemas.evaluation import (
    CaseGeneration,
    EvaluationCaseList,
    EvaluationCaseRead,
    EvaluationOverview,
    EvaluationProgress,
    EvaluationResultRead,
    EvaluationState,
    EvaluationSummary,
)
from app.services.reporting.artifact_manager import ArtifactManager


def _result_read(result: EvaluationResult) -> EvaluationResultRead:
    return EvaluationResultRead(
        iteration=result.iteration, agent_version=result.agent_version, actual_response=result.actual_response,
        retrieved_evidence=result.retrieved_evidence, groundedness=result.groundedness,
        correctness=result.correctness, citation_score=result.citation_score, completeness=result.completeness,
        refusal_correct=result.refusal_correct, final_score=result.final_score, passed=result.passed,
        failure_category=result.failure_category.value if result.failure_category else None,
        judge_rationale=result.judge_rationale, deterministic_checks=result.deterministic_checks,
        created_at=result.created_at,
    )


def _case_read(case: EvaluationCase, iteration: int | None, generation: dict | None = None) -> EvaluationCaseRead:
    result = next((r for r in case.results if r.iteration == iteration), None) if iteration is not None else None
    return EvaluationCaseRead(
        case_key=case.case_key, category=case.category, question=case.question,
        expected_behavior=case.expected_behavior, expected_answer=case.expected_answer,
        expected_facts=case.expected_facts, expected_sources=case.expected_sources,
        should_refuse=case.should_refuse, generation=CaseGeneration.model_validate(generation) if generation else None,
        result=_result_read(result) if result else None,
    )


class EvaluationQueries:
    def __init__(self, session: Session, artifacts: ArtifactManager) -> None:
        self.session = session
        self.runs = RunRepository(session)
        self.evaluations = EvaluationRepository(session)
        self.artifacts = artifacts

    def _state(self, run_id: str) -> EvaluationState:
        generation = self.runs.get_stage(run_id, StageKey.EVALUATION_GENERATION).status
        evaluation = self.runs.get_stage(run_id, StageKey.AUTOMATED_EVALUATION).status
        if StageStatus.FAILED in (generation, evaluation):
            return "failed"
        if generation == StageStatus.RUNNING:
            return "generating"
        if generation != StageStatus.COMPLETED:
            return "not_started"
        if evaluation == StageStatus.RUNNING:
            return "evaluating"
        return "evaluated" if evaluation == StageStatus.COMPLETED else "generated"

    def overview(self, run_id: str) -> EvaluationOverview:
        self.runs.get_or_raise(run_id)
        cases = self.evaluations.list_cases(run_id)
        dataset = self.artifacts.read_json(run_id, EVAL_SET) if self.artifacts.exists(run_id, EVAL_SET) else {}
        history = (self.artifacts.read_json(run_id, EVAL_RESULTS)["iterations"]
                   if self.artifacts.exists(run_id, EVAL_RESULTS) else [])
        iterations = [EvaluationSummary.model_validate(h) for h in history]
        state = self._state(run_id)
        progress = (EvaluationProgress.model_validate(self.artifacts.read_json(run_id, EVAL_PROGRESS))
                    if state in ("evaluating", "failed") and self.artifacts.exists(run_id, EVAL_PROGRESS) else None)
        return EvaluationOverview(
            run_id=run_id,
            status=state,
            case_count=len(cases),
            cases_by_category={c.value: sum(case.category == c for case in cases) for c in EvalCategory
                               if any(case.category == c for case in cases)},
            rejected_count=len(dataset.get("rejected", [])),
            dataset_notes=dataset.get("notes", []),
            progress=progress,
            latest=iterations[-1] if iterations else None,
            iterations=iterations,
        )

    def cases(self, run_id: str, *, iteration: int | None, category: EvalCategory | None,
              passed: bool | None) -> EvaluationCaseList:
        self.runs.get_or_raise(run_id)
        if iteration is None:
            done = self.evaluations.iterations(run_id)
            iteration = done[-1] if done else None
        dataset = self.artifacts.read_json(run_id, EVAL_SET) if self.artifacts.exists(run_id, EVAL_SET) else {}
        generation = {c["case_key"]: c.get("generation") for c in dataset.get("cases", [])}
        items = [_case_read(c, iteration, generation.get(c.case_key))
                 for c in self.evaluations.list_cases(run_id, category=category)]
        if passed is not None:
            items = [i for i in items if i.result is not None and i.result.passed == passed]
        return EvaluationCaseList(run_id=run_id, iteration=iteration, total=len(items), items=items)
