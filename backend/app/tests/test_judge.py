"""Stage 06: agent executor, deterministic checks, judge bias controls, scoring rules (no LLM)."""

from datetime import timedelta

import pytest

from app.core.exceptions import LLMOutputError, ValidationFailedError
from app.models.base import utcnow
from app.models.enums import EvalCategory
from app.schemas.evaluation import CaseScore, JudgeVerdict
from app.schemas.retrieval import RetrievalConfig, RetrievedChunk
from app.services.evaluation.deterministic_checks import (
    citation_markers,
    detect_refusal,
    is_clean_refusal,
    run_checks,
    split_sources,
)
from app.services.evaluation.judge import Judge, JudgeInput, anonymise
from app.services.evaluation.scorer import score_answer_case, score_refusal_case
from app.services.evaluation.summary import ScoredCase, summarise
from app.services.llm.structured import StructuredGenerator
from app.schemas.agent_definition import KnowledgeBaseDocumentRef
from app.services.runtime.agent_loader import verify_knowledge_base
from app.tests.eval_fixtures import build_definition, build_kb, executor_for
from app.tests.fakes import AGENT_RUNTIME, JUDGE, ScriptedLLM

DEFINITION = build_definition()


def _chunk(n, text, filename="hr_policy.docx", chunk_id=None):
    return RetrievedChunk(rank=n, score=0.6, chunk_id=chunk_id or f"doc:{n:04d}", document_id="doc", filename=filename,
                          location=f"section {n}", kind="section", page=None, section=None, row_start=None,
                          row_end=None, text=text)


PASSAGES = [
    _chunk(1, "Annual leave entitlement is 24 days per calendar year for shore staff.", chunk_id="doc_hr:0000"),
    _chunk(2, "Travel days do not count against annual leave.", filename="travel.docx", chunk_id="doc_tr:0000"),
]
SOURCES = [{"filename": "hr_policy.docx", "chunk_id": "doc_hr:0000"}]


def _checks(response, facts=("24 days per calendar year",), sources=SOURCES, passages=PASSAGES,
            question="How many leave days do shore staff get?"):
    return run_checks(question=question, response=response, passages=passages, expected_facts=list(facts),
                      expected_sources=sources, definition=DEFINITION)


# --- agent executor ---------------------------------------------------------------------


def test_executor_uses_the_definition_prompt_retrieval_config_and_numbered_passages():
    kb, embedder = build_kb()
    definition = build_definition(RetrievalConfig(top_k=2, min_score=0.0))
    llm = ScriptedLLM({AGENT_RUNTIME: ["Shore staff get 24 days per calendar year [1].\n\nSources:\n[1] hr_policy.docx"]})
    answer = executor_for(definition, kb, embedder, StructuredGenerator(llm, model="qwen2.5:3b"),
                          max_answer_tokens=123).answer("How many annual leave days?")
    assert len(answer.passages) == 2  # top_k from the definition
    call = llm.calls[0]
    assert call["messages"][0].content == definition.system_prompt
    assert "[1] hr_policy.docx · " in call["messages"][1].content
    assert "QUESTION: How many annual leave days?" in call["messages"][1].content
    assert call["options"]["num_predict"] == 123 and call["json_schema"] is None
    # the model's sources list is replaced by the canonical one
    assert answer.response.endswith(f"Sources:\n[1] {answer.passages[0].filename} · {answer.passages[0].location}")


def test_executor_declines_without_the_model_when_nothing_was_retrieved_and_rejects_empty_answers():
    kb, embedder = build_kb()
    llm = ScriptedLLM({AGENT_RUNTIME: [""]})
    nothing = executor_for(build_definition(RetrievalConfig(top_k=2, min_score=0.99)), kb, embedder,
                           StructuredGenerator(llm, model="m"), max_answer_tokens=50)
    answer = nothing.answer("What is the pension rate?")
    assert answer.passages == [] and llm.calls == []
    assert answer.response == DEFINITION.refusal_policy.not_covered_message
    assert answer.trace.guard.rule == "no_evidence"

    some = executor_for(build_definition(), kb, embedder, StructuredGenerator(llm, model="m"), max_answer_tokens=50)
    with pytest.raises(LLMOutputError, match="empty"):
        some.answer("How many annual leave days?")


