"""Agent generation: requirements + grounded scope + tool audit -> AgentDefinition.

Steps:
1. Ask the LLM for a persona (role + guidelines), with semantic checks: no
   unsupported or refused topic may be presented as something the agent
   helps with, no "use general knowledge" guidance, same writing system.
2. Assemble the system prompt from named sections (prompt_generator.py).
3. Fill every policy from approved data: the refusal policy, citation policy,
   output contract and knowledge-base configuration.
4. Validate the whole definition with Pydantic.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.models.base import utcnow
from app.schemas.agent_definition import (
    AgentDefinition,
    CitationPolicy,
    GenerationInfo,
    KnowledgeBaseConfig,
    OutputContract,
    PersonaDraft,
    RefusalPolicy,
    SelectedTool,
    ToolDecision,
)
from app.schemas.groundability import GroundedScope
from app.schemas.ingestion import ChunkingConfig
from app.schemas.requirements import RequirementsDocument
from app.schemas.retrieval import RetrievalConfig
from app.services.generation.prompt_generator import NOT_COVERED_MESSAGE, REFUSAL_MESSAGE, assemble, build_sections
from app.services.llm.output_checks import foreign_script_errors
from app.services.llm.prompts import render_prompt
from app.services.llm.structured import StructuredGenerator
from app.services.tools.registry import ToolRegistry

AGENT_GENERATION_PROMPT = "agent_generation_prompt"
_GENERAL_KNOWLEDGE = re.compile(r"general knowledge|your own knowledge|outside (of )?the documents|common knowledge", re.IGNORECASE)
_NEGATION = re.compile(r"\b(not|never|no|avoid|don't|cannot|can't|refuse|decline)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?;])\s+")


def persona_problems(draft: PersonaDraft, forbidden_topics: list[str], reference: str) -> list[str]:
    problems = []
    texts = [("role_description", draft.role_description)] + [
        (f"answering_guidelines[{i}]", g) for i, g in enumerate(draft.answering_guidelines)
    ]
    for name, text in texts:
        # Judge sentence by sentence: "I do not give legal advice" is fine,
        # "I help with legal advice" is not.
        for sentence in _SENTENCE.split(text):
            affirmative = not _NEGATION.search(sentence)
            lowered = sentence.lower()
            for topic in forbidden_topics:
                if affirmative and topic.lower() in lowered:
                    problems.append(f"{name}: offers help with '{topic}', which the assistant must not answer; remove it")
            if affirmative and _GENERAL_KNOWLEDGE.search(sentence):
                problems.append(f"{name}: must not suggest answering from general knowledge")
    return problems + foreign_script_errors(texts, reference)


@dataclass(frozen=True)
class GenerationInputs:
    agent_id: str
    run_id: str
    requirements: RequirementsDocument
    scope: GroundedScope
    knowledge_base: KnowledgeBaseConfig
    chunking: ChunkingConfig
    retrieval: RetrievalConfig
    tool_audit: list[ToolDecision]


class AgentGenerator:
    def __init__(self, generator: StructuredGenerator, registry: ToolRegistry, *, temperature: float, seed: int) -> None:
        self.generator = generator
        self.registry = registry
        self.temperature = temperature
        self.seed = seed

    def generate(self, inputs: GenerationInputs) -> AgentDefinition:
        req, scope = inputs.requirements, inputs.scope
        answerable = scope.answerable_topics + [p.topic for p in scope.partially_answerable]
        prompt = render_prompt(
            AGENT_GENERATION_PROMPT,
            agent_name=req.agent_name,
            purpose=req.purpose,
            audience=", ".join(req.audience),
            tone=req.tone,
            answerable=", ".join(answerable) or "(none)",
            output_format=req.output_format,
        )
        forbidden = scope.unsupported_topics + req.must_refuse_topics
        reference = f"{req.purpose}\n{prompt.user}"
        persona = self.generator.generate(prompt, PersonaDraft, check=lambda d: persona_problems(d, forbidden, reference))

        tools = [
            SelectedTool(**self.registry.get(d.tool_id).spec()) for d in inputs.tool_audit if d.selected
        ]
        refusal = RefusalPolicy(
            must_refuse_topics=req.must_refuse_topics,
            unsupported_topics=scope.unsupported_topics,
            refusal_message=REFUSAL_MESSAGE,
            not_covered_message=NOT_COVERED_MESSAGE,
        )
        citations = CitationPolicy()
        output = OutputContract(requester_format=req.output_format)
        sections = build_sections(req, scope, persona, tools, refusal, citations, output)

        return AgentDefinition(
            agent_id=inputs.agent_id,
            version=1,
            name=req.agent_name,
            source_run_id=inputs.run_id,
            created_at=utcnow(),
            purpose=req.purpose,
            audience=req.audience,
            tone=req.tone,
            scope=req.scope,
            answerable_topics=scope.answerable_topics,
            partially_answerable=scope.partially_answerable,
            refusal_policy=refusal,
            knowledge_base=inputs.knowledge_base,
            chunking=inputs.chunking,
            retrieval=inputs.retrieval,
            tools=tools,
            tool_audit=inputs.tool_audit,
            output_contract=output,
            citation_policy=citations,
            groundability_restrictions=scope.restrictions,
            prompt_sections=sections,
            system_prompt=assemble(sections),
            generation=GenerationInfo(
                model=self.generator.model, prompt_name=prompt.name, prompt_version=prompt.version,
                temperature=self.temperature, seed=self.seed, generated_at=utcnow(),
            ),
        )
