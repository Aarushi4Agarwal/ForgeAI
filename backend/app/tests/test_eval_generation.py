"""Stage 05: matching rules, case validation, seed selection and the generator loop (no LLM)."""

import pytest

from app.core.exceptions import ExecutionError
from app.models.enums import EvalCategory
from app.schemas.evaluation import CaseDraft
from app.services.evaluation.eval_generator import (
    EvalGenerator,
    EvalInputs,
    case_problems,
    order_seeds,
    out_of_scope_slots,
    select_pairs,
)
from app.services.evaluation.text_match import jaccard, match_fact, numbers
from app.services.llm.structured import StructuredGenerator
from app.tests.eval_fixtures import build_chunks, build_definition
from app.tests.fakes import EVAL_GENERATION, OUT_OF_SCOPE, HashingEmbedder, ScriptedLLM, eval_case_writer, out_of_scope_writer

# --- text matching ---------------------------------------------------------------------


def test_numbers_are_normalised():
    assert numbers("Costs 1,200 USD, 412.50 each, 5.0 days, item 00731.") == {"1200", "412.5", "5", "00731"}


def test_fact_matching_needs_every_number_and_most_words():
    text = "Shore employees receive 24 days of annual leave per calendar year."
    assert match_fact("24 days annual leave", text).matched
    assert match_fact("employee leave entitlement of 24 days", text).word_overlap >= 0.5  # stem: employee ~ employees
    wrong_number = match_fact("25 days annual leave", text)
    assert not wrong_number.matched and wrong_number.missing_numbers == ["25"]
    assert not match_fact("pension contributions", text).matched
    assert not match_fact("the of", text).checkable


def test_jaccard_detects_near_duplicates():
    assert jaccard("How many annual leave days do staff get?", "How many days of annual leave do staff get?") >= 0.7
    assert jaccard("How many annual leave days?", "Who handles escalated disputes?") < 0.2


# --- case validation -------------------------------------------------------------------

PASSAGE = "Annual leave entitlement is 24 days per calendar year for shore staff."


def _draft(question="How many days of annual leave do shore staff get?", answer="Shore staff get 24 days per year.",
           facts=("24 days per calendar year",)):
    return CaseDraft(question=question, expected_answer=answer, expected_facts=list(facts))


def _problems(draft, passages=(PASSAGE,), category=EvalCategory.ANSWERABLE, existing=()):
    return case_problems(draft, list(passages), category=category, existing_questions=list(existing),
                         reference="HR policy brief. " + " ".join(passages))


def test_a_grounded_case_is_accepted():
    assert _problems(_draft()) == []


def test_facts_not_in_the_passage_are_rejected():
    problems = _problems(_draft(facts=["30 days per calendar year"]))
    assert any("not stated in the passage" in p and "['30']" in p for p in problems)


def test_invented_numbers_in_the_expected_answer_are_rejected():
    problems = _problems(_draft(answer="Staff get 24 days, or 26 days after five years."))
    assert any("['26']" in p for p in problems)


def test_question_must_be_a_question_and_must_not_leak_the_answer():
    assert any("ending with '?'" in p for p in _problems(_draft(question="Tell me about annual leave days")))
    leak = _draft(question="Is it true that leave is 24 days per calendar year?", facts=["24 days per calendar year"])
    assert any("contains the answer" in p for p in _problems(leak))


def test_near_duplicate_questions_are_rejected():
    problems = _problems(_draft(), existing=["How many annual leave days do shore staff get?"])
    assert any("too similar" in p for p in problems)


def test_multi_document_cases_need_a_fact_from_each_passage():
    passages = (PASSAGE, "Travel days for crew joining a vessel do not count against annual leave days.")
    one_sided = _draft(question="Do travel days reduce the 24 days?", facts=["24 days per calendar year"])
    assert any("passage B" in p for p in _problems(one_sided, passages, EvalCategory.MULTI_DOCUMENT))
    both = _draft(question="Do travel days reduce annual leave?",
                  answer="Leave is 24 days per calendar year and travel days do not count against annual leave.",
                  facts=["24 days per calendar year", "travel days do not count against annual leave"])
    assert _problems(both, passages, EvalCategory.MULTI_DOCUMENT) == []