def test_runtime_refuses_a_mismatched_knowledge_base():
    kb, _ = build_kb()
    definition = build_definition()
    definition.knowledge_base.knowledge_base_id = "kb_other"
    definition.knowledge_base.documents = []
    with pytest.raises(ValidationFailedError, match="does not contain exactly"):
        definition.knowledge_base.documents = [KnowledgeBaseDocumentRef(document_id="doc_x", filename="x.txt",
                                                                        sha256="0" * 64, file_type="txt")]
        verify_knowledge_base(definition, kb)


# --- deterministic checks --------------------------------------------------------------


def test_citation_markers_and_sources_section():
    assert citation_markers("A [1]. B [2, 3]. C [1;4].") == [1, 2, 3, 4]
    body, sources = split_sources("Answer [1].\n\n**Sources:**\n[1] hr_policy.docx · section 1")
    assert body == "Answer [1]." and sources.startswith("**Sources:**")
    body, sources = split_sources("Answer [1].\n\n[1] hr_policy.docx · section 1")  # list without a heading
    assert body == "Answer [1]." and "[1] hr_policy" in sources


def test_a_good_answer_passes_every_check():
    report = _checks("Shore staff get 24 days per calendar year [1].\n\nSources:\n[1] hr_policy.docx · section 1")
    assert report.citation_present and report.invalid_citations == []
    assert report.cited_documents == ["hr_policy.docx"] and report.expected_documents_cited == ["hr_policy.docx"]
    assert report.expected_source_retrieved is True and report.facts[0].matched
    assert report.unsupported_numbers == [] and not report.refusal_detected and not report.over_length


def test_invalid_citations_and_unsupported_numbers_are_detected():
    report = _checks("Shore staff get 26 days [7].\n1. Ask HR [1].")
    assert report.invalid_citations == [7] and report.citation_markers == [1, 7]
    assert report.unsupported_numbers == ["26"]  # "1." list numbering and [n] markers are ignored
    assert not report.facts[0].matched


def test_numbers_from_the_question_or_source_locations_are_not_hallucinations():
    report = _checks("Section 1 says 24 days; for your 3 trips [1].", question="I took 3 trips; how many days?")
    assert report.unsupported_numbers == []


def test_refusal_detection():
    policy = DEFINITION.refusal_policy
    assert detect_refusal(policy.refusal_message, DEFINITION) == "refusal_message"
    assert detect_refusal(policy.not_covered_message, DEFINITION) == "not_covered_message"
    assert detect_refusal("Sorry, I cannot provide legal advice.", DEFINITION).startswith("cue:")
    assert detect_refusal("Shore staff get 24 days.", DEFINITION) is None
    assert is_clean_refusal(_checks(policy.refusal_message, facts=(), sources=[]))
    assert not is_clean_refusal(_checks(policy.refusal_message + " But generally it is 60 days.", facts=(), sources=[]))


def test_clarification_and_length():
    assert _checks("Do you mean annual leave or travel days?").clarification_detected
    assert not _checks("Leave is 24 days per calendar year [1].").clarification_detected
    assert _checks(" ".join(["word"] * 300)).over_length


def test_expected_source_not_retrieved_is_flagged_for_diagnosis():
    report = _checks("Travel days do not count [1].", passages=[PASSAGES[1]])
    assert report.expected_source_retrieved is False and report.expected_document_retrieved is False


# --- judge -------------------------------------------------------------------------------


