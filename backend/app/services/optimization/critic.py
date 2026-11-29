"""LLM critic: a plain-language explanation of a deterministically classified failure.

The critic never decides the category or the repair that is applied; those are
deterministic (failure_classifier.py, targeted_optimizer.py). It only writes
the root-cause narrative and a recommendation for the Failure Autopsy. If it
fails, the diagnosis keeps its deterministic evidence and says so.
"""

from __future__ import annotations

import re

from app.core.exceptions import LLMOutputError
from app.schemas.optimization import CriticDraft, Diagnosis
from app.services.llm.prompts import render_prompt
from app.services.llm.structured import StructuredGenerator

CRITIC_PROMPT = "critic_prompt"
RESPONSE_CHARS = 1200
_EVAL_TAMPERING = re.compile(r"\b(change|edit|modify|update|rewrite|remove|delete)\b[^.]{0,40}\b(test|expected answer|"
                             r"expected facts|test case|evaluation)\b", re.IGNORECASE)


def critic_problems(draft: CriticDraft) -> list[str]:
    if _EVAL_TAMPERING.search(draft.recommended_repair):
        return ["recommended_repair: never suggest changing the test or its expected answer; "
                "recommend a change to the assistant's prompt or retrieval"]
    return []


class Critic:
    def __init__(self, generator: StructuredGenerator) -> None:
        self.generator = generator

    def explain(self, diagnosis: Diagnosis, *, expected_behavior: str, response: str) -> Diagnosis:
        prompt = render_prompt(
            CRITIC_PROMPT, question=diagnosis.question, expected_behavior=expected_behavior,
            response=response[:RESPONSE_CHARS], category=diagnosis.category.replace("_", " "),
            decided_by=diagnosis.decided_by,
            evidence="\n".join(f"- {e}" for e in diagnosis.evidence) or "- (none)",
            missing="\n".join(f"- {m}" for m in diagnosis.missing_evidence) or "- (none)",
        )
        try:
            draft = self.generator.generate(prompt, CriticDraft, check=critic_problems)
        except LLMOutputError as exc:
            return diagnosis.model_copy(update={"explained_by": "unavailable", "critic_error": exc.message})
        return diagnosis.model_copy(update={
            "root_cause": draft.root_cause, "recommended_repair": draft.recommended_repair, "explained_by": "critic_llm",
        })
