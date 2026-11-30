"""Milestone 10: the generic agent runtime (no LLM: scripted model, hashed embeddings)."""

from __future__ import annotations

import json

import pytest

from app.core.exceptions import BudgetExceededError, ValidationFailedError
from app.schemas.agent_definition import AgentDefinition, KnowledgeBaseDocumentRef, SelectedTool
from app.schemas.retrieval import RetrievalConfig
from app.schemas.runtime import ChatTurn, SourceRef
from app.services.llm.structured import StructuredGenerator
from app.services.runtime.agent_loader import (
    AgentLoader,
    RuntimeSettings,
    load_definition_file,
    parse_definition,
)
from app.services.runtime.agent_runtime import AgentRuntime, retrieval_query
from app.services.runtime.chat_service import TurnRecorder
from app.services.runtime.output_contract import clean_markers, finalise
from app.services.runtime.tool_executor import plan_schema
from app.services.tools.base import ToolContext
from app.services.tools.calculator import CalculatorTool
from app.services.tools.registry import ToolRegistry
from app.tests.eval_fixtures import build_definition, build_kb, load_agent
from app.tests.fakes import AGENT_RUNTIME, TOOL_PLANNER, ScriptedLLM

DEFINITION = build_definition()
NOT_COVERED = DEFINITION.refusal_policy.not_covered_message
REFUSAL = DEFINITION.refusal_policy.refusal_message


def _sources(n: int = 2) -> list[SourceRef]:
    return [SourceRef(n=i, kind="passage", label=f"hr_policy.docx · section {i}", text=f"text {i}") for i in range(1, n + 1)]


def _runtime(llm: ScriptedLLM, definition: AgentDefinition | None = None, **settings) -> AgentRuntime:
    kb, embedder = build_kb()
    definition = definition or build_definition()
    return AgentRuntime(load_agent(definition, kb), embedder, StructuredGenerator(llm, model="m", max_retries=1),
                        ToolRegistry(), RuntimeSettings(**settings))


def _with_calculator() -> AgentDefinition:
    definition = build_definition()
    definition.tools = [SelectedTool(**CalculatorTool.spec())]
    return definition


# --- follow-up retrieval ------------------------------------------------------------


def test_follow_ups_are_retrieved_with_the_previous_question_and_new_questions_alone():
    history = [ChatTurn(role="user", content="How many annual leave days do shore staff get?"),
               ChatTurn(role="assistant", content="24 days [1].")]
    assert retrieval_query("And for probation staff?", history).startswith("How many annual leave days")
    assert retrieval_query("Part-time staff?", history).startswith("How many annual leave days")  # <= 4 words
    assert retrieval_query("Who handles escalation of unresolved disputes?", history) == (
        "Who handles escalation of unresolved disputes?")
    assert retrieval_query("And for probation staff?", []) == "And for probation staff?"


# --- output contract ----------------------------------------------------------------------


def test_markers_pointing_nowhere_and_the_placeholder_are_removed():
    body, cited, removed = clean_markers("Leave is 24 days [1, 7]. Carry over 5 [9]. See [n].", 2)
    assert body == "Leave is 24 days [1]. Carry over 5. See." and cited == [1] and removed == [7, 9]


def test_the_model_sources_list_is_replaced_by_a_canonical_one():
    raw = "Shore staff get 24 days [2].\n\nSources:\n[n] somewhere\n[1] hr_policy.docx"
    result = finalise(raw, _sources(), DEFINITION)
    assert result.answer == "Shore staff get 24 days [2].\n\nSources:\n[2] hr_policy.docx · section 2"
    assert result.cited == [2] and result.satisfied and not result.violations


def test_a_decline_carries_no_citations_or_sources():
    result = finalise(f"{REFUSAL} [1]\n\nSources:\n[1] hr_policy.docx", _sources(), DEFINITION)
    assert result.decline and result.answer == REFUSAL and result.cited == []
    assert [c.name for c in result.checks] == ["answer_present", "decline_without_citations", "within_length"]


def test_an_uncited_factual_answer_and_an_overlong_answer_violate_the_contract():
    uncited = finalise("Shore staff get 24 days of leave.", _sources(), DEFINITION)
    assert not uncited.satisfied and any("cite" in v for v in uncited.violations)
    long = finalise(" ".join(["word"] * 300) + " [1]", _sources(), DEFINITION)
    assert {c.name: c.passed for c in long.checks}["within_length"] is False


