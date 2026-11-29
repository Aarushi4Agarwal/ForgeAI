"""Evaluation Laboratory API: dataset, per-iteration summaries and judged cases."""

from fastapi import APIRouter, Query

from app.api.dependencies import EvaluationQueriesDep
from app.models.enums import EvalCategory
from app.schemas.evaluation import EvaluationCaseList, EvaluationOverview

router = APIRouter(prefix="/api/evaluations", tags=["evaluations"])


@router.get("/{run_id}", response_model=EvaluationOverview)
def get_evaluation(run_id: str, queries: EvaluationQueriesDep) -> EvaluationOverview:
    return queries.overview(run_id)


@router.get("/{run_id}/cases", response_model=EvaluationCaseList)
def list_evaluation_cases(
    run_id: str,
    queries: EvaluationQueriesDep,
    iteration: int | None = Query(None, ge=0, le=3, description="Defaults to the latest evaluated iteration."),
    category: EvalCategory | None = Query(None),
    passed: bool | None = Query(None, description="Filter by pass/fail of the selected iteration."),
) -> EvaluationCaseList:
    return queries.cases(run_id, iteration=iteration, category=category, passed=passed)
