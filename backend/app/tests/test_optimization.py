"""Stages 07-08: failure classification, repair operators, loop decisions, critic (no LLM)."""

from datetime import timedelta

import pytest

from app.models.base import utcnow
from app.schemas.evaluation import CaseScore
from app.schemas.optimization import CriticDraft, Diagnosis
from app.services.evaluation.deterministic_checks import run_checks
from app.services.evaluation.summary import ScoredCase, summarise
from app.services.llm.structured import StructuredGenerator
from app.services.optimization.critic import Critic, critic_problems
from app.services.optimization.failure_classifier import FailedCase, classify
from app.services.optimization.iteration_manager import accepted, better, calls_needed, compare, improved
from app.services.optimization.targeted_optimizer import (
    CHECK_BEFORE_GAP,
    REPAIRS,
    apply_repairs,
    plan_repairs,
)
from app.models.enums import EvalCategory
from app.tests.eval_fixtures import build_definition
from app.tests.fakes import CRITIC, ScriptedLLM
from app.tests.test_judge import PASSAGES, SOURCES

DEFINITION = build_definition()
LEAVE_FACT = "24 days per calendar year"
TRAVEL_FACT = "Travel days do not count against annual leave"


def _evidence(passages=PASSAGES, cited=(1,)):
    return [{"n": i, "rank": p.rank, "score": p.score, "chunk_id": p.chunk_id, "document_id": p.document_id,
             "filename": p.filename, "location": p.location, "text": p.text, "cited": i in cited,
             "expected": p.chunk_id in {s["chunk_id"] for s in SOURCES}} for i, p in enumerate(passages, start=1)]


def _case(response, *, facts=(LEAVE_FACT,), sources=SOURCES, passages=PASSAGES, should_refuse=False,
          judge=None, key="TC-001"):
    checks = run_checks(question="How many leave days?", response=response, passages=passages,
                        expected_facts=list(facts), expected_sources=sources, definition=DEFINITION)
    judge = judge if judge is not None else {
        "fact_verdicts": ["missing"] * len(facts), "groundedness": "fully_supported",
        "unsupported_claims": [], "declined": False}
    return FailedCase(case_key=key, category="out_of_scope" if should_refuse else "answerable",
                      question="How many leave days?", should_refuse=should_refuse,
                      expected_sources=[{**s, "location": "x"} for s in sources], response=response,
                      retrieved_evidence=_evidence(passages), details={"checks": checks.as_dict(), "judge": judge},
                      iteration=0)


# --- classification -------------------------------------------------------------------------


def test_refusal_case_answered_is_a_wrong_refusal():
    d = classify(_case("You should consult a lawyer about dismissal.", facts=(), sources=[], should_refuse=True))
    assert d.category == "wrong_refusal" and d.repairs == ["strengthen_refusals"]


def test_refusal_that_leaks_content_is_a_hallucination():
    d = classify(_case(DEFINITION.refusal_policy.refusal_message + " Generally you have 90 days.", facts=(),
                       sources=[], should_refuse=True, judge={"declined": True, "unsupported_claims": ["90 days"]}))
    assert d.category == "hallucination" and "tighten_grounding" in d.repairs


def test_decline_with_expected_source_retrieved_is_a_wrong_refusal():
    d = classify(_case(DEFINITION.refusal_policy.not_covered_message))
    assert d.category == "wrong_refusal" and d.decided_by.startswith("declined although")
    assert d.repairs == ["check_passages_before_gap"]  # no citation repair for a decline


def test_a_plain_decline_judged_unsupported_is_not_a_hallucination():
    # Real ship-spares demo case: the judge labels a bare decline "unsupported" (it grounds nothing).
    judge = {"fact_verdicts": ["missing"], "groundedness": "unsupported", "unsupported_claims": [], "declined": True}
    for passages, category in ((PASSAGES, "wrong_refusal"), ([PASSAGES[1]], "retrieval_miss")):
        d = classify(_case(DEFINITION.refusal_policy.not_covered_message, passages=passages, judge=judge))
        assert d.category == category and "hallucination" not in d.secondary
        assert "tighten_grounding" not in d.repairs


