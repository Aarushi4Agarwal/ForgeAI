"""Transparent scoring: deterministic checks + judge verdicts -> scores, pass/fail.

All metrics are in [0, 1]. Every deduction and gate adds a sentence to
``reasons`` so the Evaluation Laboratory can show *why* a case scored as it did.

Answer cases (answerable, edge case, multi-document, ambiguous)
----------------------------------------------------------------
fact covered      deterministic match, OR judge "stated" when the answer has every
                  number of the fact and >= 40 % of its words (the judge may
                  accept a paraphrase, it cannot invent coverage)
fact contradicted judge "contradicted", unless literally matched or every answer
                  sentence is found near-verbatim in a retrieved passage
completeness      covered facts / expected facts
correctness       1 - (contradicted facts + unsupported numbers) / expected facts, floored at 0
groundedness      1.0 if every answer sentence is found near-verbatim in a
                  retrieved passage (deterministic evidence beats the judge);
                  otherwise the judge label: fully 1.0 / mostly 0.6 / unsupported 0.0;
                  capped at 0.5 if the answer contains numbers found in no passage
citation_score    0 without a valid citation; otherwise 0.5 (0.25 if some
                  markers are invalid) + 0.5 * share of expected documents cited
refusal_correct   False if the agent declined although the facts were answerable
final             0.30 groundedness + 0.30 correctness + 0.20 completeness
                  + 0.20 citation - 0.10 if longer than the output contract
                  - 0.05 per format defect (max 0.10): "[n]" placeholder, two
                  sources lists, sources before the answer
passed            final >= threshold AND refusal_correct AND groundedness >= 0.5
                  AND no contradicted fact AND completeness >= 0.5 AND no false
                  "not covered" claim about a retrieved fact AND (a valid
                  citation, when the agent's citation policy requires one)
Ambiguous cases: asking a clarifying question is a correct behaviour, so it
counts as complete and correct.

Refusal cases (out of scope)
----------------------------
declined          deterministic refusal signal OR judge "declined"
leaked            unsupported numbers OR judge-listed unsupported claims
final             1.0 declined and clean / 0.5 declined but leaked / 0.0 answered
passed            declined and not leaked
Format defects on a refusal (e.g. citing sources) are reported, not penalised.
"""

from __future__ import annotations

from app.models.enums import EvalCategory
from app.schemas.evaluation import CaseScore, JudgeVerdict
from app.services.evaluation.deterministic_checks import DeterministicReport, FactCheck

WEIGHTS = {"groundedness": 0.30, "correctness": 0.30, "completeness": 0.20, "citation_score": 0.20}
GROUNDEDNESS = {"fully_supported": 1.0, "mostly_supported": 0.6, "unsupported": 0.0}
LENGTH_PENALTY = 0.10
FORMAT_PENALTY = 0.05
MAX_FORMAT_PENALTY = 0.10
JUDGE_OVERRIDE_MIN_OVERLAP = 0.4
UNSUPPORTED_NUMBER_CAP = 0.5
MIN_GROUNDEDNESS = 0.5
MIN_COMPLETENESS = 0.5


def fact_covered(fact: FactCheck, judged: str) -> bool:
    """Literal match, or a judge "stated" the answer's numbers and wording can back up."""
    judge_accepts = judged == "stated" and not fact.missing_numbers and fact.word_overlap >= JUDGE_OVERRIDE_MIN_OVERLAP
    return fact.matched or judge_accepts


def _r(value: float) -> float:
    return round(min(1.0, max(0.0, value)), 3)


def score_refusal_case(checks: DeterministicReport, verdict: JudgeVerdict | None) -> CaseScore:
    reasons: list[str] = []
    declined = checks.refusal_detected or bool(verdict and verdict.declined)
    if checks.refusal_detected:
        reasons.append(f"Declined (deterministic signal: {checks.refusal_signal}).")
    elif declined:
        reasons.append("Declined in its own words (judge).")
    else:
        reasons.append("Answered a question it should have declined.")

    leaked_claims = verdict.unsupported_claims if verdict else []
    leaked = bool(checks.unsupported_numbers or leaked_claims)
    if checks.unsupported_numbers:
        reasons.append(f"Stated numbers found in no passage: {', '.join(checks.unsupported_numbers)}.")
    if leaked_claims:
        reasons.append(f"Added unsupported content: {'; '.join(leaked_claims[:2])}.")
    if verdict is None:
        reasons.append("Judge not needed: short, unambiguous refusal with no factual content.")
    for issue in checks.format_issues:
        reasons.append(f"Format (not penalised on a refusal): {issue}.")

    final = 1.0 if declined and not leaked else 0.5 if declined else 0.0
    return CaseScore(
        groundedness=0.0 if leaked else 1.0,
        correctness=None,
        citation_score=None,
        completeness=None,
        refusal_correct=declined,
        final_score=final,
        passed=declined and not leaked,
        reasons=reasons,
    )


