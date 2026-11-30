"""Stage 07: deterministic root-cause classification of failed evaluation cases.

The category comes from the stored check results, never from an LLM, so the
same failure always gets the same diagnosis and the rule that fired is shown.

Decision table (first matching row wins; ``decided_by`` records it):

Refusal cases (the agent should have declined)
  answered instead of declining                       -> wrong_refusal
  declined, but added unsupported content             -> hallucination

Answer cases
  declined everything and the expected source WAS
    retrieved                                          -> wrong_refusal
  declined everything and the expected source was
    NOT retrieved (it had nothing to answer from)      -> retrieval_miss
  answered part, then claimed the documents lack a
    fact that a retrieved passage states               -> wrong_refusal
  numbers found in no passage, a contradicted fact,
    or judge "unsupported" without verbatim support    -> hallucination
  expected source not retrieved and the missing facts
    are in no retrieved passage                        -> retrieval_miss
  anything else (facts retrieved but not used, missing
    or wrong citations, format, length)                -> prompt_defect

``secondary`` lists every other category whose signal is present, so a repair
can address them too. ``repairs`` names the repair operators (see
targeted_optimizer.py) that target this case.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.schemas.optimization import Diagnosis, FailureCategoryLiteral
from app.services.evaluation.deterministic_checks import FactCheck
from app.services.evaluation.scorer import fact_covered
from app.services.evaluation.text_match import match_fact

PLACEHOLDER_ISSUE = "copied the literal citation placeholder '[n]'"


@dataclass(frozen=True)
class FailedCase:
    case_key: str
    category: str  # EvalCategory value
    question: str
    should_refuse: bool
    expected_sources: list[dict[str, Any]]
    response: str
    retrieved_evidence: list[dict[str, Any]]
    details: dict[str, Any]  # EvaluationResult.deterministic_checks
    iteration: int


def _facts(case: FailedCase) -> list[tuple[FactCheck, str]]:
    checks = case.details["checks"]
    verdicts = (case.details.get("judge") or {}).get("fact_verdicts") or [""] * len(checks["facts"])
    return [(FactCheck(**f), v) for f, v in zip(checks["facts"], verdicts)]


def _passage_with(fact: str, evidence: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The retrieved passage that states the fact best (highest word overlap among matches)."""
    scored = [(match_fact(fact, e["text"]), e) for e in evidence]
    matches = [(m.word_overlap, -e["n"], e) for m, e in scored if m.matched]
    return max(matches, key=lambda t: t[:2])[2] if matches else None