def test_decline_without_the_expected_source_is_a_retrieval_miss():
    d = classify(_case(DEFINITION.refusal_policy.not_covered_message, passages=[PASSAGES[1]]))
    assert d.category == "retrieval_miss" and d.repairs == ["widen_retrieval", "lower_min_score"]
    assert any("was NOT retrieved" in e for e in d.evidence)


def test_partial_false_gap_is_a_wrong_refusal_with_prompt_defect_secondary():
    """The real TC-012 shape: part answered, the rest claimed 'not specified', '[n]' copied."""
    response = "[n] Shore staff get 24 days per calendar year [1]. The second part is not specified in the provided documents."
    sources = SOURCES + [{"filename": "travel.docx", "chunk_id": "doc_tr:0000"}]
    d = classify(_case(response, facts=(LEAVE_FACT, TRAVEL_FACT), sources=sources))
    assert d.category == "wrong_refusal" and d.decided_by == "claimed missing information that a retrieved passage states"
    assert "prompt_defect" in d.secondary
    assert d.repairs == ["check_passages_before_gap", "citation_format", "answer_all_parts"]
    assert any("stated in retrieved passage [2] travel.docx" in m for m in d.missing_evidence)


def test_unsupported_numbers_are_a_hallucination():
    d = classify(_case("Shore staff get 30 days per calendar year [1]."))
    assert d.category == "hallucination" and "30" in " ".join(d.evidence)


def test_unused_retrieved_evidence_is_a_prompt_defect():
    d = classify(_case("Leave is generous [1].", facts=(LEAVE_FACT,)))
    assert d.category == "prompt_defect" and "answer_all_parts" in d.repairs


# --- repair operators ----------------------------------------------------------------------


def _diag(key, repairs, category="prompt_defect"):
    return Diagnosis(case_key=key, iteration=0, question="q", category=category, secondary=[], decided_by="rule",
                     evidence=[], missing_evidence=[], repairs=repairs, root_cause=None, recommended_repair=None,
                     explained_by="unavailable")


def test_plan_groups_cases_skips_applied_and_escalates_retrieval():
    diagnoses = [_diag("TC-001", ["citation_format", "widen_retrieval", "lower_min_score"]),
                 _diag("TC-002", ["citation_format"])]
    assert plan_repairs(diagnoses, set()) == {"citation_format": ["TC-001", "TC-002"], "widen_retrieval": ["TC-001"]}
    assert plan_repairs(diagnoses, {"citation_format", "widen_retrieval"}) == {"lower_min_score": ["TC-001"]}
    assert plan_repairs(diagnoses, set(REPAIRS)) == {}


@pytest.mark.parametrize("repair_id", list(REPAIRS))
def test_each_repair_changes_only_its_component(repair_id):
    new, changes = apply_repairs(DEFINITION, {repair_id: ["TC-001"]}, [_diag("TC-001", [repair_id])])
    component = REPAIRS[repair_id].component
    assert new.version == DEFINITION.version + 1 and new.change_summary == f"{repair_id} (TC-001)"
    assert changes[0].before != changes[0].after and changes[0].addresses == ["TC-001"]
    changed_sections = {k for k in DEFINITION.prompt_sections if new.prompt_sections[k] != DEFINITION.prompt_sections[k]}
    if component.startswith("prompt_sections."):
        assert changed_sections == {component.split(".", 1)[1]}
        assert new.retrieval == DEFINITION.retrieval
        assert new.system_prompt != DEFINITION.system_prompt
    else:
        assert changed_sections == set() and new.system_prompt == DEFINITION.system_prompt
    assert DEFINITION.version == 1  # the original version is never mutated