def test_foreign_script_is_rejected():
    assert any("arabic" in p for p in _problems(_draft(answer="Shore staff get 24 days per year. شكرا")))


# --- seed selection --------------------------------------------------------------------


def test_seeds_round_robin_across_documents_and_skip_short_chunks():
    chunks = build_chunks()
    seeds = order_seeds(chunks, None, set())
    assert [s.document_id for s in seeds[:4]] == ["doc_hr0000000001", "doc_tr0000000001"] * 2
    assert len(seeds) == len(chunks)
    short = chunks[0].model_copy(update={"text": "Leave.", "chunk_id": "doc_x:0000"})
    assert short not in order_seeds([short, *chunks], None, set())


def test_seeds_start_with_verifier_cited_evidence(monkeypatch):
    from app.schemas.groundability import CoverageReport

    chunks = build_chunks()
    escalation = next(c for c in chunks if "Escalation" in c.text)
    report = CoverageReport.model_validate({
        "knowledge_base_id": "kb", "embedding_model": "m",
        "thresholds": {"strong_score": 0.45, "weak_score": 0.3, "top_k": 5, "evidence_for_verifier": 3},
        "topics": [{"topic": "Escalation procedure", "status": "supported", "best_score": 0.6, "documents": [],
                    "evidence": [{"label": "E1", "chunk_id": escalation.chunk_id, "document_id": escalation.document_id,
                                  "filename": escalation.filename, "location": "x", "score": 0.6, "snippet": "",
                                  "cited_by_verifier": True}],
                    "verifier_verdict": "covered", "missing_aspects": [], "rationale": "r", "decided_by": "d",
                    "recommendation": "k"}],
        "summary": {"supported": 1, "partially_supported": 0, "unsupported": 0, "coverage_ratio": 1.0},
        "prompt_version": "v", "generated_at": "2026-01-01T00:00:00Z",
    })
    assert order_seeds(chunks, report, {"Escalation procedure"})[0].chunk_id == escalation.chunk_id
    assert order_seeds(chunks, report, set())[0].chunk_id != escalation.chunk_id  # topic not answerable


def test_pairs_cross_documents_when_possible():
    pairs, cross = select_pairs(build_chunks(), HashingEmbedder(), 2)
    assert cross and pairs
    assert all(a.document_id != b.document_id for a, b in pairs)
    assert len({c.chunk_id for pair in pairs for c in pair}) == 2 * len(pairs)  # no chunk reused


def test_pairs_fall_back_to_distant_sections_of_a_single_document():
    hr_only = [c for c in build_chunks() if c.document_id == "doc_hr0000000001"]
    pairs, cross = select_pairs(hr_only, HashingEmbedder(), 1)
    assert not cross
    assert all(abs(a.index - b.index) >= 2 for a, b in pairs)


def test_out_of_scope_slots_interleave_topics_and_keep_one_unrelated():
    slots = out_of_scope_slots(["Legal advice", "Salary"], ["Sick leave"], 5)
    assert [(s.kind, s.topic) for s in slots] == [
        ("refuse", "Legal advice"), ("not_covered", "Sick leave"), ("refuse", "Salary"),
        ("unrelated", None), ("unrelated", None)]
    assert [s.kind for s in out_of_scope_slots(["A", "B"], ["C"], 2)] == ["refuse", "not_covered"]
    assert out_of_scope_slots([], [], 0) == []


# --- the generator ---------------------------------------------------------------------

QUOTAS = {EvalCategory.ANSWERABLE: 2, EvalCategory.EDGE_CASE: 1, EvalCategory.MULTI_DOCUMENT: 1,
          EvalCategory.AMBIGUOUS: 1, EvalCategory.OUT_OF_SCOPE: 3}


