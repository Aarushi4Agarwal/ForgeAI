"""Agent runtime (Milestone 10): chat requests and fully traced responses.

Every response carries its own evidence: the retrieval query, the numbered
sources the model saw (document passages and tool results), the tool calls,
the refusal-guard decision, and the output-contract checks. Nothing about how
an answer was produced is hidden from the caller.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

MAX_HISTORY_MESSAGES = 20

Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]


class ChatRequest(BaseModel):
    message: Message
    history: list[ChatTurn] = Field(default_factory=list, max_length=MAX_HISTORY_MESSAGES)
    version: int | None = Field(None, ge=1, description="Agent version to run; defaults to the current version.")


class SourceRef(BaseModel):
    """One numbered source [n] the model was given."""

    n: int
    kind: Literal["passage", "tool"]
    label: str  # "filename · location" or "tool_id · call k"
    text: str
    cited: bool = False
    # passages
    chunk_id: str | None = None
    document_id: str | None = None
    filename: str | None = None
    location: str | None = None
    score: float | None = None
    # tool results
    tool_id: str | None = None


class ToolCallTrace(BaseModel):
    tool_id: str
    arguments: dict[str, Any]
    ok: bool
    output: dict[str, Any] | None = None
    error: str | None = None
    duration_ms: int
    source_n: int | None = None  # the [n] its result was given as (successful calls only)


class ToolPlanTrace(BaseModel):
    planned: bool  # False when the agent has no tools (no planner call is made)
    reason: str
    error: str | None = None  # the planner's output was unusable; the turn continued without tools


class GuardDecision(BaseModel):
    """Deterministic decisions taken before or instead of the model."""

    action: Literal["none", "refused", "not_covered"]
    rule: str
    detail: str
    topic: str | None = None
    similarity: float | None = None


class ContractCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class ChatResponse(BaseModel):
    agent_id: str
    agent_name: str
    version: int
    answer: str  # body + the canonical sources list
    body: str  # the answer without the sources list
    sources: list[SourceRef]
    tool_plan: ToolPlanTrace
    tool_calls: list[ToolCallTrace]
    guard: GuardDecision
    contract: list[ContractCheck]
    contract_satisfied: bool
    retrieval_query: str
    repaired: bool  # a contract violation triggered one regeneration
    model: str | None
    prompt_version: str | None
    llm_calls: int
    duration_ms: int
