"""Generic, single-turn execution of an agent definition.

question -> retrieve with the agent's own retrieval config -> number the
passages [1..k] -> the agent's system prompt + passages + question -> answer.

It works for any valid ``AgentDefinition``; nothing is specific to a demo
agent. Stage 06 uses it to answer evaluation cases, and the runtime and
playground (Milestone 10) build on it, adding chat history and tool calls.

Citation markers [n] refer to the passage numbering here, so evaluation can
map every citation back to a concrete chunk deterministically.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.agent_definition import AgentDefinition
from app.schemas.retrieval import RetrievedChunk
from app.services.llm.prompts import render_prompt
from app.services.llm.structured import StructuredGenerator
from app.services.retrieval.embeddings import Embedder
from app.services.retrieval.knowledge_base import KnowledgeBase
from app.services.retrieval.retriever import Retriever

RUNTIME_PROMPT = "agent_runtime_prompt"
NO_PASSAGES = "(No passage in the documents was relevant enough to this question.)"


@dataclass(frozen=True)
class AgentAnswer:
    question: str
    response: str
    passages: list[RetrievedChunk]  # exactly what the model saw, in [n] order
    model: str
    prompt_version: str
    duration_ms: int
    completion_tokens: int


def format_passages(chunks: list[RetrievedChunk]) -> str:
    if not chunks:
        return NO_PASSAGES
    return "\n\n".join(f"[{i}] {c.filename} · {c.location}\n{c.text}" for i, c in enumerate(chunks, start=1))


class AgentExecutor:
    def __init__(self, definition: AgentDefinition, knowledge_base: KnowledgeBase, embedder: Embedder,
                 generator: StructuredGenerator, *, max_answer_tokens: int) -> None:
        if knowledge_base.kb_id != definition.knowledge_base.knowledge_base_id:
            raise ValueError(
                f"Knowledge base {knowledge_base.kb_id} does not match the definition's "
                f"{definition.knowledge_base.knowledge_base_id}."
            )
        self.definition = definition
        self.retriever = Retriever(knowledge_base, embedder, definition.retrieval)
        self.generator = generator
        self.max_answer_tokens = max_answer_tokens

    def answer(self, question: str) -> AgentAnswer:
        passages = self.retriever.retrieve(question)
        prompt = render_prompt(RUNTIME_PROMPT, system_prompt=self.definition.system_prompt,
                               passages=format_passages(passages), question=question.strip())
        response = self.generator.generate_text(prompt, max_tokens=self.max_answer_tokens)
        return AgentAnswer(
            question=question, response=response.content.strip(), passages=passages, model=response.model,
            prompt_version=prompt.version, duration_ms=response.duration_ms,
            completion_tokens=response.completion_tokens,
        )