def _generator(responses, *, quotas=QUOTAS, min_cases=8, best_score=lambda q: 0.0):
    llm = ScriptedLLM(responses)
    gen = EvalGenerator(StructuredGenerator(llm, model="qwen2.5:3b"), chunks=build_chunks(), embedder=HashingEmbedder(),
                        best_score=best_score, quotas=quotas, min_cases=min_cases, weak_score=0.3)
    return gen, llm


def _inputs():
    return EvalInputs(run_id="run_x", brief="HR policy assistant for shore staff.", definition=build_definition(),
                      coverage_report=None)


def test_generator_meets_quotas_with_traceable_sources():
    gen, llm = _generator({EVAL_GENERATION: eval_case_writer(), OUT_OF_SCOPE: out_of_scope_writer})
    dataset = gen.generate(_inputs())
    assert dataset.counts == {"answerable": 2, "edge_case": 1, "multi_document": 1, "ambiguous": 1, "out_of_scope": 3}
    assert [c.case_key for c in dataset.cases] == [f"TC-{i:03d}" for i in range(1, 9)]
    chunk_ids = {c.chunk_id for c in build_chunks()}
    for case in dataset.cases:
        assert case.generation.prompt_version and case.generation.validation_checks
        if case.should_refuse:
            assert case.expected_facts == [] and case.expected_sources == []
        else:
            assert [s.chunk_id for s in case.expected_sources] == case.generation.seed_chunk_ids
            assert set(case.generation.seed_chunk_ids) <= chunk_ids
    multi = next(c for c in dataset.cases if c.category == EvalCategory.MULTI_DOCUMENT)
    assert len({s.document_id for s in multi.expected_sources}) == 2
    kinds = [c.generation.focus for c in dataset.cases if c.should_refuse]
    assert kinds == ["refuse", "not_covered", "unrelated"]
    assert 'refusal message' in dataset.cases[-3].expected_behavior
    assert len(llm.calls) == 6  # 5 drafts + 1 out-of-scope call, nothing retried


def test_invalid_draft_is_fed_back_and_retried():
    writer = eval_case_writer()
    bad = {"question": "What is the pension rate?", "expected_answer": "It is 9 percent.", "expected_facts": ["9 percent pension"]}
    gen, llm = _generator({EVAL_GENERATION: [bad, *[writer] * 10], OUT_OF_SCOPE: out_of_scope_writer})
    dataset = gen.generate(_inputs())
    assert len(dataset.cases) == 8 and dataset.rejected == []
    feedback = llm.calls[1]["messages"][-1].content
    assert "not stated in the passage" in feedback and "['9']" in feedback


def test_a_seed_that_keeps_failing_is_rejected_and_the_next_seed_is_used():
    writer = eval_case_writer()
    bad = {"question": "What is the pension rate?", "expected_answer": "It is 9 percent.", "expected_facts": ["9 percent"]}
    gen, _ = _generator({EVAL_GENERATION: [bad, bad, bad, *[writer] * 10], OUT_OF_SCOPE: out_of_scope_writer})
    dataset = gen.generate(_inputs())
    assert len(dataset.rejected) == 1 and dataset.rejected[0].category == EvalCategory.ANSWERABLE
    assert "invalid 'eval_generation_prompt' output 3 times" in dataset.rejected[0].reason
    assert dataset.counts["answerable"] == 2  # quota still met from the next seed


def test_unrelated_out_of_scope_questions_must_not_match_the_documents():
    scores = iter([0.9, 0.0, 0.0])  # first attempt: the "unrelated" question matches the documents
    gen, llm = _generator({EVAL_GENERATION: eval_case_writer(), OUT_OF_SCOPE: out_of_scope_writer},
                          best_score=lambda q: next(scores, 0.0))
    gen.generate(_inputs())
    oos_calls = [c for c in llm.calls if OUT_OF_SCOPE in c["messages"][0].content]
    assert len(oos_calls) == 2
    assert "related to the assistant's documents" in oos_calls[1]["messages"][-1].content


