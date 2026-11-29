"""API views of generated agents (the full definition is schemas/agent_definition.py)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.models.agent import Agent
from app.models.enums import AgentStatus


class AgentVersionInfo(BaseModel):
    version: int
    created_at: datetime
    change_summary: str | None


class AgentSummary(BaseModel):
    agent_id: str
    name: str
    run_id: str
    status: AgentStatus
    current_version: int
    final_score: float | None
    tools: list[str]
    answerable_topics: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, agent: Agent) -> AgentSummary:
        current = next(v for v in agent.versions if v.version == agent.current_version)
        definition: dict[str, Any] = current.definition
        return cls(
            agent_id=agent.id,
            name=agent.name,
            run_id=agent.run_id,
            status=agent.status,
            current_version=agent.current_version,
            final_score=agent.final_score,
            tools=[t["tool_id"] for t in definition.get("tools", [])],
            answerable_topics=len(definition.get("answerable_topics", [])) + len(definition.get("partially_answerable", [])),
            created_at=agent.created_at,
            updated_at=agent.updated_at,
        )


class AgentDetail(AgentSummary):
    versions: list[AgentVersionInfo]

    @classmethod
    def from_model(cls, agent: Agent) -> AgentDetail:
        return cls(
            **AgentSummary.from_model(agent).model_dump(),
            versions=[AgentVersionInfo(version=v.version, created_at=v.created_at, change_summary=v.change_summary) for v in agent.versions],
        )


class AgentList(BaseModel):
    items: list[AgentSummary]