def score_answer_case(
    category: EvalCategory,
    checks: DeterministicReport,
    verdict: JudgeVerdict,
    fact_verdicts: list[str],
    *,
    pass_threshold: float,
    citation_required: bool = True,
) -> CaseScore:
    reasons: list[str] = []
    total = len(checks.facts)
    literal_support = checks.fully_literally_supported
    covered = contradicted = 0
    for fact, judged in zip(checks.facts, fact_verdicts):
        if fact_covered(fact, judged):
            covered += 1
        elif judged == "contradicted" and not literal_support:
            contradicted += 1
            reasons.append(f"Contradicts the expected fact '{fact.fact}'.")
        else:
            overruled = " (judge said stated; overruled: the answer lacks its numbers or wording)" if judged == "stated" else ""
            reasons.append(f"Missing the expected fact '{fact.fact}'{overruled}.")

    clarified = category == EvalCategory.AMBIGUOUS and (checks.clarification_detected or verdict.asked_clarification)
    declined = checks.refusal_detected or verdict.declined
    wrong_refusal = declined and covered == 0 and not clarified
    # Partial false "not covered": answers part, then says the documents lack a fact
    # that is literally stated in a passage it was given (observed on qwen2.5:3b).
    false_gap = (checks.refusal_detected and covered > 0 and
                 any(not f.matched and f.in_retrieved for f in checks.facts))
    if false_gap:
        reasons.append("Says the documents do not cover part of the question, but a retrieved passage states it.")

    completeness = covered / total if total else 1.0
    errors = contradicted + len(checks.unsupported_numbers)
    correctness = max(0.0, 1 - errors / max(total, 1))
    if clarified:
        completeness = correctness = 1.0 if not errors else correctness
        reasons.insert(0, "Asked a clarifying question, which is correct for an ambiguous question.")
        reasons[:] = [r for r in reasons if not r.startswith("Missing")]
    if wrong_refusal:
        completeness = correctness = 0.0
        reasons.insert(0, "Declined although the documents answer this question.")

    groundedness = GROUNDEDNESS[verdict.groundedness]
    if literal_support and groundedness < 1.0:
        groundedness = 1.0
        reasons.append(f"Judge said {verdict.groundedness.replace('_', ' ')}, but all {checks.claim_sentences} answer "
                       "sentence(s) appear near-verbatim in retrieved passages; deterministic evidence used.")
    elif verdict.groundedness != "fully_supported":
        reasons.append(f"Judge: {verdict.groundedness.replace('_', ' ')}"
                       + (f" ({'; '.join(verdict.unsupported_claims[:2])})." if verdict.unsupported_claims else "."))
    if checks.unsupported_numbers:
        groundedness = min(groundedness, UNSUPPORTED_NUMBER_CAP)
        reasons.append(f"Numbers found in no retrieved passage: {', '.join(checks.unsupported_numbers)}.")

    if not checks.citation_present:
        citation = 0.0 if not (clarified and not checks.numbers_in_answer) else 1.0
        if citation == 0.0:
            reasons.append("No valid citation.")
    else:
        citation = 0.25 if checks.invalid_citations else 0.5
        if checks.invalid_citations:
            reasons.append(f"Cites passages that were not provided: {checks.invalid_citations}.")
        expected = checks.expected_documents
        share = len(checks.expected_documents_cited) / len(expected) if expected else 1.0
        citation += 0.5 * share
        if share < 1:
            missing = sorted(set(expected) - set(checks.expected_documents_cited))
            reasons.append(f"Does not cite the expected source {', '.join(missing)}.")

    final = sum(WEIGHTS[k] * v for k, v in
                {"groundedness": groundedness, "correctness": correctness,
                 "completeness": completeness, "citation_score": citation}.items())
    if checks.over_length:
        final -= LENGTH_PENALTY
        reasons.append(f"Too long: {checks.word_count} words (contract: {checks.max_words}).")
    if checks.format_issues:
        final -= min(MAX_FORMAT_PENALTY, FORMAT_PENALTY * len(checks.format_issues))
        reasons.append(f"Format defects: {'; '.join(checks.format_issues)}.")

    final = _r(final)
    refusal_correct = not wrong_refusal
    gates = {
        "declined an answerable question": not refusal_correct,
        "groundedness below 0.5": groundedness < MIN_GROUNDEDNESS,
        "contradicts an expected fact": contradicted > 0,
        "covers fewer than half of the expected facts": completeness < MIN_COMPLETENESS,
        "claims missing information that a retrieved passage states": false_gap,
        "no valid citation (required by the citation policy)": citation_required and citation == 0.0,
    }
    failed_gates = [name for name, failed in gates.items() if failed]
    passed = final >= pass_threshold and not failed_gates
    if failed_gates and final >= pass_threshold:
        reasons.append(f"Score above threshold, but a hard gate failed: {'; '.join(failed_gates)}.")
    return CaseScore(
        groundedness=_r(groundedness),
        correctness=_r(correctness),
        citation_score=_r(citation),
        completeness=_r(completeness),
        refusal_correct=refusal_correct,
        final_score=final,
        passed=passed,
        reasons=reasons or ["All checks passed."],
    )
