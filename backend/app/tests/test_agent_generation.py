"""Tool Fit Audit, system prompt assembly, persona checks, agent generator, agent API."""

import pytest

from app.models.base import utcnow
from app.schemas.agent_definition import AgentDefinition, KnowledgeBaseConfig, PersonaDraft
from app.schemas.groundability import GroundedScope, PartialTopic
from app.schemas.ingestion import ChunkingConfig
from app.schemas.requirements import RequirementsDocument
from app.schemas.retrieval import RetrievalConfig
from app.services.generation.agent_generator import AgentGenerator, GenerationInputs, persona_problems
from app.services.generation.prompt_generator import NOT_COVERED_MESSAGE, SECTION_TITLES
from app.services.generation.tool_selector import SelectionInput, audit_tools
from app.services.llm.structured import StructuredGenerator
from app.services.tools.registry import ToolRegistry
from app.tests.fakes import AGENT_GENERATION, PERSONA, REQUIREMENTS_DOC, ScriptedLLM

HR_BRIEF = ("Build an assistant that answers HR policy questions for shore staff, explains leave policies, "
            "attendance requirements, employee benefits, and escalation procedures.")
PROCUREMENT_BRIEF = ("Build an assistant that helps procurement staff identify ship spare parts, compare supplier "
                     "information, check catalogue specifications, and explain procurement constraints.")
CATALOGUE = [("catalogue.csv", ["part_number", "description", "supplier", "unit_price_usd"], True)]


def _decisions(text, csvs=(), numbers=True):
    return {d.tool_id: d for d in audit_tools(SelectionInput(text, list(csvs), numbers), ToolRegistry())}


# --- Tool Fit Audit ---------------------------------------------------------------------


def test_hr_assistant_gets_no_tools_and_every_exclusion_is_explained():
    decisions = _decisions(HR_BRIEF)
    assert not any(d.selected for d in decisions.values())
    assert set(decisions) == {"csv_lookup", "calculator", "weather", "current_date"}
    assert all(d.rationale for d in decisions.values())
    assert "weather" in decisions["weather"].rationale


def test_procurement_assistant_gets_csv_lookup_and_calculator_with_evidence():
    decisions = _decisions(PROCUREMENT_BRIEF, CATALOGUE)
    assert decisions["csv_lookup"].selected and "catalogue.csv" in decisions["csv_lookup"].evidence[0]
    assert decisions["calculator"].selected
    assert any("'compare'" in e for e in decisions["calculator"].evidence)
    assert not decisions["weather"].selected and not decisions["current_date"].selected


def test_calculator_needs_numbers_as_well_as_wording():
    decision = _decisions("Compare the policies.", numbers=False)["calculator"]
    assert not decision.selected and "no numeric data" in decision.rationale


@pytest.mark.parametrize("text,tool", [
    ("Advise deck crews whether the weather allows cargo operations.", "weather"),
    ("Tell staff how many days remain until the leave request deadline.", "current_date"),
])
def test_explicit_needs_select_weather_and_date_tools(text, tool):
    assert _decisions(text)[tool].selected


def test_cue_matching_uses_word_boundaries():
    # "stormwater" must not trigger the weather tool; "totally" must not trigger "total".
    decisions = _decisions("Explain the stormwater drainage policy totally clearly.")
    assert not decisions["weather"].selected and not decisions["calculator"].selected


# --- persona checks ------------------------------------------------------------------------


def _persona(role, guidelines=("Lead with the direct answer.", "Quote exact numbers.", "Be concise always.")):
    return PersonaDraft(role_description=role, answering_guidelines=list(guidelines))


def test_persona_may_not_offer_refused_or_unsupported_topics():
    draft = _persona("You are the HR assistant and you help with benefits details and leave questions for staff.")
    problems = persona_problems(draft, ["Benefits details"], "English")
    assert any("Benefits details" in p for p in problems)


def test_persona_may_decline_a_refused_topic():
    draft = _persona("You are the HR assistant for shore staff. You do not give legal advice under any circumstances.")
    assert persona_problems(draft, ["legal advice"], "English") == []


def test_persona_may_not_suggest_general_knowledge():
    draft = _persona("You are the HR assistant for shore staff and their managers in the company.",
                     ["Use general knowledge when documents are silent.", "Lead with the answer.", "Be concise."])
    assert any("general knowledge" in p for p in persona_problems(draft, [], "English"))


# --- generator -----------------------------------------------------------------------------