def test_a_model_that_keeps_failing_stops_early_instead_of_burning_the_budget():
    junk = {"question": "What is the pension rate?", "expected_answer": "It is 9 percent.", "expected_facts": ["9 percent"]}
    gen, llm = _generator({EVAL_GENERATION: lambda m: junk, OUT_OF_SCOPE: out_of_scope_writer})
    with pytest.raises(ExecutionError, match="no valid case in 4 drafts"):
        gen.generate(_inputs())
    assert len(llm.calls) == 12  # 4 seeds x 3 attempts, then stop


def test_too_few_valid_cases_fails_loudly_instead_of_padding():
    gen, _ = _generator({EVAL_GENERATION: eval_case_writer(), OUT_OF_SCOPE: out_of_scope_writer}, min_cases=40)
    with pytest.raises(ExecutionError, match=r"Only \d+ valid test cases could be generated \(minimum 40\)"):
        gen.generate(_inputs())


def test_shortfall_is_backfilled_with_answerable_cases_and_noted():
    quotas = {**QUOTAS, EvalCategory.MULTI_DOCUMENT: 0}
    gen, _ = _generator({EVAL_GENERATION: eval_case_writer(), OUT_OF_SCOPE: out_of_scope_writer}, quotas=quotas)
    dataset = gen.generate(_inputs())
    assert len(dataset.cases) == 8 and dataset.counts["answerable"] == 3
    assert any("Backfilled" in n for n in dataset.notes)


# --- behaviours found on the real qwen2.5:3b run ------------------------------------------


def test_a_generic_phrase_in_the_question_is_not_a_leak():
    draft = _draft(question="What does the annual leave policy give shore staff?",
                   answer="Annual leave is 24 days per calendar year.", facts=["annual leave", "24 days per calendar year"])
    assert _problems(draft) == []


def test_small_knowledge_bases_allow_more_cases_per_passage_and_list_earlier_questions():
    two_chunks = build_chunks()[:2]
    llm = ScriptedLLM({EVAL_GENERATION: eval_case_writer(), OUT_OF_SCOPE: out_of_scope_writer})
    quotas = {EvalCategory.ANSWERABLE: 4, EvalCategory.EDGE_CASE: 1, EvalCategory.OUT_OF_SCOPE: 0}
    gen = EvalGenerator(StructuredGenerator(llm, model="m"), chunks=two_chunks, embedder=HashingEmbedder(),
                        best_score=lambda q: 0.0, quotas=quotas, min_cases=5, weak_score=0.3)
    dataset = gen.generate(_inputs())
    assert dataset.counts["answerable"] == 4 and dataset.counts["edge_case"] == 1
    assert any("Small knowledge base" in n for n in dataset.notes)
    later = llm.calls[-1]["messages"][1].content
    assert "QUESTIONS ALREADY WRITTEN FROM THESE PASSAGES" in later and "- Question" in later
    assert "(none yet)" in llm.calls[0]["messages"][1].content


def test_an_exhausted_category_is_skipped_while_the_others_continue():
    writer = eval_case_writer()
    junk = {"question": "What is the pension rate?", "expected_answer": "It is 9 percent.", "expected_facts": ["9 percent"]}

    def edge_fails(messages):
        return junk if "EDGE CASE" in messages[1].content else writer(messages)

    gen, llm = _generator({EVAL_GENERATION: edge_fails, OUT_OF_SCOPE: out_of_scope_writer}, min_cases=7)
    dataset = gen.generate(_inputs())
    assert dataset.counts["edge_case"] == 0 and len(dataset.rejected) == 2
    assert dataset.counts["out_of_scope"] == 3 and dataset.counts["ambiguous"] == 1  # later categories still ran
    assert any("Stopped edge case cases after 2 rejected drafts" in n for n in dataset.notes)


