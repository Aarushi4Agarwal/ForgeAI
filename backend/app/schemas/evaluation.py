"""Evaluation contracts: LLM drafts, validated cases, judge verdicts, scores, summaries.

Drafts (``*Draft``) are what the LLM may write. Everything else is assembled
by code: case IDs, categories, source references (taken from the seed
passage the case was generated from), scores and pass/fail decisions.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.models.enums import EvalCategory

Fact = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=160)]


# --- LLM drafts -------------------------------------------------------------------


class CaseDraft(BaseModel):
    """One answer-type test case written from one or two seed passages."""

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=240)]
    expected_answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=400)]
    expected_facts: list[Fact] = Field(min_length=1, max_length=4)


class OutOfScopeQuestion(BaseModel):
    slot: str = Field(description="The slot label, e.g. S1.")
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=240)]


class OutOfScopeDraft(BaseModel):
    questions: list[OutOfScopeQuestion]


FactVerdictLabel = Literal["stated", "contradicted", "missing"]
GroundednessLabel = Literal["fully_supported", "mostly_supported", "unsupported"]


class FactVerdict(BaseModel):
    id: str  # F1, F2, ... as shown to the judge
    verdict: FactVerdictLabel


class JudgeVerdict(BaseModel):
    facts: list[FactVerdict]
    unsupported_claims: list[Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]] = Field(max_length=5)
    groundedness: GroundednessLabel
    declined: bool
    asked_clarification: bool
    rationale: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


# --- the dataset ---------------------------------------------------------------------


class ExpectedSource(BaseModel):
    document_id: str
    filename: str
    chunk_id: str
    location: str
    excerpt: str


class CaseGeneration(BaseModel):
    """How a case was produced: auditable, so nobody has to trust the dataset blindly."""

    method: Literal["llm_from_passage", "llm_from_passage_pair", "llm_out_of_scope", "composed_from_two_cases"]
    seed_chunk_ids: list[str]
    focus: str  # the category instruction key used
    target_topic: str | None = None  # out-of-scope: the refused / unsupported topic
    prompt_name: str
    prompt_version: str
    validation_checks: list[str]  # what the case passed before it was accepted
    notes: list[str] = Field(default_factory=list)  # deterministic repairs applied (e.g. dropped facts)


class EvalCase(BaseModel):
    case_key: str
    category: EvalCategory
    question: str
    expected_behavior: str
    expected_answer: str | None
    expected_facts: list[str]
    expected_sources: list[ExpectedSource]
    should_refuse: bool
    generation: CaseGeneration


class RejectedCase(BaseModel):
    category: EvalCategory
    seed_chunk_ids: list[str]
    reason: str


class EvalDataset(BaseModel):
    run_id: str
    agent_id: str
    generated_at: datetime
    model: str
    counts: dict[str, int]  # per category
    requested: dict[str, int]
    cases: list[EvalCase]
    rejected: list[RejectedCase]
    notes: list[str]


# --- results ------------------------------------------------------------------------


class CaseScore(BaseModel):
    groundedness: float | None
    correctness: float | None
    citation_score: float | None
    completeness: float | None
    refusal_correct: bool
    final_score: float
    passed: bool
    reasons: list[str]  # human-readable explanation of every deduction / gate


class MetricMeans(BaseModel):
    groundedness: float | None
    correctness: float | None
    citation_score: float | None
    completeness: float | None
    refusal_accuracy: float | None


class CategorySummary(BaseModel):
    total: int
    passed: int
    mean_score: float


class EvaluationSummary(BaseModel):
    iteration: int
    agent_version: int
    total: int
    passed: int
    failed: int
    unscored: int  # judge failed: counted as failed with score 0, never guessed
    pass_rate: float
    mean_score: float
    metrics: MetricMeans
    by_category: dict[str, CategorySummary]
    case_pass_threshold: float
    acceptance_pass_rate: float
    meets_acceptance: bool
    agent_model: str
    judge_model: str
    same_model_as_agent: bool
    started_at: datetime
    finished_at: datetime
    duration_seconds: float


class EvaluationProgress(BaseModel):
    phase: Literal["answering", "judging", "done"]
    done: int
    total: int
    iteration: int


# --- API ----------------------------------------------------------------------------


class EvaluationResultRead(BaseModel):
    iteration: int
    agent_version: int
    actual_response: str
    retrieved_evidence: list[dict[str, Any]]
    groundedness: float | None
    correctness: float | None
    citation_score: float | None
    completeness: float | None
    refusal_correct: bool | None
    final_score: float
    passed: bool
    failure_category: str | None
    judge_rationale: str | None
    deterministic_checks: dict[str, Any]
    created_at: datetime


class EvaluationCaseRead(BaseModel):
    case_key: str
    category: EvalCategory
    question: str
    expected_behavior: str
    expected_answer: str | None
    expected_facts: list[str]
    expected_sources: list[dict[str, Any]]
    should_refuse: bool
    generation: CaseGeneration | None  # how the case was made (from the dataset artifact)
    result: EvaluationResultRead | None  # for the requested iteration


class EvaluationCaseList(BaseModel):
    run_id: str
    iteration: int | None
    total: int
    items: list[EvaluationCaseRead]


EvaluationState = Literal["not_started", "generating", "generated", "evaluating", "evaluated", "failed"]


class EvaluationOverview(BaseModel):
    run_id: str
    status: EvaluationState
    case_count: int
    cases_by_category: dict[str, int]
    rejected_count: int
    dataset_notes: list[str]
    progress: EvaluationProgress | None
    latest: EvaluationSummary | None
    iterations: list[EvaluationSummary]
