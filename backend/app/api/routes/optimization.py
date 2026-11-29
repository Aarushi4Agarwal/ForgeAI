"""Failure Autopsy and Optimization Timeline API."""

from fastapi import APIRouter

from app.api.dependencies import OptimizationQueriesDep
from app.schemas.optimization import OptimizationOverview

router = APIRouter(prefix="/api/optimization", tags=["optimization"])


@router.get("/{run_id}", response_model=OptimizationOverview)
def get_optimization(run_id: str, queries: OptimizationQueriesDep) -> OptimizationOverview:
    """Diagnoses per evaluation iteration, the iteration records, the change log and the outcome."""
    return queries.overview(run_id)
