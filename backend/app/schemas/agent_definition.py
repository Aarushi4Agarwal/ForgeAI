"""Declarative agent definition: everything needed to run an agent, as validated JSON.

The definition is self-contained: the generic runtime (Milestone 10) loads it
from JSON and executes it without access to the factory pipeline. Every
optimization (Milestone 09) produces a new immutable *version* of it.

The system prompt is stored both assembled (``system_prompt``) and as named
``prompt_sections``, so the optimizer can make targeted edits to one section
and versions can be diffed section by section.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.groundability import PartialTopic
from app.schemas.ingestion import ChunkingConfig
from app.schemas.retrieval import RetrievalConfig

SCHEMA_VERSION = "1.0"


# --- LLM draft (minimal on purpose) ----------------------------------------------


class PersonaDraft(BaseModel):
    """The only part of the agent the LLM writes. Safety rules are assembled by code."""

    role_description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=40, max_length=600)] = Field(
        description="Two or three sentences: who the assistant is, who it helps and what it helps with."
    )
    answering_guidelines: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=200)]] = Field(
        min_length=3, max_length=6, description="Style and structure guidance for answers."
    )


# --- tools -------------------------------------------------------------------------


class ToolDecision(BaseModel):
    tool_id: str
    name: str
    selected: bool
    rationale: str
    evidence: list[str]  # what triggered (or failed to trigger) selection


class SelectedTool(BaseModel):
    tool_id: str
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    usage_restrictions: list[str]
    requires_network: bool


# --- policies & contracts ------------------------------------------------------------


class KnowledgeBaseDocumentRef(BaseModel):
    document_id: str
    filename: str
    sha256: str
    file_type: str


class KnowledgeBaseConfig(BaseModel):
    knowledge_base_id: str
    embedding_model: str
    documents: list[KnowledgeBaseDocumentRef]
    chunk_count: int


class RefusalPolicy(BaseModel):
    must_refuse_topics: list[str]
    unsupported_topics: list[str]  # groundability guard: not in the documents
    refusal_message: str
    not_covered_message: str


class CitationPolicy(BaseModel):
    required: bool = True
    format: str = "[n] filename · location"
    rule: str = "Every factual statement must be supported by at least one cited source passage."


class OutputContract(BaseModel):
    format: Literal["markdown"] = "markdown"
    structure: list[str] = Field(default_factory=lambda: ["answer", "sources"])
    max_words: int = 220
    requester_format: str  # the approved requirements' output_format, verbatim


class GenerationInfo(BaseModel):
    model: str
    prompt_name: str
    prompt_version: str
    temperature: float
    seed: int
    generated_at: datetime


# --- the definition ------------------------------------------------------------------


class AgentDefinition(BaseModel):
    schema_version: str = SCHEMA_VERSION
    agent_id: str
    version: int = Field(ge=1)
    name: str
    source_run_id: str
    created_at: datetime

    purpose: str
    audience: list[str]
    tone: str
    scope: list[str]
    answerable_topics: list[str]
    partially_answerable: list[PartialTopic]

    refusal_policy: RefusalPolicy
    knowledge_base: KnowledgeBaseConfig
    chunking: ChunkingConfig
    retrieval: RetrievalConfig
    tools: list[SelectedTool]
    tool_audit: list[ToolDecision]
    output_contract: OutputContract
    citation_policy: CitationPolicy
    groundability_restrictions: list[str]

    prompt_sections: dict[str, str]  # ordered, named sections
    system_prompt: str  # sections assembled
    generation: GenerationInfo
    change_summary: str = "Initial generation"
