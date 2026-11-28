"""Groundability guard contracts: per-topic coverage and the grounded scope."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

CoverageStatus = Literal["supported", "partially_supported", "unsupported"]
VerifierVerdict = Literal["covered", "partial", "not_covered"]


# --- LLM verifier output (kept minimal for a small model) ---------------------


class VerifierDraft(BaseModel):
    verdict: VerifierVerdict
    supporting_evidence: list[str] = Field(max_length=5, description="Labels such as 'E1' of passages that support the topic.")
    missing_aspects: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=160)]] = Field(
        max_length=4, description="Parts of the topic the passages do not cover."
    )
    rationale: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)]


# --- report -------------------------------------------------------------------


class EvidenceItem(BaseModel):
    label: str  # E1, E2, ... as shown to the verifier
    chunk_id: str
    document_id: str
    filename: str
    location: str
    score: float
    snippet: str
    cited_by_verifier: bool = False


class TopicCoverage(BaseModel):
    topic: str
    status: CoverageStatus
    best_score: float
    documents: list[str]  # filenames with evidence above the weak threshold
    evidence: list[EvidenceItem]
    verifier_verdict: VerifierVerdict | None  # None when no evidence was worth verifying
    missing_aspects: list[str]
    rationale: str
    decided_by: str  # the rule that produced the status
    recommendation: str


class GroundabilityThresholds(BaseModel):
    strong_score: float
    weak_score: float
    top_k: int
    evidence_for_verifier: int


class CoverageSummary(BaseModel):
    supported: int
    partially_supported: int
    unsupported: int
    coverage_ratio: float  # (supported + 0.5 * partial) / topics


class CoverageReport(BaseModel):
    knowledge_base_id: str
    embedding_model: str
    thresholds: GroundabilityThresholds
    topics: list[TopicCoverage]
    summary: CoverageSummary
    prompt_version: str
    generated_at: datetime


# --- scope handed to the agent generator ----------------------------------------


class PartialTopic(BaseModel):
    topic: str
    caveat: str


class GroundedScope(BaseModel):
    """What the generated agent may answer, after the groundability guard."""

    answerable_topics: list[str]
    partially_answerable: list[PartialTopic]
    unsupported_topics: list[str]
    restrictions: list[str]  # rules injected into the agent's system prompt


class GroundabilityState(BaseModel):
    status: Literal["not_started", "running", "ready"]
    report: CoverageReport | None = None
    scope: GroundedScope | None = None
