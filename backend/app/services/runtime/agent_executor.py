"""Single-turn execution of an agent for evaluation (stages 06 and 08).

Since Milestone 10 this is a thin adapter over ``AgentRuntime``: every
evaluation case goes through the same guard, retrieval, tools, generation and
output contract as a Playground message. What is evaluated is exactly what
ships.

``passages`` are the sources in [n] order: retrieved document passages first,
then tool results (as pseudo-passages named ``tool:<tool_id>``), so
evaluation can map every citation marker back to a concrete source.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.retrieval import RetrievedChunk
from app.schemas.runtime import ChatResponse
from app.services.llm.structured import StructuredGenerator
from app.services.retrieval.embeddings import Embedder
from app.services.runtime.agent_loader import LoadedAgent, RuntimeSettings
from app.services.runtime.agent_runtime import AgentRuntime
from app.services.tools.registry import ToolRegistry


@dataclass(frozen=True)
class AgentAnswer:
    question: str
    response: str
    passages: list[RetrievedChunk]  # exactly what the model saw, in [n] order
    model: str
    prompt_version: str
    duration_ms: int
    completion_tokens: int
    trace: ChatResponse  # guard decision, tool calls, contract checks


class AgentExecutor:
    def __init__(self, agent: LoadedAgent, embedder: Embedder, generator: StructuredGenerator,
                 registry: ToolRegistry, settings: RuntimeSettings) -> None:
        self.definition = agent.definition
        self.runtime = AgentRuntime(agent, embedder, generator, registry, settings)

    def answer(self, question: str) -> AgentAnswer:
        result = self.runtime.respond(question)
        r = result.response
        return AgentAnswer(
            question=question, response=r.answer, passages=result.passages,
            model=r.model or f"(not called: {r.guard.rule})", prompt_version=r.prompt_version or "-",
            duration_ms=r.duration_ms, completion_tokens=result.completion_tokens, trace=r,
        )
