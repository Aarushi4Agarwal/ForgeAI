"""Factory run endpoints.

Long-running work (document inspection, LLM calls) happens in background
jobs; mutating endpoints return 202 with the run's current status and the
client polls ``/status`` and ``/events``.
"""

from fastapi import APIRouter, Query, status

from app.api.dependencies import DbSession, FactoryServiceDep, RunRepositoryDep
from app.models.enums import RunStatus
from app.schemas.factory import RunEventList, RunListResponse, RunStatusResponse, RunSummary
from app.schemas.groundability import GroundabilityState
from app.schemas.requirements import (
    AnswerSubmission,
    ApprovalRequest,
    InterviewState,
    RequirementsState,
    StartFactoryRequest,
)

router = APIRouter(prefix="/api/factory", tags=["factory"])


def _fresh_status(session: DbSession, runs: RunRepositoryDep, run_id: str) -> RunStatusResponse:
    # Jobs commit through their own sessions; drop this request's cached state.
    session.expire_all()
    return RunStatusResponse.from_model(runs.get_or_raise(run_id))


@router.post("/start", response_model=RunStatusResponse, status_code=status.HTTP_202_ACCEPTED)
def start_factory(
    request: StartFactoryRequest, factory: FactoryServiceDep, session: DbSession, runs: RunRepositoryDep
) -> RunStatusResponse:
    run = factory.start(request)
    return _fresh_status(session, runs, run.id)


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


@router.get("/{run_id}/interview", response_model=InterviewState)
def get_interview(run_id: str, factory: FactoryServiceDep) -> InterviewState:
    return factory.interview_state(run_id)


@router.post("/{run_id}/answer", response_model=RunStatusResponse, status_code=status.HTTP_202_ACCEPTED)
def answer_interview(
    run_id: str, submission: AnswerSubmission, factory: FactoryServiceDep, session: DbSession, runs: RunRepositoryDep
) -> RunStatusResponse:
    factory.submit_answers(run_id, submission)
    return _fresh_status(session, runs, run_id)


@router.get("/{run_id}/requirements", response_model=RequirementsState)
def get_requirements(run_id: str, factory: FactoryServiceDep) -> RequirementsState:
    return factory.requirements_state(run_id)


@router.post("/{run_id}/approve", response_model=RunStatusResponse)
def approve_requirements(
    run_id: str, request: ApprovalRequest, factory: FactoryServiceDep, session: DbSession, runs: RunRepositoryDep
) -> RunStatusResponse:
    factory.approve(run_id, request)
    return _fresh_status(session, runs, run_id)


@router.get("/{run_id}/groundability", response_model=GroundabilityState)
def get_groundability(run_id: str, factory: FactoryServiceDep) -> GroundabilityState:
    return factory.groundability_state(run_id)


@router.post("/{run_id}/resume", response_model=RunStatusResponse, status_code=status.HTTP_202_ACCEPTED)
def resume_pipeline(run_id: str, factory: FactoryServiceDep, session: DbSession, runs: RunRepositoryDep) -> RunStatusResponse:
    factory.resume(run_id)
    return _fresh_status(session, runs, run_id)