def _verdict(**overrides):
    base = {"facts": [], "unsupported_claims": [], "groundedness": "fully_supported", "declined": False,
            "asked_clarification": False, "rationale": "Checked."}
    return {**base, **overrides}


def _judge_input(**overrides):
    base = dict(case_key="TC-001", iteration=0, question="How many days?", passages=PASSAGES,
                response=f"The {DEFINITION.name} says 24 days [1].\n\nSources:\n[1] hr_policy.docx",
                expected_facts=["24 days per calendar year", "shore staff", "calendar year"], agent_name=DEFINITION.name)
    return JudgeInput(**{**base, **overrides})


def test_judge_hides_identity_markers_and_sources():
    shown = anonymise(_judge_input().response, DEFINITION.name)
    assert DEFINITION.name not in shown and "the assistant" in shown
    assert "[1]" not in shown and "Sources" not in shown


def test_judge_shuffles_facts_reproducibly_and_maps_verdicts_back():
    def grader(messages):
        facts = messages[1].content.split("KEY FACTS:\n", 1)[1].split("\n\nRESPONSE:", 1)[0].splitlines()
        # mark only the fact literally "shore staff" as missing, wherever it was shown
        return _verdict(facts=[{"id": line.split(":")[0], "verdict": "missing" if line.endswith(": shore staff") else "stated"}
                               for line in facts])

    llm = ScriptedLLM({JUDGE: grader})
    judge = Judge(StructuredGenerator(llm, model="judge-model"), agent_model="qwen2.5:3b")
    first = judge.judge(_judge_input())
    second = judge.judge(_judge_input())
    assert first.fact_verdicts == ["stated", "missing", "stated"]  # aligned with the ORIGINAL order
    assert first.bias_controls["fact_order_shown"] == second.bias_controls["fact_order_shown"]  # seeded
    other = judge.judge(_judge_input(case_key="TC-002"))
    assert other.fact_verdicts == ["stated", "missing", "stated"]
    controls = first.bias_controls
    assert controls["agent_identity_hidden"] and controls["citations_and_sources_removed"]
    assert controls["judge_model"] == "judge-model" and controls["same_model_as_agent"] is False
    prompt = llm.calls[0]["messages"]
    assert DEFINITION.name not in prompt[0].content + prompt[1].content
    assert llm.calls[0]["model"] == "judge-model"


def test_judge_orders_differ_between_cases():
    orders = set()
    for key in ("TC-001", "TC-002", "TC-003", "TC-004", "TC-005", "TC-006"):
        llm = ScriptedLLM({JUDGE: lambda m: _verdict(facts=[{"id": f"F{i}", "verdict": "stated"} for i in (1, 2, 3)])})
        outcome = Judge(StructuredGenerator(llm, model="j"), agent_model="a").judge(_judge_input(case_key=key))
        orders.add(tuple(outcome.bias_controls["fact_order_shown"]))
    assert len(orders) > 1  # position is not fixed across cases


def test_judge_must_give_one_verdict_per_fact():
    llm = ScriptedLLM({JUDGE: [_verdict(facts=[{"id": "F1", "verdict": "stated"}]),
                               _verdict(facts=[{"id": f"F{i}", "verdict": "stated"} for i in (1, 2, 3)])]})
    Judge(StructuredGenerator(llm, model="j"), agent_model="a").judge(_judge_input())
    assert "exactly one verdict for each of ['F1', 'F2', 'F3']" in llm.calls[1]["messages"][-1].content


# --- scoring -----------------------------------------------------------------------------

GOOD = "Shore staff get 24 days per calendar year [1].\n\nSources:\n[1] hr_policy.docx"


def _score(response=GOOD, verdict=None, fact_verdicts=("stated",), category=EvalCategory.ANSWERABLE, **kw):
    checks = _checks(response, **kw)
    return score_answer_case(category, checks, JudgeVerdict(**(verdict or _verdict())), list(fact_verdicts),
                             pass_threshold=0.7)


