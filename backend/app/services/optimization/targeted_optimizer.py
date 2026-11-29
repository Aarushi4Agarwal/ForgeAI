"""Stage 08: targeted, deterministic repairs to one agent component at a time.

Each repair operator belongs to one failure category and edits exactly one
component of the AgentDefinition: a named prompt section, or the retrieval
configuration. Operators are code, not LLM output:

* every change is reproducible and fully described in the change log
  (what, why, which cases, before -> after);
* an operator cannot rewrite unrelated sections, regenerate the agent, or
  touch the evaluation cases. Expected answers are never edited.

Each operator is applied at most once per run; the result is a new, immutable
agent version (``version + 1``).

| repair id                  | category       | component                      |
|----------------------------|----------------|--------------------------------|
| citation_format            | prompt_defect  | prompt_sections.citations      |
| answer_all_parts           | prompt_defect  | prompt_sections.output_format  |
| check_passages_before_gap  | wrong_refusal  | prompt_sections.grounding_rules|
| strengthen_refusals        | wrong_refusal  | prompt_sections.refusals       |
| tighten_grounding          | hallucination  | prompt_sections.grounding_rules|
| widen_retrieval            | retrieval_miss | retrieval.top_k (+ max_per_document) |
| lower_min_score            | retrieval_miss | retrieval.min_score            |
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.models.base import utcnow
from app.schemas.agent_definition import AgentDefinition
from app.schemas.optimization import Change, Diagnosis, FailureCategoryLiteral
from app.services.generation.prompt_generator import assemble

MAX_TOP_K = 10
TOP_K_STEP = 3
MIN_SCORE_STEP = 0.05
MIN_SCORE_FLOOR = 0.1

CITATION_RULES = (
    "Cite each fact inline with the number of the passage it comes from, e.g. [1] or [2]. "
    "Write the actual number; never write the letter n in brackets.\n"
    "Give the answer first. Then add ONE 'Sources:' list with each cited passage once, as '[1] filename · location'.\n"
    "If you decline or the passages do not answer the question, do not list sources. "
    "Only cite passages you were given."
)
ANSWER_ALL_PARTS = ("If the question has several parts, answer every part. Read all passages before answering: "
                    "the answer to a second part is often in a different passage.")
CHECK_BEFORE_GAP = ("Before saying the documents do not cover something, check every passage provided. "
                    "If any passage states it, answer from that passage and cite it.")
TIGHTEN_GROUNDING = ("Use numbers, names and dates exactly as written in the passages; never estimate, round or add "
                     "details. If the passages answer only part of the question, say which part is not covered.")
STRENGTHEN_REFUSALS = ("These topics must be refused even when a passage seems related to them. "
                       "Do not give partial answers, general advice or examples on them.")


@dataclass(frozen=True)
class Repair:
    repair_id: str
    category: FailureCategoryLiteral
    component: str
    description: str
    apply: Callable[[AgentDefinition], tuple[object, object]]  # mutates a copy, returns (before, after)


def _append_section(key: str, text: str) -> Callable[[AgentDefinition], tuple[object, object]]:
    def apply(d: AgentDefinition) -> tuple[object, object]:
        before = d.prompt_sections[key]
        d.prompt_sections[key] = f"{before}\n{text}"
        return before, d.prompt_sections[key]
    return apply


def _citation_format(d: AgentDefinition) -> tuple[object, object]:
    before = d.prompt_sections["citations"]
    d.prompt_sections["citations"] = f"{d.citation_policy.rule}\n{CITATION_RULES}"
    d.citation_policy.format = "[1] filename · location"
    return before, d.prompt_sections["citations"]


def _widen_retrieval(d: AgentDefinition) -> tuple[object, object]:
    before = d.retrieval.model_dump()
    d.retrieval.top_k = min(MAX_TOP_K, d.retrieval.top_k + TOP_K_STEP)
    if len(d.knowledge_base.documents) > 1 and d.retrieval.max_per_document is None:
        d.retrieval.max_per_document = max(2, d.retrieval.top_k // 2)  # room for every document
    return before, d.retrieval.model_dump()


def _lower_min_score(d: AgentDefinition) -> tuple[object, object]:
    before = d.retrieval.min_score
    d.retrieval.min_score = round(max(MIN_SCORE_FLOOR, d.retrieval.min_score - MIN_SCORE_STEP), 3)
    return before, d.retrieval.min_score


REPAIRS: dict[str, Repair] = {
    r.repair_id: r for r in [
        Repair("citation_format", "prompt_defect", "prompt_sections.citations",
               "Rewrite the citation instructions with a concrete numbered example and one sources list.", _citation_format),
        Repair("answer_all_parts", "prompt_defect", "prompt_sections.output_format",
               "Require answering every part of a multi-part question from all passages.",
               _append_section("output_format", ANSWER_ALL_PARTS)),
        Repair("check_passages_before_gap", "wrong_refusal", "prompt_sections.grounding_rules",
               "Require checking every passage before claiming information is missing.",
               _append_section("grounding_rules", f"- {CHECK_BEFORE_GAP}")),
        Repair("strengthen_refusals", "wrong_refusal", "prompt_sections.refusals",
               "Make the refusal list binding even when related passages are retrieved.",
               _append_section("refusals", STRENGTHEN_REFUSALS)),
        Repair("tighten_grounding", "hallucination", "prompt_sections.grounding_rules",
               "Forbid estimated or added numbers and require stating which part is not covered.",
               _append_section("grounding_rules", f"- {TIGHTEN_GROUNDING}")),
        Repair("widen_retrieval", "retrieval_miss", "retrieval.top_k",
               f"Retrieve more passages (top_k + {TOP_K_STEP}, max {MAX_TOP_K}) with a per-document cap for diversity.",
               _widen_retrieval),
        Repair("lower_min_score", "retrieval_miss", "retrieval.min_score",
               f"Lower the similarity floor by {MIN_SCORE_STEP} (not below {MIN_SCORE_FLOOR}).", _lower_min_score),
    ]
}


def plan_repairs(diagnoses: list[Diagnosis], already_applied: set[str]) -> dict[str, list[str]]:
    """repair id -> case keys it addresses, for repairs not applied before.

    Retrieval repairs escalate: lower_min_score only after widen_retrieval was tried.
    """
    plan: dict[str, list[str]] = {}
    for diagnosis in diagnoses:
        for repair_id in diagnosis.repairs:
            if repair_id in already_applied:
                continue
            if repair_id == "lower_min_score" and "widen_retrieval" not in already_applied:
                continue
            plan.setdefault(repair_id, []).append(diagnosis.case_key)
    return {rid: plan[rid] for rid in REPAIRS if rid in plan}  # stable, documented order


def apply_repairs(definition: AgentDefinition, plan: dict[str, list[str]],
                  diagnoses: list[Diagnosis]) -> tuple[AgentDefinition, list[Change]]:
    """Return version + 1 with the planned repairs applied, and the change log entries."""
    new = definition.model_copy(deep=True)
    by_case = {d.case_key: d for d in diagnoses}
    changes: list[Change] = []
    for repair_id, case_keys in plan.items():
        repair = REPAIRS[repair_id]
        before, after = repair.apply(new)
        reasons = sorted({f"{k}: {by_case[k].decided_by}" for k in case_keys if k in by_case})
        changes.append(Change(
            repair_id=repair_id, category=repair.category, component=repair.component,
            description=repair.description,
            reason=f"{repair.category.replace('_', ' ')} in {', '.join(case_keys)} ({'; '.join(reasons)})",
            before=before, after=after, addresses=case_keys,
        ))
    new.system_prompt = assemble(new.prompt_sections)
    new.version = definition.version + 1
    new.created_at = utcnow()
    new.change_summary = "; ".join(f"{c.repair_id} ({', '.join(c.addresses)})" for c in changes)
    return AgentDefinition.model_validate(new.model_dump()), changes
