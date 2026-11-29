"""The generic agent runtime: one chat turn of any valid agent definition.

    message (+ history)
      1. topic guard ......... must-refuse / not-covered topic?  -> fixed message, no model call
      2. retrieval ........... the agent's own RetrievalConfig on its own index
      3. tools ............... plan (1 structured call, allowed tools only) -> execute via the registry
      4. no-evidence rule .... no passage and no tool result      -> not-covered message, no model call
      5. answer .............. system prompt + history + numbered sources -> free text
      6. output contract ..... citations generated, contract checked, at most one regeneration

Nothing here is specific to an agent: the behaviour comes entirely from the
definition (system prompt, refusal policy, retrieval config, tools, output
contract, citation policy). The evaluation stage runs every case through this
same class, so the evaluated behaviour is the behaviour that ships.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from app.schemas.retrieval import RetrievedChunk
from app.schemas.runtime import (
    ChatResponse, ChatTurn, ContractCheck, GuardDecision, SourceRef, ToolCallTrace, ToolPlanTrace,
)
from app.services.llm.prompts import RenderedPrompt, render_prompt
from app.services.llm.structured import StructuredGenerator
from app.services.retrieval.embeddings import Embedder
from app.services.retrieval.retriever import Retriever
from app.services.runtime.agent_loader import LoadedAgent, RuntimeSettings
from app.services.runtime.output_contract import Finalised, finalise
from app.services.runtime.refusal_guard import NO_ACTION, RefusalGuard
from app.services.runtime.tool_executor import ToolExecutor, format_history, result_text
from app.services.tools.registry import ToolRegistry

RUNTIME_PROMPT = "agent_runtime_prompt"
NO_PASSAGES = "(No passage in the documents was relevant enough to this question.)"
_FOLLOW_UP = re.compile(r"^\s*(and|also|what about|how about|what if|same for|is that|does that|does it|is it|"
                        r"are they|do they|why|how so|which one)\b", re.IGNORECASE)
FOLLOW_UP_MAX_WORDS = 4


def retrieval_query(message: str, history: list[ChatTurn]) -> str:
    """Follow-ups ("And for part-time staff?") are retrieved together with the previous question.

    A follow-up is a message that starts with a follow-up cue or has at most
    four words. Any other message is retrieved on its own, so an unrelated new
    question is not polluted by the previous topic.
    """
    previous = next((t.content for t in reversed(history) if t.role == "user"), None)
    if previous and (_FOLLOW_UP.match(message) or len(message.split()) <= FOLLOW_UP_MAX_WORDS):
        return f"{previous} {message}"
    return message


def format_sources(sources: list[SourceRef]) -> str:
    if not sources:
        return NO_PASSAGES
    return "\n\n".join(f"[{s.n}] {s.label}\n{s.text}" for s in sources)


def passage_source(n: int, chunk: RetrievedChunk) -> SourceRef:
    return SourceRef(n=n, kind="passage", label=f"{chunk.filename} · {chunk.location}", text=chunk.text,
                     chunk_id=chunk.chunk_id, document_id=chunk.document_id, filename=chunk.filename,
                     location=chunk.location, score=round(chunk.score, 4))


def tool_source(n: int, call_index: int, trace: ToolCallTrace) -> SourceRef:
    return SourceRef(n=n, kind="tool", label=f"tool · {trace.tool_id} call {call_index}",
                     text=result_text(trace.output), tool_id=trace.tool_id)


def as_chunk(source: SourceRef) -> RetrievedChunk:
    """Tool results as pseudo-passages, so evaluation treats their [n] like any other source."""
    return RetrievedChunk(rank=source.n, score=1.0, chunk_id=f"tool-{source.n}", document_id="tool",
                          filename=f"tool:{source.tool_id}", location=source.label.split(" ", 3)[-1], kind="text",
                          page=None, section=None, row_start=None, row_end=None, text=source.text)


@dataclass
class RuntimeResult:
    response: ChatResponse
    passages: list[RetrievedChunk]  # retrieved passages, then tool results as pseudo-passages, in [n] order
    completion_tokens: int


class AgentRuntime:
    def __init__(self, agent: LoadedAgent, embedder: Embedder, generator: StructuredGenerator,
                 registry: ToolRegistry, settings: RuntimeSettings) -> None:
        self.agent = agent
        self.definition = agent.definition
        self.generator = generator
        self.settings = settings
        self.retriever = Retriever(agent.knowledge_base, embedder, self.definition.retrieval)
        self.guard = RefusalGuard(self.definition, embedder, similarity=settings.refusal_similarity,
                                  margin=settings.refusal_margin)
        self.tools = ToolExecutor(registry, agent.allowed_tools, agent.tool_context, max_calls=settings.max_tool_calls)

    # --- one turn ---------------------------------------------------------------------

    def respond(self, message: str, history: list[ChatTurn] | None = None) -> RuntimeResult:
        started = time.perf_counter()
        history = list(history or [])
        message = message.strip()
        query = retrieval_query(message, history)

        guard = self.guard.check_topic(message)
        if guard.action != "none":
            return self._declined(guard, query, started, ToolPlanTrace(planned=False, reason="Not reached: the topic guard declined."))

        chunks = self.retriever.retrieve(query)
        sources = [passage_source(i, c) for i, c in enumerate(chunks, start=1)]

        plan, calls = self.tools.plan(self.generator, purpose=self.definition.purpose, question=message, history=history)
        traces = self.tools.execute(calls)
        for index, trace in enumerate(traces, start=1):
            if trace.ok:
                trace.source_n = len(sources) + 1
                sources.append(tool_source(trace.source_n, index, trace))

        if not sources:
            return self._declined(RefusalGuard.no_evidence(self.definition.retrieval.min_score), query, started, plan, traces)

        prompt = render_prompt(RUNTIME_PROMPT, system_prompt=self.definition.system_prompt,
                               history=format_history(history), passages=format_sources(sources), question=message)
        response = self.generator.generate_text(prompt, max_tokens=self.settings.max_answer_tokens)
        tokens = response.completion_tokens
        result = finalise(response.content, sources, self.definition)
        repaired = False
        for _ in range(self.settings.contract_retries if result.violations else 0):
            retry = self.generator.generate_text(self._repair_prompt(prompt, response.content, result),
                                                 max_tokens=self.settings.max_answer_tokens)
            tokens += retry.completion_tokens
            retried = finalise(retry.content, sources, self.definition)
            repaired = True
            # Keep the regenerated answer only if it breaks fewer rules.
            if len(retried.violations) <= len(result.violations):
                result, response = retried, retry
            if not result.violations:
                break

        for s in sources:
            s.cited = s.n in result.cited
        return RuntimeResult(
            response=self._response(result.answer, result.body, sources, plan, traces, NO_ACTION, result, query,
                                    repaired, response.model, prompt.version, started),
            passages=[*chunks, *(as_chunk(s) for s in sources if s.kind == "tool")],
            completion_tokens=tokens,
        )

    # --- helpers ----------------------------------------------------------------------

    @staticmethod
    def _repair_prompt(prompt: RenderedPrompt, previous: str, result: Finalised) -> RenderedPrompt:
        feedback = "\n".join(f"- {v}" for v in result.violations)
        return RenderedPrompt(
            name=prompt.name, version=prompt.version, system=prompt.system,
            user=f"{prompt.user}\n\nYOUR PREVIOUS ANSWER:\n{previous.strip()}\n\nIt broke these rules:\n{feedback}\n"
                 "Write the corrected answer.",
        )

    def _declined(self, guard: GuardDecision, query: str, started: float, plan: ToolPlanTrace,
                  traces: list[ToolCallTrace] | None = None) -> RuntimeResult:
        message = self.guard.message(guard)
        checks = [ContractCheck(name="decline_without_citations", passed=True,
                                detail=f"Fixed message from the refusal policy ({guard.rule}).")]
        response = self._response(message, message, [], plan, traces or [], guard, None, query, False, None, None,
                                  started, checks=checks)
        return RuntimeResult(response=response, passages=[], completion_tokens=0)

    def _response(self, answer: str, body: str, sources: list[SourceRef], plan: ToolPlanTrace,
                  traces: list[ToolCallTrace], guard: GuardDecision, result: Finalised | None, query: str,
                  repaired: bool, model: str | None, prompt_version: str | None, started: float,
                  checks: list[ContractCheck] | None = None) -> ChatResponse:
        contract = checks if checks is not None else (result.checks if result else [])
        d = self.definition
        return ChatResponse(
            agent_id=d.agent_id, agent_name=d.name, version=d.version, answer=answer, body=body, sources=sources,
            tool_plan=plan, tool_calls=traces, guard=guard, contract=contract,
            contract_satisfied=all(c.passed for c in contract), retrieval_query=query, repaired=repaired,
            model=model, prompt_version=prompt_version, llm_calls=0,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