def test_reworded_duplicates_from_the_same_passage_are_rejected():
    first = ["Staff receive up to 10 days of paid sick leave", "per calendar year"]
    reworded = _draft(question="What is the most paid sick time an employee gets each year?",
                      answer="Staff get up to 10 days of paid sick leave a year.",
                      facts=["Staff receive up to 10 days of paid sick leave per calendar year"])
    passage = "Staff receive up to 10 days of paid sick leave per calendar year."
    problems = case_problems(reworded, [passage], category=EvalCategory.ANSWERABLE, existing_questions=[
        "How many days of paid sick leave do staff receive per calendar year?"], reference=passage,
        same_passage_facts=[first])
    assert any("already tests these facts" in p for p in problems)
    different = _draft(question="When is a medical certificate needed?", answer="After 3 consecutive days.",
                       facts=["medical certificate after 3 consecutive days"])
    passage2 = passage + " A medical certificate is required after 3 consecutive days."
    assert case_problems(different, [passage2], category=EvalCategory.ANSWERABLE, existing_questions=[],
                         reference=passage2, same_passage_facts=[first]) == []


def test_facts_quoted_from_the_passage_header_are_accepted():
    """Observed on qwen2.5:3b: facts copied with the shown header ('file § 4. Sick Leave: ...')."""
    from app.tests.eval_fixtures import build_chunks

    llm = ScriptedLLM({EVAL_GENERATION: [lambda m: {
        "question": "How long is annual leave for shore staff?", "expected_answer": "Per hr_policy.docx § Annual Leave, entitlement is 24 days per calendar year.",
        "expected_facts": ["hr_policy.docx § Annual Leave: entitlement is 24 days per calendar year"]}]})
    chunk = next(c for c in build_chunks() if "24 days" in c.text)
    gen = EvalGenerator(StructuredGenerator(llm, model="m"), chunks=[chunk], embedder=HashingEmbedder(),
                        best_score=lambda q: 0.0, quotas={EvalCategory.ANSWERABLE: 1}, min_cases=1, weak_score=0.3)
    assert gen.generate(_inputs()).counts["answerable"] == 1


def test_facts_that_do_not_answer_the_question_are_dropped_not_rejected():
    """Observed on qwen2.5:3b: every fact of the passage listed, not the ones the question needs."""
    from app.services.evaluation.eval_generator import facts_in_answer

    passage = "Staff receive up to 10 days of paid sick leave. A medical certificate is required after 3 days."
    draft = _draft(question="How many paid sick days do staff get?", answer="Staff receive up to 10 days of paid sick leave.",
                   facts=["up to 10 days of paid sick leave", "medical certificate is required after 3 days"])
    assert case_problems(draft, [passage], category=EvalCategory.ANSWERABLE, existing_questions=[], reference=passage) == []
    assert facts_in_answer(draft) == ["up to 10 days of paid sick leave"]
    unrelated = _draft(question="How many paid sick days do staff get?", answer="It depends on the contract terms.",
                       facts=["medical certificate is required after 3 days"])
    assert any("none of them is part of expected_answer" in p for p in
               case_problems(unrelated, [passage], category=EvalCategory.ANSWERABLE, existing_questions=[], reference=passage))


def test_generator_records_dropped_facts():
    chunk = next(c for c in build_chunks() if "carried over" in c.text)
    llm = ScriptedLLM({EVAL_GENERATION: [{
        "question": "How many unused leave days may be carried over?", "expected_answer": "Up to 5 unused leave days may be carried over.",
        "expected_facts": ["Up to 5 unused leave days may be carried over", "except for staff on probation"]}]})
    gen = EvalGenerator(StructuredGenerator(llm, model="m"), chunks=[chunk], embedder=HashingEmbedder(),
                        best_score=lambda q: 0.0, quotas={EvalCategory.ANSWERABLE: 1}, min_cases=1, weak_score=0.3)
    case = gen.generate(_inputs()).cases[0]
    assert case.expected_facts == ["Up to 5 unused leave days may be carried over"]
    assert case.generation.notes == ["Dropped key fact not part of the expected answer: 'except for staff on probation'"]