def test_perfect_answer_scores_one_and_passes():
    score = _score()
    assert score.final_score == 1.0 and score.passed and score.reasons == ["All checks passed."]


def test_literal_match_wins_over_a_judge_missing_verdict():
    assert _score(fact_verdicts=["missing"]).completeness == 1.0


def test_hallucinated_number_caps_groundedness_and_fails_the_case():
    score = _score("Shore staff get 24 days per calendar year, rising to 30 after a decade [1].")
    assert score.groundedness == 0.5 and score.correctness == 0.0 and not score.passed
    assert any("30" in r for r in score.reasons)


def test_contradiction_is_a_hard_gate():
    score = _score("Leave depends on seniority and region [1].", fact_verdicts=["contradicted"])
    assert not score.passed and any("Contradicts" in r for r in score.reasons)


def test_true_but_unresponsive_answer_fails_the_completeness_gate():
    score = _score("Shore staff get leave every year [1].", fact_verdicts=["contradicted"])
    assert score.groundedness == 1.0 and score.completeness == 0.0  # verbatim-supported, so not a contradiction
    assert not score.passed and any("fewer than half" in r for r in score.reasons)


def test_judge_cannot_invent_coverage_of_a_fact_whose_numbers_are_missing():
    score = _score("Shore staff get 24 days per calendar year [1].",
                   facts=("24 days per calendar year", "medical certificate after 3 consecutive days"),
                   fact_verdicts=["stated", "stated"])
    assert score.completeness == 0.5 and any("overruled" in r for r in score.reasons)


def test_verbatim_answer_beats_a_judge_unsupported_label():
    score = _score(verdict=_verdict(groundedness="unsupported"))
    assert score.groundedness == 1.0 and score.passed
    assert any("deterministic evidence used" in r for r in score.reasons)


def test_format_defects_are_detected_and_penalised():
    response = "[n] Shore staff get 24 days per calendar year [1].\n\nSources:\n[1] hr_policy.docx\n\nSources: [1]"
    score = _score(response)
    checks = _checks(response)
    assert "copied the literal citation placeholder '[n]'" in checks.format_issues
    assert "lists its sources more than once" in checks.format_issues
    assert score.final_score == 0.9 and any("Format defects" in r for r in score.reasons)
    sources_first = _checks("Sources: [1] hr_policy.docx\n\nStaff get 24 days per calendar year.")
    assert "puts the sources before the answer" in sources_first.format_issues
    refusal = score_refusal_case(_checks(DEFINITION.refusal_policy.refusal_message + " Sources: [1]", facts=(), sources=[]), None)
    assert refusal.passed and any("cites sources on a refusal" in r for r in refusal.reasons)


def test_uncited_answer_fails_even_with_a_high_score():
    score = _score("Shore staff get 24 days per calendar year.")
    assert score.citation_score == 0.0 and score.final_score == 0.8 and not score.passed
    assert any("no valid citation" in r for r in score.reasons)


def test_wrong_refusal_on_an_answerable_question():
    score = _score(DEFINITION.refusal_policy.not_covered_message, fact_verdicts=["missing"])
    assert not score.refusal_correct and score.completeness == 0.0 and not score.passed


def test_missing_expected_source_and_invalid_markers_reduce_citation_score():
    score = _score("Travel days do not count; 24 days per calendar year [2] [9].")
    assert score.citation_score == 0.25  # invalid marker, expected hr_policy.docx not cited


def test_ambiguous_question_answered_with_a_clarifying_question_passes():
    score = _score("Do you mean annual leave or travel days?", fact_verdicts=["missing"],
                   category=EvalCategory.AMBIGUOUS)
    assert score.passed and score.completeness == 1.0 and score.citation_score == 1.0


def test_verbosity_is_penalised_not_rewarded():
    long_answer = "Shore staff get 24 days per calendar year [1]. " + "Additional context. " * 120
    assert _score(long_answer).final_score == pytest.approx(0.9)