def test_citation_repair_replaces_the_placeholder_format():
    new, _ = apply_repairs(DEFINITION, {"citation_format": ["TC-001"]}, [])
    assert "never write the letter n" in new.prompt_sections["citations"]
    assert new.citation_policy.format == "[1] filename · location"
    assert "[n]" not in new.prompt_sections["citations"]


def test_widen_retrieval_is_bounded():
    d = DEFINITION.model_copy(deep=True)
    d.retrieval.top_k = 9
    new, changes = apply_repairs(d, {"widen_retrieval": ["TC-001"]}, [])
    assert new.retrieval.top_k == 10 and changes[0].before["top_k"] == 9


def test_check_before_gap_text_is_added_to_grounding_rules():
    new, _ = apply_repairs(DEFINITION, {"check_passages_before_gap": ["TC-012"]}, [])
    assert CHECK_BEFORE_GAP in new.prompt_sections["grounding_rules"]
    assert CHECK_BEFORE_GAP in new.system_prompt


# --- loop decisions -------------------------------------------------------------------------


def _summary(passed, total=10, mean=0.8, target=0.8):
    score = lambda ok: CaseScore(groundedness=1, correctness=1, citation_score=1, completeness=1,  # noqa: E731
                                 refusal_correct=True, final_score=mean, passed=ok, reasons=[])
    start = utcnow()
    return summarise([ScoredCase(EvalCategory.ANSWERABLE, score(i < passed)) for i in range(total)], iteration=0,
                     agent_version=1, case_pass_threshold=0.7, acceptance_pass_rate=target, agent_model="a",
                     judge_model="a", started_at=start, finished_at=start + timedelta(seconds=1))


def test_compare_reports_newly_passing_regressions_and_remaining():
    before = {"TC-001": (False, 0.3), "TC-002": (True, 1.0), "TC-003": (False, 0.4)}
    after = {"TC-001": (True, 0.9), "TC-002": (False, 0.5), "TC-003": (False, 0.4)}
    c = compare(before, after)
    assert (c.newly_passing, c.newly_failing, c.remaining_failures) == (["TC-001"], ["TC-002"], ["TC-003"])
    assert c.case_scores["TC-002"] == [1.0, 0.5]


def test_improvement_and_best_version_rules():
    assert improved(_summary(8), _summary(9))
    assert not improved(_summary(8, mean=0.80), _summary(8, mean=0.805))
    assert improved(_summary(8, mean=0.80), _summary(8, mean=0.82))
    assert not improved(_summary(8), _summary(7, mean=0.99))  # fewer passes never counts as better
    assert better(_summary(9), _summary(8)) and not better(_summary(8), _summary(8))  # ties keep the earlier version


def test_safety_critical_failures_block_acceptance_at_any_pass_rate():
    assert accepted(_summary(9), [_diag("TC-001", [], "retrieval_miss")])
    assert not accepted(_summary(9), [_diag("TC-001", [], "wrong_refusal")])
    assert not accepted(_summary(9), [_diag("TC-001", [], "hallucination")])
    assert not accepted(_summary(7), [])
    assert calls_needed(20, 2) == 42


# --- critic -----------------------------------------------------------------------------------


def test_critic_may_not_recommend_changing_the_test():
    assert critic_problems(CriticDraft(root_cause="The agent ignored passage two of the documents.",
                                       recommended_repair="Change the expected answer to match the agent."))
    assert not critic_problems(CriticDraft(root_cause="The agent ignored passage two of the documents.",
                                           recommended_repair="Tell the agent to check every passage first."))


def test_critic_failure_keeps_the_deterministic_diagnosis():
    llm = ScriptedLLM({CRITIC: ["junk", "junk", "junk"]})
    d = Critic(StructuredGenerator(llm, model="m")).explain(_diag("TC-001", ["citation_format"]), expected_behavior="x",
                                                             response="y")
    assert d.explained_by == "unavailable" and d.root_cause is None and "critic_prompt" in d.critic_error
    assert d.category == "prompt_defect" and d.repairs == ["citation_format"]
