"""System prompt assembly from named sections.

The LLM contributes only ``role`` and ``guidelines`` (persona and style).
Every rule that protects users, such as what may be answered, what must be
refused, what the documents do not cover, grounding, citations and tool use,
is written here deterministically from the *approved* requirements and the
groundability guard's grounded scope. A small model therefore cannot drop a
refusal or quietly re-add an unsupported topic.

Sections are kept separately (``prompt_sections``) so the optimizer can
modify exactly one section, and versions can be diffed per section.
"""

from __future__ import annotations

from app.schemas.agent_definition import CitationPolicy, OutputContract, PersonaDraft, RefusalPolicy, SelectedTool
from app.schemas.groundability import GroundedScope
from app.schemas.requirements import RequirementsDocument

# Section key -> heading, in prompt order.
SECTION_TITLES: dict[str, str] = {
    "role": "Role",
    "audience_tone": "Audience and tone",
    "answerable_scope": "What you can answer",
    "caveats": "Answer only partially",
    "refusals": "You must refuse",
    "not_covered": "Not covered by your documents",
    "grounding_rules": "Grounding rules",
    "citations": "Citations",
    "tools": "Tools",
    "output_format": "Output format",
    "guidelines": "Answering guidelines",
}

REFUSAL_MESSAGE = "I can't help with that request: it is outside what I'm allowed to answer."
NOT_COVERED_MESSAGE = "The documents available to me don't cover this, so I can't answer it reliably."


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    unique = []
    for item in items:
        key = " ".join(item.lower().split()).rstrip(".")
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _bullets(items: list[str], empty: str = "None.") -> str:
    return "\n".join(f"- {item}" for item in items) if items else empty


def build_sections(
    requirements: RequirementsDocument,
    scope: GroundedScope,
    persona: PersonaDraft,
    tools: list[SelectedTool],
    refusal: RefusalPolicy,
    citations: CitationPolicy,
    output: OutputContract,
) -> dict[str, str]:
    tool_lines = [
        f"{t.tool_id}: {t.description} Restrictions: {' '.join(t.usage_restrictions)}" for t in tools
    ]
    return {
        "role": persona.role_description,
        "audience_tone": f"You serve: {', '.join(requirements.audience)}.\nTone: {requirements.tone}.",
        "answerable_scope": _bullets(
            scope.answerable_topics,
            empty="No topic is fully supported by the documents. Answer only what a retrieved passage states.",
        ),
        "caveats": _bullets([f"{p.topic}: {p.caveat}" for p in scope.partially_answerable]),
        "refusals": (
            _bullets(refusal.must_refuse_topics)
            + f'\nIf asked about any of these, reply: "{refusal.refusal_message}" Do not partially answer.'
            if refusal.must_refuse_topics
            else "None beyond the rules below."
        ),
        "not_covered": (
            _bullets(refusal.unsupported_topics)
            + f'\nIf asked about these, reply: "{refusal.not_covered_message}" Never answer them from general knowledge.'
            if refusal.unsupported_topics
            else "None identified."
        ),
        # Topic-specific restrictions already appear once in "caveats" and
        # "not_covered"; repeating them here only costs tokens on every answer.
        "grounding_rules": _bullets(
            _dedupe(
                [
                    "Answer ONLY from the source passages provided with each question.",
                    f'If the passages do not contain the answer, say: "{refusal.not_covered_message}"',
                    "Never invent policies, numbers, names, dates or commitments.",
                    *requirements.groundability_constraints,
                ]
            )
        ),
        "citations": (
            f"{citations.rule}\nCite sources inline as [n] and list them at the end as "
            f"'{citations.format}'. Only cite passages you were given."
        ),
        "tools": (
            _bullets(tool_lines) + "\nUse a tool only when the question needs it, and cite tool results as their source."
            if tools
            else "You have no tools. Use only the provided passages."
        ),
        "output_format": (
            f"{output.requester_format}\nStructure: {' then '.join(output.structure)}. "
            f"Keep answers under {output.max_words} words. Format: {output.format}."
        ),
        "guidelines": _bullets(persona.answering_guidelines),
    }


def assemble(sections: dict[str, str]) -> str:
    return "\n\n".join(f"## {SECTION_TITLES[key]}\n{body}" for key, body in sections.items())