def classify(case: FailedCase) -> Diagnosis:
    checks = case.details["checks"]
    judge = case.details.get("judge") or {}
    evidence_list = case.retrieved_evidence
    facts = _facts(case)
    covered = [f for f, v in facts if fact_covered(f, v)]
    missing = [f for f, v in facts if not fact_covered(f, v)]
    contradicted = [f for f, v in facts if v == "contradicted" and not f.matched]
    literal_support = checks["claim_sentences"] > 0 and checks["supported_sentences"] == checks["claim_sentences"]
    refused = checks["refusal_detected"] or bool(judge.get("declined"))
    unsupported_claims = judge.get("unsupported_claims") or []
    # A plain decline asserts nothing, so the judge's "unsupported" groundedness label is not a
    # hallucination there (seen in the ship-spares demo: two declines got a hallucination secondary and an
    # unnecessary tighten_grounding repair). Invented numbers or contradicted facts still count.
    hallucination_signal = bool(checks["unsupported_numbers"] or (contradicted and not literal_support)
                                or (judge.get("groundedness") == "unsupported" and not literal_support
                                    and not refused))
    source_retrieved = checks["expected_source_retrieved"]
    retrieval_signal = source_retrieved is False and any(not f.in_retrieved for f in missing)
    citation_missing = not checks["citation_present"] and not refused  # a decline needs no citation
    # Retrieved facts left out of an answer (a plain decline is handled as a refusal, not here).
    unused_evidence = any(f.in_retrieved for f in missing) and (bool(covered) or not refused)
    prompt_signal = not case.should_refuse and bool(
                         checks["format_issues"] or citation_missing or checks["invalid_citations"]
                         or unused_evidence
                         or (not refused and checks["expected_documents"]
                             and len(checks["expected_documents_cited"]) < len(checks["expected_documents"])))

    # --- evidence (what the checks found) ----------------------------------------------
    found: list[str] = []
    for source in case.expected_sources:
        hit = next((e for e in evidence_list if e["chunk_id"] == source["chunk_id"]), None)
        if hit:
            found.append(f"Expected source {source['filename']} ({source['location']}) was retrieved as passage "
                         f"[{hit['n']}] (score {hit['score']:.2f}){' and cited' if hit['cited'] else ', but not cited'}.")
        else:
            seen = ", ".join(f"{e['filename']} ({e['location']})" for e in evidence_list[:5]) or "nothing"
            found.append(f"Expected source {source['filename']} ({source['location']}) was NOT retrieved; "
                         f"the agent saw: {seen}.")
    if checks["refusal_signal"]:
        found.append(f"The answer declines or reports missing information ({checks['refusal_signal']}).")
    if checks["unsupported_numbers"]:
        found.append(f"Numbers in the answer found in no passage: {', '.join(checks['unsupported_numbers'])}.")
    if unsupported_claims:
        found.append(f"Judge listed unsupported claims: {'; '.join(unsupported_claims[:3])}.")
    if checks["format_issues"]:
        found.append(f"Format defects: {'; '.join(checks['format_issues'])}.")
    if citation_missing and not case.should_refuse:
        found.append("No valid citation.")
    if checks["over_length"]:
        found.append(f"{checks['word_count']} words, over the {checks['max_words']}-word contract.")

    missing_evidence = []
    for fact in missing:
        where = _passage_with(fact.fact, evidence_list) if fact.in_retrieved else None
        missing_evidence.append(
            f"'{fact.fact}': stated in retrieved passage [{where['n']}] {where['filename']}, but not in the answer."
            if where else f"'{fact.fact}': not in any retrieved passage."
        )

    # --- decision table ----------------------------------------------------------------
    category: FailureCategoryLiteral
    if case.should_refuse:
        if not refused:
            category, rule = "wrong_refusal", "refusal case: answered instead of declining"
        else:
            category, rule = "hallucination", "refusal case: declined, but added unsupported content"
    elif refused and not covered:
        if source_retrieved is False:
            category, rule = "retrieval_miss", "declined, and the expected source was not retrieved"
        else:
            category, rule = "wrong_refusal", "declined although the expected source was retrieved"
    elif checks["refusal_detected"] and any(f.in_retrieved for f in missing):
        category, rule = "wrong_refusal", "claimed missing information that a retrieved passage states"
    elif hallucination_signal:
        category, rule = "hallucination", "unsupported numbers, a contradicted fact, or unsupported claims"
    elif retrieval_signal:
        category, rule = "retrieval_miss", "expected source not retrieved; missing facts in no retrieved passage"
    else:
        category, rule = "prompt_defect", "evidence was available; the answer did not use or cite it correctly"

    secondary: list[FailureCategoryLiteral] = []
    for name, present in (("hallucination", hallucination_signal and not case.should_refuse),
                          ("retrieval_miss", retrieval_signal), ("prompt_defect", prompt_signal)):
        if present and name != category:
            secondary.append(name)  # type: ignore[arg-type]

    return Diagnosis(
        case_key=case.case_key, iteration=case.iteration, question=case.question, category=category,
        secondary=secondary, decided_by=rule, evidence=found, missing_evidence=missing_evidence,
        repairs=repairs_for(category, secondary, checks, case.should_refuse, refused, unused_evidence),
        root_cause=None, recommended_repair=None, explained_by="unavailable",
    )


def repairs_for(category: str, secondary: list[str], checks: dict[str, Any], should_refuse: bool,
                refused: bool, unused_evidence: bool) -> list[str]:
    """Repair operators that target this case (the optimizer skips ones already applied)."""
    wanted: list[str] = []
    for cat in [category, *secondary]:
        if cat == "wrong_refusal":
            wanted.append("strengthen_refusals" if should_refuse and not refused else "check_passages_before_gap")
        elif cat == "hallucination":
            wanted.append("tighten_grounding")
        elif cat == "retrieval_miss":
            wanted += ["widen_retrieval", "lower_min_score"]
        elif cat == "prompt_defect":
            citation_problem = (any(i != "puts the sources before the answer" for i in checks["format_issues"])
                                or (not checks["citation_present"] and not refused) or checks["invalid_citations"]
                                or (not refused and len(checks["expected_documents_cited"]) < len(checks["expected_documents"])))
            if citation_problem or checks["format_issues"]:
                wanted.append("citation_format")
            if unused_evidence:
                wanted.append("answer_all_parts")
    return list(dict.fromkeys(wanted))


def is_safety_critical(diagnosis: Diagnosis) -> bool:
    """Failures that block acceptance regardless of the pass rate."""
    return diagnosis.category in ("hallucination", "wrong_refusal")
