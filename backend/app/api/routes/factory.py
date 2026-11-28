"""Factory run endpoints.

Milestone 02 exposes read endpoints. Run creation (POST /start), interview
answers and approval arrive with the intake interviewer in Milestone 05.
"""

from fastapi import APIRouter, Query

from app.api.dependencies import RunRepositoryDep
from app.models.enums import RunStatus
from app.schemas.factory import RunEventList, RunListResponse, RunStatusResponse, RunSummary

router = APIRouter(prefix="/api/factory", tags=["factory"])


@router.get("/runs", response_model=RunListResponse)
def list_runs(
    runs: RunRepositoryDep,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    status: RunStatus | None = None,
) -> RunListResponse:
    return RunListResponse(
        items=[RunSummary.model_validate(r) for r in runs.list_runs(limit=limit, offset=offset, status=status)],
        total=runs.count(status=status),
        limit=limit,
        offset=offset,
    )


@router.get("/{run_id}/status", response_model=RunStatusResponse)
def get_run_status(run_id: str, runs: RunRepositoryDep) -> RunStatusResponse:
    return RunStatusResponse.from_model(runs.get_or_raise(run_id))


@router.get("/{run_id}/events", response_model=RunEventList)
def get_run_events(
    run_id: str,
    runs: RunRepositoryDep,
    after_id: int = Query(0, ge=0, description="Return only events newer than this id."),
    limit: int = Query(200, ge=1, le=1000),
) -> RunEventList:
    runs.get_or_raise(run_id)  # 404 for unknown runs rather than an empty list
    return RunEventList.from_models(runs.list_events(run_id, after_id=after_id, limit=limit), after_id)