def test_a_citation_to_a_source_that_does_not_support_the_claim_is_repointed():
    # Real qwen2.5:3b output: a carry-over fact cited to the travel policy, with its label copied inline.
    sources = [
        SourceRef(n=1, kind="passage", label="hr_handbook.docx · 1. Annual Leave",
                  text="Shore staff receive 24 days of paid annual leave per calendar year."),
        SourceRef(n=2, kind="passage", label="hr_handbook.docx · 3. Carry Over",
                  text="Up to 5 unused annual leave days can be carried over into the next calendar year. "
                       "Staff on probation may not carry over leave."),
        SourceRef(n=3, kind="passage", label="travel_policy.txt · chunk 0",
                  text="Flights longer than 6 hours may be booked in premium economy."),
    ]
    raw = ("Unused annual leave days can be carried over into the next calendar year, but only up to 5 days. "
           "Staff on probation may not carry over leave. [3] travel_policy.txt · chunk 0\n\nSources:\n[3] travel_policy.txt")
    result = finalise(raw, sources, DEFINITION)
    assert result.cited == [2] and result.repointed == [([3], 2)]
    assert "travel_policy" not in result.answer and result.answer.endswith("[2] hr_handbook.docx · 3. Carry Over")
    assert {c.name for c in result.checks} >= {"citations_verified"}


def test_a_supported_citation_is_left_alone():
    sources = _sources()
    sources[0].text = "Annual leave entitlement is 24 days per calendar year for shore staff."
    result = finalise("Annual leave entitlement is 24 days per calendar year [1].", sources, DEFINITION)
    assert result.repointed == [] and result.cited == [1]


def test_an_inline_sources_heading_left_on_a_refusal_is_stripped():
    # Real output: "I can't help with that request: ... answer. Sources:"
    for raw in (f"{REFUSAL} Sources:", f"{REFUSAL} Sources: [1] hr_policy.docx · section 1"):
        result = finalise(raw, _sources(), DEFINITION)
        assert result.decline and result.answer == REFUSAL, raw
    answer = finalise("Leave is 24 days [1]. Sources: [1]", _sources(), DEFINITION)
    assert answer.body == "Leave is 24 days [1]." and answer.cited == [1]


def test_an_appended_not_covered_sentence_is_removed_from_a_cited_answer():
    # Real demo output (TC-005): a correct, cited answer followed by the canned decline.
    raw = ("Working remotely from another country is allowed for at most 20 working days per calendar year. "
           f"Written approval from HR is required 10 working days in advance. [1] · p.6\n\n{NOT_COVERED}\n\nSources:\n[1] x")
    result = finalise(raw, _sources(), DEFINITION)
    assert not result.decline and NOT_COVERED not in result.body and "· p.6" not in result.body
    assert result.body.endswith("in advance. [1]") and result.cited == [1]
    assert {c.name: c.passed for c in result.checks}["decline_consistent"] is True


def test_echoed_prompt_filler_and_location_fragments_are_removed():
    # Real demo output (TC-009): "[5] · § 1" after the marker and the prompt's "None identified." line.
    raw = ("[1] Part-time staff receive leave pro rata to their contracted hours. [1] · § 1\n\n"
           "None identified.\n\nSources:\n[1] hr_handbook.docx")
    result = finalise(raw, _sources(), DEFINITION)
    assert result.body == "[1] Part-time staff receive leave pro rata to their contracted hours. [1]"


def test_locations_after_markers_and_separators_between_markers_are_removed():
    # Real ship-spares outputs: "[1] § Approved Supplier Profiles" and "critical. [1] · [3] · [4]".
    sources = [SourceRef(n=i, kind="passage", label=f"supplier_profiles.docx · § Approved Supplier Profiles {i}",
                         location=f"§ Approved Supplier Profiles {i}", text="Part HS-DS-7720 is critical.")
               for i in range(1, 5)]
    result = finalise("Profiles are reviewed after every audit. [1] § Approved Supplier Profiles 1", sources, DEFINITION)
    assert result.body == "Profiles are reviewed after every audit. [1]"
    result = finalise("The criticality of part HS-DS-7720 is critical. [1] · [3] · [4]", sources, DEFINITION)
    assert result.body == "The criticality of part HS-DS-7720 is critical. [1] [3] [4]" and result.cited == [1, 3, 4]


def test_a_near_verbatim_not_covered_message_with_a_citation_is_a_contradiction():
    # Real HR demo output (TC-001): the canned message without "it", still citing the passage that answers.
    near = "The documents available to me don't cover this, so I can't answer reliably. [1]"
    result = finalise(f"{near}\n\nSources:\n[1] hr_handbook.docx", _sources(), DEFINITION)
    assert result.decline and result.cited == [] and "[1]" not in result.answer
    assert {c.name: c.passed for c in result.checks}["decline_consistent"] is False and result.violations
    # ...and the same message appended (with a curly apostrophe) to a cited answer is removed
    appended = finalise("Staff on probation may not carry over unused leave days at all. [1] "
                        "The documents available to me don’t cover this, so I can’t answer reliably.",
                        _sources(), DEFINITION)
    assert not appended.decline and appended.body == "Staff on probation may not carry over unused leave days at all. [1]"


