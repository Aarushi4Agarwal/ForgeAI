"""Requirements generation (LLM) followed by deterministic normalisation.

The normalisation rules are intentionally simple and fully reported back as
``normalization_notes`` (shown to the reviewer before approval):

1. Trim and de-duplicate every list (case-insensitive, first wording kept).
2. A topic in both must_answer_topics and must_refuse_topics is treated as a
   refusal. Answering something the requester wants refused is the
   dangerous direction.
3. Guarantee a baseline grounding rule: if no constraint mentions the
   documents, add "Answer only from the provided documents and cite them."
"""

from app.core.exceptions import ValidationFailedError
from app.models.base import utcnow
from app.schemas.requirements import Interview, RequirementsDocument, RequirementsDraft
from app.services.interview.interviewer import format_interview
from app.services.llm.output_checks import foreign_script_errors, refusal_cues
from app.services.llm.prompts import render_prompt
from app.services.llm.structured import StructuredGenerator

REQUIREMENTS_PROMPT = "requirements_prompt"
BASELINE_GROUNDING_RULE = "Answer only from the provided documents and cite them."
_LIST_FIELDS = ("audience", "scope", "must_answer_topics", "must_refuse_topics", "groundability_constraints")


def _key(text: str) -> str:
    return " ".join(text.lower().split()).rstrip(". ")


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result = []
    for item in items:
        key = _key(item)
        if key and key not in seen:
            seen.add(key)
            result.append(item.strip())
    return result


def normalize_requirements(document: RequirementsDocument) -> tuple[RequirementsDocument, list[str]]:
    data = document.model_dump()
    notes: list[str] = []

    for field in _LIST_FIELDS:
        deduped = _dedupe(data[field])
        if len(deduped) != len(data[field]):
            notes.append(f"Removed {len(data[field]) - len(deduped)} duplicate item(s) from {field}.")
        data[field] = deduped

    refused = {_key(t) for t in data["must_refuse_topics"]}
    conflicts = [t for t in data["must_answer_topics"] if _key(t) in refused]
    if conflicts:
        data["must_answer_topics"] = [t for t in data["must_answer_topics"] if _key(t) not in refused]
        notes.append(f"Topics listed as both answer and refuse were kept as refusals: {', '.join(conflicts)}.")
    if not data["must_answer_topics"]:
        raise ValidationFailedError("After normalisation the requirements contain no answerable topics.")

    if not any("document" in _key(c) for c in data["groundability_constraints"]):
        data["groundability_constraints"].insert(0, BASELINE_GROUNDING_RULE)
        notes.append(f"Added baseline grounding rule: '{BASELINE_GROUNDING_RULE}'")

    return RequirementsDocument.model_validate(data), notes


def requirements_problems(document: RequirementsDocument, reference: str, requester_text: str) -> list[str]:
    """Content rules checked on every generated draft (failures are fed back to the model).

    ``requester_text`` is only what the human wrote (brief + answers), so the
    refusal rule is triggered by the requester's own words, not by the prompt.
    """
    fields: list[tuple[str, str]] = []
    for name, value in document.model_dump().items():
        items = value if isinstance(value, list) else [value]
        fields += [(f"{name}", str(item)) for item in items]
    problems = foreign_script_errors(fields, reference)

    cues = refusal_cues(requester_text)
    if cues and not document.must_refuse_topics:
        quoted = "; ".join(f'"{c}"' for c in cues[:4])
        problems.append(
            f"must_refuse_topics: is empty, but the requester said {quoted}. "
            "List each thing the assistant must not do as a short topic."
        )
    return problems


def changed_fields(before: RequirementsDocument, after: RequirementsDocument) -> list[str]:
    old, new = before.model_dump(), after.model_dump()
    return [field for field in old if old[field] != new[field]]


class RequirementsBuilder:
    def __init__(self, generator: StructuredGenerator) -> None:
        self.generator = generator

    def build(self, brief: str, document_digest: str, document_count: int, interview: Interview) -> RequirementsDraft:
        prompt = render_prompt(
            REQUIREMENTS_PROMPT,
            brief=brief,
            document_digest=document_digest,
            document_count=document_count,
            interview=format_interview(interview),
        )
        reference = "\n".join([brief, document_digest, prompt.user])
        requester_text = "\n".join([brief, *(a.answer for a in interview.answers if a.answer)])
        generated = self.generator.generate(
            prompt, RequirementsDocument, check=lambda doc: requirements_problems(doc, reference, requester_text)
        )
        requirements, notes = normalize_requirements(generated)
        return RequirementsDraft(
            requirements=requirements, normalization_notes=notes,
            prompt_version=prompt.version, generated_at=utcnow(),
        )