@pytest.fixture
def inputs():
    requirements = RequirementsDocument(**REQUIREMENTS_DOC)
    scope = GroundedScope(
        answerable_topics=["Annual leave entitlement"],
        partially_answerable=[PartialTopic(topic="Escalation procedure", caveat="Answer only what the documents state.")],
        unsupported_topics=["Sick leave"],
        restrictions=["Answer only from the provided documents",
                      "The documents do not cover 'Sick leave'. If asked about it, say so."],
    )
    audit = audit_tools(SelectionInput(HR_BRIEF, [], True), ToolRegistry())
    return GenerationInputs(
        agent_id="agt_000000000001", run_id="run_20260101_000000_aaaaaa", requirements=requirements, scope=scope,
        knowledge_base=KnowledgeBaseConfig(knowledge_base_id="kb_x", embedding_model="m", documents=[], chunk_count=5),
        chunking=ChunkingConfig(), retrieval=RetrievalConfig(), tool_audit=audit,
    )


def _generate(inputs, *responses):
    llm = ScriptedLLM({AGENT_GENERATION: list(responses)})
    return AgentGenerator(StructuredGenerator(llm, model="qwen2.5:3b"), ToolRegistry(), temperature=0.2, seed=42).generate(inputs), llm


def test_definition_is_valid_and_safety_sections_come_from_approved_data(inputs):
    definition, llm = _generate(inputs, PERSONA)
    AgentDefinition.model_validate(definition.model_dump(mode="json"))  # round-trips as JSON

    sections = definition.prompt_sections
    assert list(sections) == list(SECTION_TITLES)                          # fixed, named, ordered
    assert "Legal advice" in sections["refusals"]                           # from requirements
    assert "Sick leave" in sections["not_covered"] and NOT_COVERED_MESSAGE in sections["not_covered"]
    assert "Sick leave" not in sections["answerable_scope"]                 # guard enforced
    assert "Escalation procedure" in sections["caveats"]
    # Each topic rule appears once (own section), not again under grounding rules...
    assert definition.system_prompt.count("'Sick leave'") + definition.system_prompt.count("- Sick leave") == 1
    assert "Answer only from the provided documents" in sections["grounding_rules"]  # requester constraint kept
    # ...while the definition still records every restriction for auditing.
    assert definition.groundability_restrictions == inputs.scope.restrictions
    assert "You have no tools" in sections["tools"]
    assert sections["role"] == PERSONA["role_description"]                  # only the persona is LLM-written
    assert definition.system_prompt.startswith("## Role\n")
    assert definition.refusal_policy.unsupported_topics == ["Sick leave"]
    assert definition.tools == [] and len(definition.tool_audit) == 4
    assert definition.generation.prompt_name == "agent_generation_prompt"
    # The model is told which topics are answerable (supported + partial), never the unsupported ones.
    user_prompt = llm.calls[0]["messages"][1].content
    assert "Annual leave entitlement, Escalation procedure" in user_prompt and "Sick leave" not in user_prompt


def test_persona_offering_an_unsupported_topic_is_retried(inputs):
    bad = dict(PERSONA, role_description="You are the HR assistant. You help staff with sick leave and annual leave questions every day.")
    definition, llm = _generate(inputs, bad, PERSONA)
    assert definition.prompt_sections["role"] == PERSONA["role_description"]
    assert "Sick leave" in llm.calls[1]["messages"][-1].content


# --- API -----------------------------------------------------------------------------------


def test_agents_api_lists_details_and_serves_definitions(make_client, db_session, inputs):
    from app.models.agent import Agent, AgentVersion
    from app.models.factory_run import FactoryRun

    definition, _ = _generate(inputs, PERSONA)
    db_session.add(FactoryRun(id=inputs.run_id, title="t", brief="b"))
    agent = Agent(id=inputs.agent_id, run_id=inputs.run_id, name=definition.name)
    agent.versions.append(AgentVersion(version=1, definition=definition.model_dump(mode="json"),
                                       system_prompt=definition.system_prompt, change_summary="Initial generation"))
    db_session.add(agent)
    db_session.commit()

    with make_client() as client:
        listed = client.get("/api/agents").json()["items"]
        assert listed[0]["agent_id"] == inputs.agent_id and listed[0]["tools"] == [] and listed[0]["answerable_topics"] == 2

        detail = client.get(f"/api/agents/{inputs.agent_id}").json()
        assert detail["versions"][0]["change_summary"] == "Initial generation"

        body = client.get(f"/api/agents/{inputs.agent_id}/definition").json()
        assert body["system_prompt"] == definition.system_prompt

        download = client.get(f"/api/agents/{inputs.agent_id}/definition", params={"download": True})
        assert f'filename="{inputs.agent_id}_v1.json"' in download.headers["content-disposition"]

        assert client.get(f"/api/agents/{inputs.agent_id}/definition", params={"version": 2}).status_code == 404
        assert client.get("/api/agents/agt_missing").status_code == 404
        assert [t["tool_id"] for t in client.get("/api/tools").json()["items"]] == ["csv_lookup", "calculator", "weather", "current_date"]