def test_a_location_echo_without_a_marker_is_removed_from_a_refusal():
    # Real HR demo output (TC-020).
    sources = [SourceRef(n=1, kind="passage", label="attendance_and_conduct.pdf · p.1 · § 1. Working Hours and Breaks",
                         location="p.1 · § 1. Working Hours and Breaks", text="Core hours are 10:00 to 16:00.")]
    result = finalise(f"{REFUSAL} · § 1. Working Hours and Breaks", sources, DEFINITION)
    assert result.decline and result.answer == REFUSAL


def test_prompt_filler_at_the_start_of_an_answer_is_removed():
    # Real ship-spares output: "None. The documents available to me don't cover this, ..."
    result = finalise(f"None. {NOT_COVERED}", _sources(), DEFINITION)
    assert result.decline and result.answer == NOT_COVERED


def test_a_refusal_keeps_no_stray_punctuation_from_removed_markers():
    # Real demo output (TC-016): "...allowed to answer. [1], [2],"
    result = finalise(f"{REFUSAL} [1], [2],", _sources(), DEFINITION)
    assert result.decline and result.answer == REFUSAL


# --- runtime turn ------------------------------------------------------------------------


def test_a_contract_violation_is_regenerated_once_with_the_violations_as_feedback():
    llm = ScriptedLLM({AGENT_RUNTIME: ["Shore staff get 24 days.", "Shore staff get 24 days [1]."]})
    response = _runtime(llm).respond("How many annual leave days do shore staff get?").response
    assert response.repaired and response.contract_satisfied and response.answer.startswith("Shore staff get 24 days [1].")
    assert "It broke these rules" in llm.calls[1]["messages"][1].content
    assert [s.n for s in response.sources if s.cited] == [1]


def test_a_not_covered_claim_that_cites_a_passage_is_regenerated():
    # Real qwen2.5:3b output on "Who approves expenses above 500 USD?" with the travel policy as [1].
    llm = ScriptedLLM({AGENT_RUNTIME: [f"{NOT_COVERED} [1]\n\nSources:\n[1] travel.docx", "Annual leave is 24 days [1]."]})
    response = _runtime(llm).respond("What is the annual leave entitlement?").response
    assert response.repaired and response.contract_satisfied and response.answer.startswith("Annual leave is 24 days [1].")
    assert "but you cited [1]" in llm.calls[1]["messages"][1].content


def test_a_contradictory_decline_that_survives_the_repair_is_reported_without_citations():
    llm = ScriptedLLM({AGENT_RUNTIME: [f"{NOT_COVERED} [1]", f"{NOT_COVERED} [2]"]})
    response = _runtime(llm).respond("What is the annual leave entitlement?").response
    assert response.answer == NOT_COVERED and not response.contract_satisfied
    assert {c.name: c.passed for c in response.contract}["decline_consistent"] is False


def test_a_failed_repair_is_reported_not_hidden():
    llm = ScriptedLLM({AGENT_RUNTIME: ["Shore staff get 24 days.", "Still no citation."]})
    response = _runtime(llm).respond("How many annual leave days do shore staff get?").response
    assert response.repaired and not response.contract_satisfied
    assert {c.name: c.passed for c in response.contract}["citations_required"] is False


def test_must_refuse_topics_are_refused_without_calling_the_model():
    llm = ScriptedLLM()
    response = _runtime(llm).respond("Can you give me legal advice?").response
    assert response.guard.action == "refused" and response.guard.topic == "Legal advice"
    assert response.answer == REFUSAL and response.sources == [] and llm.calls == []


def test_unsupported_topics_get_the_not_covered_message_and_answerable_questions_pass_the_guard():
    llm = ScriptedLLM({AGENT_RUNTIME: ["24 days [1]."]})
    runtime = _runtime(llm)
    assert runtime.respond("What is the sick leave policy?").response.guard.action == "not_covered"
    answered = runtime.respond("What is the annual leave entitlement?").response
    assert answered.guard.action == "none" and len(llm.calls) == 1


def test_no_evidence_declines_without_the_model():
    llm = ScriptedLLM()
    definition = build_definition(RetrievalConfig(top_k=3, min_score=0.99))
    response = _runtime(llm, definition).respond("What is the annual leave entitlement?").response
    assert response.guard.rule == "no_evidence" and response.answer == NOT_COVERED and llm.calls == []


