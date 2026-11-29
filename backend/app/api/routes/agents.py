"""Generated agents and the tool registry catalogue."""

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.api.dependencies import AgentRepositoryDep, ToolRegistryDep
from app.schemas.agent import AgentDetail, AgentList, AgentSummary
from app.schemas.agent_definition import AgentDefinition

router = APIRouter(tags=["agents"])


@router.get("/api/agents", response_model=AgentList)
def list_agents(agents: AgentRepositoryDep) -> AgentList:
    return AgentList(items=[AgentSummary.from_model(a) for a in agents.list_agents()])


@router.get("/api/agents/{agent_id}", response_model=AgentDetail)
def get_agent(agent_id: str, agents: AgentRepositoryDep) -> AgentDetail:
    return AgentDetail.from_model(agents.get_or_raise(agent_id))


@router.get("/api/agents/{agent_id}/definition", response_model=AgentDefinition)
def get_agent_definition(
    agent_id: str,
    agents: AgentRepositoryDep,
    version: int | None = Query(None, ge=1, description="Defaults to the current version."),
    download: bool = Query(False, description="Serve as a file attachment."),
) -> Any:
    stored = agents.get_version(agent_id, version)
    definition = AgentDefinition.model_validate(stored.definition)  # re-validate on the way out
    if not download:
        return definition
    return JSONResponse(
        content=definition.model_dump(mode="json"),
        headers={"Content-Disposition": f'attachment; filename="{agent_id}_v{stored.version}.json"'},
    )


@router.get("/api/tools")
def list_tools(registry: ToolRegistryDep) -> dict[str, list[dict[str, Any]]]:
    """The full registry: what any agent *could* be given, with input/output schemas."""
    return {"items": registry.specs()}
