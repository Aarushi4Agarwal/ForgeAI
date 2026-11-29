"""One chat turn, end to end: used by the chat API and the command-line runner.

    definition JSON -> AgentLoader -> AgentRuntime.respond -> ChatResponse (+ call log)

Chat turns are not part of a factory run, so they do not use the run's LLM
budget. Each turn instead has its own small cap (``TurnRecorder``): a tool
planner with retries, the answer and one contract repair fit comfortably, but
a misbehaving turn cannot loop.
"""

from __future__ import annotations

from typing import Any

from app.core.config import Settings
from app.core.exceptions import BudgetExceededError
from app.models.base import utcnow
from app.schemas.agent_definition import AgentDefinition
from app.schemas.runtime import ChatResponse, ChatTurn
from app.services.ingestion.document_storage import DocumentStorage
from app.services.llm.readiness import ensure_llm_ready
from app.services.llm.structured import LLMCallRecord, StructuredGenerator
from app.services.llm.types import LLMClient
from app.services.retrieval.embeddings import Embedder
from app.services.runtime.agent_loader import AgentLoader, RuntimeSettings
from app.services.runtime.agent_runtime import AgentRuntime
from app.services.tools.registry import ToolRegistry

CHAT_LOG = "runtime/chat_log.jsonl"


class TurnRecorder:
    """Per-turn LLM budget and an in-memory log of every call (kept with the chat log)."""

    def __init__(self, max_calls: int) -> None:
        self.max_calls = max_calls
        self.records: list[LLMCallRecord] = []

    def before_call(self) -> None:
        if len(self.records) >= self.max_calls:
            raise BudgetExceededError(
                f"This chat turn used its budget of {self.max_calls} LLM calls.",
                details={"action": "Raise FORGE_RUNTIME_MAX_LLM_CALLS_PER_TURN to allow more."},
            )

    def record(self, record: LLMCallRecord) -> None:
        self.records.append(record)


def run_turn(definition: AgentDefinition, message: str, history: list[ChatTurn], *, settings: Settings,
             llm: LLMClient, embedder: Embedder, registry: ToolRegistry) -> tuple[ChatResponse, TurnRecorder]:
    ensure_llm_ready(llm, settings.llm_model)  # fail fast with an actionable 503 before any work
    runtime_settings = RuntimeSettings.from_settings(settings)
    loader = AgentLoader(DocumentStorage(settings.uploads_dir), settings.indexes_dir, embedder, runtime_settings)
    recorder = TurnRecorder(settings.runtime_max_llm_calls_per_turn)
    generator = StructuredGenerator(
        llm, model=settings.llm_model, recorder=recorder, temperature=settings.llm_temperature,
        seed=settings.llm_seed, num_ctx=settings.llm_num_ctx, max_retries=settings.llm_max_retries,
    )
    result = AgentRuntime(loader.load(definition), embedder, generator, registry, runtime_settings).respond(message, history)
    return result.response.model_copy(update={"llm_calls": len(recorder.records)}), recorder


def log_record(message: str, history: list[ChatTurn], response: ChatResponse, recorder: TurnRecorder) -> dict[str, Any]:
    return {
        "ts": utcnow().isoformat(),
        "message": message,
        "history_messages": len(history),
        "response": response.model_dump(mode="json"),
        "llm_calls": [r.model_dump(mode="json") for r in recorder.records],
    }
