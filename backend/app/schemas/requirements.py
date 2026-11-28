"""Intake interview and requirements contracts.

``*Draft`` models are what the LLM is asked to produce (kept minimal so a 3B
model can fill them reliably). The service layer turns drafts into the full
domain objects by adding IDs, enforcing limits and normalising text.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
QuestionCategory = Literal["audience", "scope", "tone", "refusal", "output_format", "other"]


# --- interview ----------------------------------------------------------------


class QuestionDraft(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=300)]
    category: QuestionCategory
    why: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)] = Field(
        description="What gap in the brief or documents this question resolves."
    )
    essential: bool = Field(description="True if the agent cannot be specified safely without the answer.")


class QuestionSetDraft(BaseModel):
    questions: list[QuestionDraft] = Field(max_length=5)


class InterviewQuestion(QuestionDraft):
    id: str  # "Q1".."Q5"


class InterviewAnswer(BaseModel):
    question_id: str
    answer: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None
    skipped: bool = False


class Interview(BaseModel):
    questions: list[InterviewQuestion]
    answers: list[InterviewAnswer] = Field(default_factory=list)
    prompt_version: str
    generated_at: datetime
    answered_at: datetime | None = None


class AnswerSubmission(BaseModel):
    answers: list[InterviewAnswer]


# --- requirements --------------------------------------------------------------


class RequirementsDocument(BaseModel):
    agent_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=80)]
    purpose: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=600)]
    audience: list[ShortText] = Field(min_length=1, max_length=8)
    scope: list[ShortText] = Field(min_length=1, max_length=12)
    must_answer_topics: list[ShortText] = Field(min_length=1, max_length=12)
    must_refuse_topics: list[ShortText] = Field(default_factory=list, max_length=12)
    tone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
    output_format: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
    groundability_constraints: list[ShortText] = Field(default_factory=list, max_length=12)


class RequirementsDraft(BaseModel):
    """What the requirements job persists before human approval."""

    requirements: RequirementsDocument
    normalization_notes: list[str] = Field(default_factory=list)
    prompt_version: str
    generated_at: datetime


class ApprovalRequest(BaseModel):
    requirements: RequirementsDocument


class ApprovalRecord(BaseModel):
    approved_at: datetime
    edited: bool
    changed_fields: list[str]


class RequirementsState(BaseModel):
    status: Literal["not_started", "generating", "draft", "approved"]
    draft: RequirementsDraft | None = None
    approved: RequirementsDocument | None = None
    approval: ApprovalRecord | None = None


class InterviewState(BaseModel):
    status: Literal["not_started", "generating", "awaiting_answers", "answered"]
    interview: Interview | None = None


class StartFactoryRequest(BaseModel):
    brief: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=5000)]
    document_ids: list[str] = Field(min_length=1, max_length=50)
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)] | None = None