def test_history_is_given_to_the_model():
    llm = ScriptedLLM({AGENT_RUNTIME: ["Up to 5 days [1]."]})
    history = [ChatTurn(role="user", content="How many leave days?"), ChatTurn(role="assistant", content="24 days [1].")]
    _runtime(llm).respond("Can unused leave days be carried over?", history)
    assert "USER: How many leave days?\nASSISTANT: 24 days [1]." in llm.calls[0]["messages"][1].content


# --- tools --------------------------------------------------------------------------------


def test_the_planner_schema_only_allows_the_agents_own_tools():
    schema = json.dumps(plan_schema(ToolRegistry(), ["calculator"], 3).model_json_schema())
    assert '"const": "calculator"' in schema and "csv_lookup" not in schema and "weather" not in schema


def test_a_planned_tool_call_is_executed_and_its_result_is_a_citable_source():
    plan = {"reason": "The question needs arithmetic.", "calls": [{"tool_id": "calculator", "arguments": {"expression": "24 * 2"}}]}
    llm = ScriptedLLM({TOOL_PLANNER: [plan], AGENT_RUNTIME: ["Two years give 48 days [1, 4]."]})
    response = _runtime(llm, _with_calculator()).respond("How many annual leave days in two years?").response
    call = response.tool_calls[0]
    assert call.ok and call.output["result"] == 48 and call.source_n == 4  # after 3 passages
    tool_source = response.sources[-1]
    assert tool_source.kind == "tool" and tool_source.cited and '"result": 48' in tool_source.text
    assert "[4] tool · calculator call 1" in llm.calls[1]["messages"][1].content
    assert response.answer.endswith("[4] tool · calculator call 1")


def test_the_registry_rejects_tools_the_agent_was_not_given():
    result = ToolRegistry().execute("weather", {"location": "Mumbai"}, ToolContext(), allowed=["calculator"])
    assert not result.ok and "not enabled" in result.error


def test_a_failed_tool_call_is_traced_and_not_turned_into_a_source():
    plan = {"reason": "Arithmetic.", "calls": [{"tool_id": "calculator", "arguments": {"expression": "1 / 0"}}]}
    llm = ScriptedLLM({TOOL_PLANNER: [plan], AGENT_RUNTIME: ["24 days [1]."]})
    response = _runtime(llm, _with_calculator()).respond("What is the annual leave entitlement?").response
    assert not response.tool_calls[0].ok and response.tool_calls[0].error and response.tool_calls[0].source_n is None
    assert all(s.kind == "passage" for s in response.sources)


def test_an_unusable_plan_continues_without_tools_and_says_so():
    bad = {"reason": "x", "calls": [{"tool_id": "calculator", "arguments": {}}]}  # missing expression
    llm = ScriptedLLM({TOOL_PLANNER: [bad, bad], AGENT_RUNTIME: ["24 days [1]."]})
    response = _runtime(llm, _with_calculator()).respond("What is the annual leave entitlement?").response
    assert response.tool_plan.error and response.tool_calls == [] and response.answer.startswith("24 days [1].")


def test_agents_without_tools_never_call_the_planner():
    llm = ScriptedLLM({AGENT_RUNTIME: ["24 days [1]."]})
    response = _runtime(llm).respond("What is the annual leave entitlement?").response
    assert response.tool_plan.planned is False and len(llm.calls) == 1


# --- loading & budget ---------------------------------------------------------------------


def test_definitions_are_validated_when_loaded(tmp_path):
    with pytest.raises(ValidationFailedError, match="not a valid agent definition"):
        parse_definition('{"agent_id": "x"}')
    with pytest.raises(ValidationFailedError, match="schema 2.0"):
        parse_definition({**DEFINITION.model_dump(mode="json"), "schema_version": "2.0"})
    path = tmp_path / "agent.json"
    path.write_text(DEFINITION.model_dump_json(), encoding="utf-8")
    assert load_definition_file(path) == DEFINITION


def test_the_loader_requires_the_csv_documents_on_disk(tmp_path):
    from app.services.ingestion.document_storage import DocumentStorage

    definition = build_definition()
    definition.knowledge_base.documents = [
        KnowledgeBaseDocumentRef(document_id="doc_0123456789ab", filename="parts.csv", sha256="0" * 64, file_type="csv")]
    loader = AgentLoader(DocumentStorage(tmp_path), tmp_path, build_kb()[1], RuntimeSettings())
    with pytest.raises(ValidationFailedError, match="parts.csv .* is missing"):
        loader.tool_context(definition)


def test_a_turn_has_its_own_call_budget():
    recorder = TurnRecorder(max_calls=0)
    with pytest.raises(BudgetExceededError, match="chat turn"):
        recorder.before_call()
