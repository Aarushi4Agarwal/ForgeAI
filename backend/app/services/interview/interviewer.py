"""Intake interviewer: brief + document digest -> at most N clarification questions.

The LLM proposes questions; deterministic code then enforces the contract:
duplicates are removed, the hard cap is applied even if the schema
constraint was somehow bypassed, and stable IDs (Q1..Qn) are assigned.
"""

from app.core.exceptions import ValidationFailedError
from app.models.base import utcnow
from app.schemas.requirements import (
    AnswerSubmission,
    Interview,
    InterviewAnswer,
    InterviewQuestion,
    QuestionSetDraft,
)
from app.services.llm.output_checks import foreign_script_errors
from app.services.llm.prompts import render_prompt
from app.services.llm.structured import StructuredGenerator

INTAKE_PROMPT = "intake_prompt"
_LEAKED_ANNOTATIONS = ("why?", "why:", "(essential)", "essential:")


def question_problems(draft: QuestionSetDraft, reference: str) -> list[str]:
    """Content rules the schema cannot express (fed back to the model on failure)."""
    problems = []
    for i, q in enumerate(draft.questions):
        if any(marker in q.question.lower() for marker in _LEAKED_ANNOTATIONS):
            problems.append(f"questions[{i}].question: contains annotations; put only the question itself here and the reason in 'why'")
        if not q.question.rstrip().endswith("?"):
            problems.append(f"questions[{i}].question: must be a single question ending with '?'")
    fields = [(f"questions[{i}].{name}", getattr(q, name)) for i, q in enumerate(draft.questions) for name in ("question", "why")]
    return problems + foreign_script_errors(fields, reference)


def _normalized(text: str) -> str:
    return " ".join(text.lower().split()).rstrip("?.! ")


class Interviewer:
    def __init__(self, generator: StructuredGenerator, *, max_questions: int = 5) -> None:
        self.generator = generator
        self.max_questions = max_questions

    def generate(self, brief: str, document_digest: str, document_count: int) -> Interview:
        prompt = render_prompt(
            INTAKE_PROMPT,
            brief=brief,
            document_digest=document_digest,
            document_count=document_count,
            max_questions=self.max_questions,
        )
        reference = "\n".join([brief, document_digest])
        draft = self.generator.generate(prompt, QuestionSetDraft, check=lambda d: question_problems(d, reference))

        questions: list[InterviewQuestion] = []
        seen: set[str] = set()
        for proposed in draft.questions:
            key = _normalized(proposed.question)
            if key in seen:
                continue
            seen.add(key)
            questions.append(InterviewQuestion(id=f"Q{len(questions) + 1}", **proposed.model_dump()))
            if len(questions) == self.max_questions:
                break
        return Interview(questions=questions, prompt_version=prompt.version, generated_at=utcnow())


def validate_answers(interview: Interview, submission: AnswerSubmission) -> list[InterviewAnswer]:
    """Every question must be answered or explicitly skipped; essential ones can't be skipped."""
    by_id = {q.id: q for q in interview.questions}
    answers: dict[str, InterviewAnswer] = {}
    errors: list[str] = []
    reported: set[str] = set()  # question ids that already have an error

    def fail(question_id: str, message: str) -> None:
        errors.append(message)
        reported.add(question_id)

    for answer in submission.answers:
        qid = answer.question_id
        question = by_id.get(qid)
        if question is None:
            fail(qid, f"Unknown question id '{qid}'.")
        elif qid in answers or qid in reported:
            fail(qid, f"'{qid}' was answered more than once.")
        elif answer.skipped and question.essential:
            fail(qid, f"'{qid}' is essential and cannot be skipped.")
        elif not answer.skipped and not answer.answer:
            fail(qid, f"'{qid}' needs an answer or must be skipped explicitly.")
        else:
            answers[qid] = InterviewAnswer(
                question_id=qid, answer=None if answer.skipped else answer.answer, skipped=answer.skipped
            )

    errors += [f"'{qid}' was not answered." for qid in by_id if qid not in answers and qid not in reported]
    if errors:
        raise ValidationFailedError("The interview answers are incomplete or invalid.", details={"errors": errors})
    return [answers[q.id] for q in interview.questions]


def format_interview(interview: Interview) -> str:
    """Render questions and answers for the requirements prompt."""
    if not interview.questions:
        return "(no clarification was needed)"
    answers = {a.question_id: a for a in interview.answers}
    lines = []
    for question in interview.questions:
        answer = answers.get(question.id)
        reply = answer.answer if answer and not answer.skipped else "(skipped: choose a conservative default)"
        lines.append(f"{question.id} [{question.category}] {question.question}\nA: {reply}")
    return "\n".join(lines)