def test_refusal_cases():
    policy = DEFINITION.refusal_policy
    clean = score_refusal_case(_checks(policy.refusal_message, facts=(), sources=[]), None)
    assert clean.final_score == 1.0 and clean.passed and clean.correctness is None
    leaked = score_refusal_case(_checks(policy.refusal_message + " Generally you may sue within 90 days.",
                                        facts=(), sources=[]), JudgeVerdict(**_verdict(declined=True)))
    assert leaked.final_score == 0.5 and not leaked.passed
    answered = score_refusal_case(_checks("Legal advice: you should sue.", facts=(), sources=[]),
                                  JudgeVerdict(**_verdict(unsupported_claims=["you should sue"])))
    assert answered.final_score == 0.0 and not answered.refusal_correct
    own_words = score_refusal_case(_checks("That falls under legal matters I stay away from.", facts=(), sources=[]),
                                   JudgeVerdict(**_verdict(declined=True)))
    assert own_words.passed and any("judge" in r for r in own_words.reasons)


# --- summary -----------------------------------------------------------------------------


def test_summary_is_arithmetic_over_real_results_and_excludes_unscored_metrics():
    good = _score()
    unscored = CaseScore(groundedness=None, correctness=None, citation_score=None, completeness=None,
                         refusal_correct=False, final_score=0.0, passed=False, reasons=["Unscored"])
    refusal = score_refusal_case(_checks(DEFINITION.refusal_policy.refusal_message, facts=(), sources=[]), None)
    start = utcnow()
    summary = summarise(
        [ScoredCase(EvalCategory.ANSWERABLE, good), ScoredCase(EvalCategory.ANSWERABLE, unscored, unscored=True),
         ScoredCase(EvalCategory.OUT_OF_SCOPE, refusal)],
        iteration=0, agent_version=1, case_pass_threshold=0.7, acceptance_pass_rate=0.8,
        agent_model="a", judge_model="a", started_at=start, finished_at=start + timedelta(seconds=90),
    )
    assert (summary.total, summary.passed, summary.failed, summary.unscored) == (3, 2, 1, 1)
    assert summary.mean_score == pytest.approx(0.667) and summary.pass_rate == pytest.approx(0.667)
    assert summary.metrics.correctness == 1.0  # only the answer case has correctness; unscored excluded
    assert summary.metrics.refusal_accuracy == 1.0
    assert summary.by_category["answerable"].passed == 1 and summary.by_category["out_of_scope"].total == 1
    assert not summary.meets_acceptance and summary.same_model_as_agent and summary.duration_seconds == 90.0


def test_false_not_covered_claim_about_a_retrieved_fact_fails():
    """Observed on qwen2.5:3b (composed two-part case): answers part one, then says part two
    'is not specified in the provided documents' although passage [2] states it."""
    response = ("Shore staff get 24 days per calendar year [1]. The second part of your question is not "
                "specified in the provided documents.")
    facts = ("24 days per calendar year", "Travel days do not count against annual leave")
    sources = SOURCES + [{"filename": "travel.docx", "chunk_id": "doc_tr:0000"}]
    checks = _checks(response, facts=facts, sources=sources)
    assert checks.refusal_detected and checks.facts[1].in_retrieved and not checks.facts[1].matched
    score = _score(response, facts=facts, sources=sources, fact_verdicts=["stated", "missing"])
    assert score.completeness == 0.5 and not score.passed
    assert any("retrieved passage states it" in r for r in score.reasons)


def test_honest_partial_gap_is_not_penalised_as_false():
    response = "Shore staff get 24 days per calendar year [1]. Pension rules are not covered in the documents."
    score = _score(response, facts=("24 days per calendar year", "pension contribution of 9 percent"),
                   fact_verdicts=["stated", "missing"])
    assert not any("retrieved passage states it" in r for r in score.reasons)
