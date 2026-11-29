"""Factory run endpoints.

Long-running work (document inspection, LLM calls) happens in background
jobs; mutating endpoints return 202 with the run's current status and the
client polls ``/status`` and ``/events``.
"""

from fastapi import APIRouter, Query, status
from fastapi.responses import FileResponse

from app.api.dependencies import ArtifactManagerDep, DbSession, FactoryServiceDep, RunRepositoryDep
from app.core.exceptions import NotFoundError, PayloadTooLargeError, ValidationFailedError
from app.models.enums import RunStatus, StageKey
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
    stage: StageKey | None = Query(None, description="Only events of this stage (the execution room's stage logs)."),
) -> RunEventList:
    runs.get_or_raise(run_id)  # 404 for unknown runs rather than an empty list
    return RunEventList.from_models(runs.list_events(run_id, after_id=after_id, limit=limit, stage=stage), after_id)


ARTIFACT_TYPES = {".json": "application/json", ".jsonl": "application/x-ndjson", ".txt": "text/plain",
                  ".md": "text/markdown"}
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024


@router.get("/{run_id}/artifact")
def get_artifact(run_id: str, runs: RunRepositoryDep, artifacts: ArtifactManagerDep,
                 path: str = Query(..., min_length=1, max_length=255, description="Path inside the run directory.")
                 ) -> FileResponse:
    """Read-only view of one run artifact (a stage's output file), for the execution room."""
    runs.get_or_raise(run_id)
    target = artifacts.path(run_id, path)  # rejects paths escaping the run directory
    media = ARTIFACT_TYPES.get(target.suffix.lower())
    if media is None:
        raise ValidationFailedError(f"Only {', '.join(ARTIFACT_TYPES)} artifacts can be viewed here.")
    if not target.is_file():
        raise NotFoundError(f"Artifact '{path}' does not exist for run {run_id}.")
    if target.stat().st_size > MAX_ARTIFACT_BYTES:
        raise PayloadTooLargeError(f"Artifact '{path}' is larger than {MAX_ARTIFACT_BYTES // 1024 // 1024} MB.")
    return FileResponse(target, media_type=f"{media}; charset=utf-8")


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