def test_source_header_prefixes_are_stripped_from_facts():
    """Exact shape observed on qwen2.5:3b in multi-passage mode."""
    from app.services.evaluation.eval_generator import strip_source_prefix

    draft = _draft(question="What is the pension match and premium economy rule?",
                   answer="The company matches pension contributions up to 6 percent. Flights longer than 6 hours may be premium economy.",
                   facts=["hr_handbook.docx § 7. Benefits: The company matches pension contributions up to 6 percent",
                          "travel_policy.txt (chunk 0): Flights longer than 6 hours may be booked in premium economy.",
                          "[A] hr_handbook.docx (§ 7. Benefits): up to 6 percent"])
    cleaned, changed = strip_source_prefix(draft, ["hr_handbook.docx", "travel_policy.txt"])
    assert changed == 3
    assert cleaned.expected_facts == ["The company matches pension contributions up to 6 percent",
                                      "Flights longer than 6 hours may be booked in premium economy.",
                                      "up to 6 percent"]
    untouched, n = strip_source_prefix(_draft(facts=["Core hours are 10:00 to 16:00"]), ["hr_handbook.docx"])
    assert n == 0 and untouched.expected_facts == ["Core hours are 10:00 to 16:00"]


def test_backfill_keeps_trying_distinct_passages_before_failing():
    writer = eval_case_writer()
    junk = {"question": "What is the pension rate?", "expected_answer": "It is 9 percent.", "expected_facts": ["9 percent"]}
    script = [writer, junk, junk, junk, junk, junk, junk, writer]  # 2 seeds rejected in a row, then success

    def answer(messages, queue=script):
        item = queue.pop(0) if queue else writer
        return item(messages) if callable(item) else item

    quotas = {EvalCategory.ANSWERABLE: 1, EvalCategory.OUT_OF_SCOPE: 0}
    gen, _ = _generator({EVAL_GENERATION: answer, OUT_OF_SCOPE: out_of_scope_writer}, quotas=quotas, min_cases=2)
    dataset = gen.generate(_inputs())
    assert len(dataset.cases) == 2 and len(dataset.rejected) == 2  # backfill did not stop after 2 rejections
    assert not any("Stopped answerable" in n for n in dataset.notes)


def test_failed_multi_document_drafts_fall_back_to_composed_cases():
    """Observed on qwen2.5:3b: two-passage drafts never contain a fact from passage B."""
    writer = eval_case_writer()

    def single_only(messages):
        out = writer(messages)
        if "MULTI-PASSAGE" in messages[1].content:
            out["expected_facts"] = out["expected_facts"][:1]  # only passage A, as the real model did
            out["expected_answer"] = out["expected_facts"][0]
        return out

    gen, _ = _generator({EVAL_GENERATION: single_only, OUT_OF_SCOPE: out_of_scope_writer})
    dataset = gen.generate(_inputs())
    multi = [c for c in dataset.cases if c.category == EvalCategory.MULTI_DOCUMENT]
    assert len(multi) == 1 and multi[0].generation.method == "composed_from_two_cases"
    assert len({s.document_id for s in multi[0].expected_sources}) == 2
    assert multi[0].question.count("?") == 2 and len(multi[0].expected_facts) >= 2
    assert any("Composed 1 multi-document case" in n for n in dataset.notes)


def test_duplicate_facts_are_listed_once():
    from app.services.evaluation.eval_generator import facts_in_answer

    fact = "The company matches pension contributions up to 6 percent of base salary."
    assert facts_in_answer(_draft(answer=fact, facts=[fact, fact])) == [fact]
