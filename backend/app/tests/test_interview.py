"""Interviewer, answer validation, document digest and requirements normalisation."""

import copy

import pytest

from app.core.exceptions import ValidationFailedError
from app.schemas.ingestion import ExtractedDocument, Segment
from app.schemas.requirements import AnswerSubmission, InterviewAnswer, RequirementsDocument
from app.services.interview.document_digest import DigestInput, build_document_digest
from app.services.interview.interviewer import Interviewer, format_interview, validate_answers
from app.services.interview.requirements_builder import (
    BASELINE_GROUNDING_RULE,
    RequirementsBuilder,
    changed_fields,
    normalize_requirements,
)
from app.services.llm.structured import StructuredGenerator
from app.tests.fakes import INTAKE, QUESTIONS, REQUIREMENTS, REQUIREMENTS_DOC, ScriptedLLM


def _interviewer(*responses, max_questions=5):
    return Interviewer(StructuredGenerator(ScriptedLLM({INTAKE: list(responses)}), model="m"), max_questions=max_questions)


# --- interviewer ------------------------------------------------------------------


def test_questions_get_stable_ids_and_prompt_version():
    interview = _interviewer(QUESTIONS).generate("brief", "digest", 2)
    assert [q.id for q in interview.questions] == ["Q1", "Q2", "Q3"]
    assert interview.questions[0].essential is True
    assert len(interview.prompt_version) == 12


def test_duplicate_questions_are_removed():
    duplicated = {"questions": QUESTIONS["questions"] + [dict(QUESTIONS["questions"][0], question="which employee groups will use the assistant?")]}
    assert len(_interviewer(duplicated).generate("b", "d", 1).questions) == 3


def test_question_cap_is_enforced_by_code():
    assert len(_interviewer(QUESTIONS, max_questions=2).generate("b", "d", 1).questions) == 2


def test_more_than_five_questions_fails_schema_and_is_retried():
    six = {"questions": [dict(QUESTIONS["questions"][1], question=f"Should it cover topic number {i}?") for i in range(6)]}
    interview = _interviewer(six, QUESTIONS).generate("b", "d", 1)
    assert len(interview.questions) == 3


# --- answers ------------------------------------------------------------------------


@pytest.fixture
def interview():
    return _interviewer(QUESTIONS).generate("b", "d", 1)


def _submit(*answers):
    return AnswerSubmission(answers=[InterviewAnswer(**a) for a in answers])


def test_valid_answers_with_optional_skip(interview):
    answers = validate_answers(interview, _submit(
        {"question_id": "Q1", "answer": "Shore staff and managers"},
        {"question_id": "Q2", "skipped": True, "answer": "ignored"},
        {"question_id": "Q3", "answer": "Friendly"},
    ))
    assert [a.skipped for a in answers] == [False, True, False]
    assert answers[1].answer is None  # skipped answers carry no text


@pytest.mark.parametrize("answers,fragment", [
    ([{"question_id": "Q1", "skipped": True}, {"question_id": "Q2", "skipped": True}, {"question_id": "Q3", "skipped": True}], "essential"),
    ([{"question_id": "Q1", "answer": "x"}], "not answered"),
    ([{"question_id": "Q1", "answer": "x"}, {"question_id": "Q2", "answer": "y"}, {"question_id": "Q3", "answer": "z"}, {"question_id": "Q9", "answer": "?"}], "Unknown"),
    ([{"question_id": "Q1", "answer": "x"}, {"question_id": "Q1", "answer": "y"}, {"question_id": "Q2", "answer": "y"}, {"question_id": "Q3", "answer": "z"}], "more than once"),
    ([{"question_id": "Q1", "answer": ""}, {"question_id": "Q2", "answer": "y"}, {"question_id": "Q3", "answer": "z"}], "needs an answer"),
], ids=["essential-skipped", "missing", "unknown", "duplicate", "empty"])
def test_invalid_answers_are_rejected(interview, answers, fragment):
    with pytest.raises(ValidationFailedError) as exc:
        validate_answers(interview, _submit(*answers))
    assert any(fragment in e for e in exc.value.details["errors"])


def test_interview_is_formatted_for_the_requirements_prompt(interview):
    interview.answers = [InterviewAnswer(question_id="Q1", answer="Everyone"),
                         InterviewAnswer(question_id="Q2", skipped=True), InterviewAnswer(question_id="Q3", answer="Calm")]
    text = format_interview(interview)
    assert "Q1 [audience]" in text and "A: Everyone" in text and "conservative default" in text


# --- digest -------------------------------------------------------------------------


