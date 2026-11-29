"""API response contracts for factory runs, stages and events."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models.enums import EventLevel, RunStatus, StageKey, StageStatus
from app.models.factory_run import FactoryRun, RunEvent, RunStage
from app.orchestration.stages import STAGE_BY_KEY


class StageRead(BaseModel):
    key: StageKey
    number: int
    title: str
    description: str
    status: StageStatus
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    output_artifact: str | None
    summary: str | None
    error_message: str | None

    @classmethod
    def from_model(cls, stage: RunStage) -> StageRead:
        definition = STAGE_BY_KEY[stage.key]
        return cls(
            key=stage.key,
            number=definition.number,
            title=definition.title,
            description=definition.description,
            status=stage.status,
            started_at=stage.started_at,
            completed_at=stage.completed_at,
            duration_ms=stage.duration_ms,
            output_artifact=stage.output_artifact,
            summary=stage.summary,
            error_message=stage.error_message,
        )


class UsageRead(BaseModel):
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int


class RunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    status: RunStatus
    current_stage: StageKey | None
    active_job: str | None
    knowledge_base_id: str | None
    initial_score: float | None
    final_score: float | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class RunStatusResponse(RunSummary):
    brief: str
    stages: list[StageRead]
    usage: UsageRead
    document_count: int
    agent_id: str | None

    @classmethod
    def from_model(cls, run: FactoryRun) -> RunStatusResponse:
        summary = RunSummary.model_validate(run)
        return cls(
            **summary.model_dump(),
            brief=run.brief,
            stages=[StageRead.from_model(s) for s in run.stages],
            usage=UsageRead(
                llm_calls=run.llm_calls,
                prompt_tokens=run.prompt_tokens,
                completion_tokens=run.completion_tokens,
            ),
            document_count=len(run.documents),
            agent_id=run.agent.id if run.agent else None,
        )


class RunListResponse(BaseModel):
    items: list[RunSummary]
    total: int
    limit: int
    offset: int


class RunEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: str
    stage: StageKey | None
    level: EventLevel
    event_type: str
    message: str
    payload: dict[str, Any]
    created_at: datetime


class RunEventList(BaseModel):
    items: list[RunEventRead]
    # Pass back as ?after_id= to fetch only newer events on the next poll.
    next_after_id: int

    @classmethod
    def from_models(cls, events: list[RunEvent], after_id: int) -> RunEventList:
        return cls(
            items=[RunEventRead.model_validate(e) for e in events],
            next_after_id=events[-1].id if events else after_id,
        )
