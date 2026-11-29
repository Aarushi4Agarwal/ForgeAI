"""Agent Playground API: chat with any generated agent version.

The server is stateless: the client sends the conversation history with each
message (at most 20 messages; the prompt uses the last 6). Every turn is
appended to ``artifacts/runs/{run_id}/runtime/chat_log.jsonl`` with its full
trace and the exact LLM calls, so Playground answers are as auditable as
evaluation answers.
"""

from fastapi import APIRouter

from app.api.dependencies import (
    AgentRepositoryDep,
    ArtifactManagerDep,
    EmbedderDep,
    OllamaClientDep,
    SettingsDep,
    ToolRegistryDep,
)
from app.schemas.runtime import ChatRequest, ChatResponse
from app.services.runtime.agent_loader import parse_definition
from app.services.runtime.chat_service import CHAT_LOG, log_record, run_turn

router = APIRouter(tags=["chat"])


@router.post("/api/agents/{agent_id}/chat", response_model=ChatResponse)
def chat(agent_id: str, request: ChatRequest, agents: AgentRepositoryDep, settings: SettingsDep,
         llm: OllamaClientDep, embedder: EmbedderDep, registry: ToolRegistryDep,
         artifacts: ArtifactManagerDep) -> ChatResponse:
    stored = agents.get_version(agent_id, request.version)
    definition = parse_definition(stored.definition)  # the runtime trusts only a validated definition
    response, recorder = run_turn(definition, request.message, request.history, settings=settings, llm=llm,
                                  embedder=embedder, registry=registry)
    artifacts.append_jsonl(definition.source_run_id, CHAT_LOG,
                           log_record(request.message, request.history, response, recorder))
    return response