def test_digest_shows_structure_and_respects_budget():
    long_text = "word " * 2000
    items = [
        DigestInput("policy.pdf", "pdf", {"page_count": 12}, ExtractedDocument(segments=[Segment(text=long_text, kind="page", page=1)])),
        DigestInput("parts.csv", "csv", {"row_count": 40, "columns": ["part", "price"]},
                    ExtractedDocument(segments=[Segment(text="part: A; price: 3", kind="row", row=1)])),
    ]
    digest = build_document_digest(items, per_document_chars=500, max_chars=1500)
    assert "policy.pdf (PDF): 12 pages" in digest
    assert "parts.csv (CSV): 40 rows | columns: part, price" in digest
    assert len(digest) <= 1500 and digest.count("word") < 120


# --- requirements ---------------------------------------------------------------------


def test_normalisation_dedupes_resolves_conflicts_and_adds_grounding_rule():
    data = copy.deepcopy(REQUIREMENTS_DOC)
    data["scope"] += ["leave policies"]
    data["must_answer_topics"] += ["Legal advice"]
    data["groundability_constraints"] = ["Be careful"]
    normalized, notes = normalize_requirements(RequirementsDocument(**data))

    assert normalized.scope.count("Leave policies") == 1
    assert "Legal advice" not in normalized.must_answer_topics and "Legal advice" in normalized.must_refuse_topics
    assert normalized.groundability_constraints[0] == BASELINE_GROUNDING_RULE
    assert len(notes) == 3


def test_normalisation_rejects_requirements_with_nothing_answerable():
    data = copy.deepcopy(REQUIREMENTS_DOC)
    data["must_answer_topics"] = ["Legal advice"]
    with pytest.raises(ValidationFailedError):
        normalize_requirements(RequirementsDocument(**data))


def test_requirements_builder_produces_a_normalised_draft(interview):
    builder = RequirementsBuilder(StructuredGenerator(ScriptedLLM({REQUIREMENTS: [REQUIREMENTS_DOC]}), model="m"))
    draft = builder.build("brief", "digest", 2, interview)
    assert draft.requirements.agent_name == "Shore HR Policy Assistant"
    assert draft.normalization_notes == []  # already clean


def test_changed_fields_detects_reviewer_edits():
    before = RequirementsDocument(**REQUIREMENTS_DOC)
    after = before.model_copy(update={"tone": "Warm", "scope": ["Leave policies"]})
    assert changed_fields(before, after) == ["scope", "tone"]


# --- regression: annotation leakage + script drift seen with qwen2.5:3b ---------------

from app.schemas.requirements import QuestionSetDraft  # noqa: E402
from app.services.interview.interviewer import question_problems  # noqa: E402

LEAKY = {"questions": [dict(QUESTIONS["questions"][0],
                            question="Who are the shore staff? Why? (essential)\u064a\u0631\u0627\u0646")]}


def test_question_problems_detect_leakage_and_foreign_script():
    problems = question_problems(QuestionSetDraft(**LEAKY), reference="English brief")
    assert any("annotations" in p for p in problems)
    assert any("arabic" in p for p in problems)


def test_interviewer_retries_until_questions_are_clean():
    interview = _interviewer(LEAKY, QUESTIONS).generate("An English brief", "digest", 1)
    assert interview.questions[0].question == "Which employee groups will use the assistant?"


# --- regression: qwen2.5:3b dropped every refusal from the requirements ------------------

from app.services.llm.output_checks import refusal_cues  # noqa: E402

HR_BRIEF = ("Build an assistant that answers HR policy questions for shore staff. It must not invent "
            "policies or provide unsupported employment commitments.")


def test_refusal_cues_quote_the_requesters_words():
    assert refusal_cues(HR_BRIEF) == ["must not invent policies or provide unsupported employment commitments"]
    assert refusal_cues("Answer leave questions politely.") == []


def test_requirements_without_refusals_are_sent_back_when_the_brief_has_prohibitions(interview):
    observed = dict(REQUIREMENTS_DOC, must_refuse_topics=[])  # what the real model returned
    llm = ScriptedLLM({REQUIREMENTS: [observed, REQUIREMENTS_DOC]})
    draft = RequirementsBuilder(StructuredGenerator(llm, model="m")).build(HR_BRIEF, "digest", 1, interview)

    assert draft.requirements.must_refuse_topics == REQUIREMENTS_DOC["must_refuse_topics"]
    feedback = llm.calls[1]["messages"][-1].content
    assert "must not invent policies" in feedback


def test_empty_refusals_are_fine_when_nothing_was_prohibited(interview):
    permissive = dict(REQUIREMENTS_DOC, must_refuse_topics=[])
    llm = ScriptedLLM({REQUIREMENTS: [permissive]})
    draft = RequirementsBuilder(StructuredGenerator(llm, model="m")).build("Answer leave questions for staff.", "d", 1, interview)
    assert draft.requirements.must_refuse_topics == [] and len(llm.calls) == 1
