"""Stage 04: Agent Generation (tool fit audit + agent definition + version 1)."""

from __future__ import annotations

import re

import pandas as pd

from app.core.exceptions import ExecutionError
from app.core.ids import new_id
from app.models.agent import Agent, AgentVersion
from app.models.enums import AgentStatus, DocumentType, StageKey
from app.orchestration.context import (
    AGENT_DEFINITION,
    AGENT_SYSTEM_PROMPT,
    AGENT_VERSION_TEMPLATE,
    GROUNDED_SCOPE,
    REQUIREMENTS,
    JobContext,
)
from app.orchestration.pipeline import StageResult
from app.repositories.agent_repository import AgentRepository
from app.repositories.document_repository import DocumentRepository
from app.schemas.agent_definition import KnowledgeBaseConfig, KnowledgeBaseDocumentRef
from app.schemas.groundability import GroundedScope
from app.schemas.requirements import RequirementsDocument
from app.schemas.retrieval import RetrievalConfig
from app.services.generation.agent_generator import AgentGenerator, GenerationInputs
from app.services.generation.tool_selector import SelectionInput, audit_tools
from app.services.ingestion.document_storage import DocumentStorage
from app.services.retrieval.knowledge_base import KnowledgeBaseService
from app.services.tools.csv_lookup import load_csv
from app.services.tools.registry import ToolRegistry

_DIGIT = re.compile(r"\d")


def _has_numeric_column(frame: pd.DataFrame) -> bool:
    for column in frame.columns:
        values = frame[column].str.replace(",", "", regex=False).str.strip()
        values = values[values != ""]
        if len(values) and pd.to_numeric(values, errors="coerce").notna().all():
            return True
    return False


def run_agent_generation_stage(ctx: JobContext) -> StageResult:
    settings = ctx.deps.settings
    run_id = ctx.run_id
    run = ctx.state.runs.get_or_raise(run_id)
    agents = AgentRepository(ctx.session)
    if agents.get_for_run(run_id) is not None:
        raise ExecutionError("An agent already exists for this run; stage 04 cannot run twice.")

    requirements = RequirementsDocument.model_validate(ctx.artifacts.read_json(run_id, REQUIREMENTS))
    scope = GroundedScope.model_validate(ctx.artifacts.read_json(run_id, GROUNDED_SCOPE))
    storage = DocumentStorage(settings.uploads_dir)
    kb = KnowledgeBaseService(storage, settings.indexes_dir, ctx.deps.embedder).load(run.knowledge_base_id or "")
    documents = DocumentRepository(ctx.session).list_for_run(run_id)

    # --- Tool Fit Audit ------------------------------------------------------
    csv_documents = []
    for doc in documents:
        if doc.file_type == DocumentType.CSV:
            frame = load_csv(storage.original_path(doc.id, DocumentType.CSV))
            csv_documents.append((doc.filename, list(frame.columns), _has_numeric_column(frame)))
    has_numbers = any(_DIGIT.search(storage.load_extraction(d.id).full_text) for d in documents)
    requester_text = "\n".join([run.brief, *(str(v) for v in requirements.model_dump().values())])
    registry = ToolRegistry()
    audit = audit_tools(SelectionInput(requester_text, csv_documents, has_numbers), registry)
    for decision in audit:
        ctx.state.events.log(
            run_id, "tool_decision",
            f"Tool '{decision.tool_id}' {'selected' if decision.selected else 'excluded'}: {decision.rationale}",
            stage=StageKey.AGENT_GENERATION, payload=decision.model_dump(),
        )

    # --- Definition ------------------------------------------------------------
    agent_id = new_id("agt")
    definition = AgentGenerator(
        ctx.generator(), registry, temperature=settings.llm_temperature, seed=settings.llm_seed
    ).generate(
        GenerationInputs(
            agent_id=agent_id,
            run_id=run_id,
            requirements=requirements,
            scope=scope,
            knowledge_base=KnowledgeBaseConfig(
                knowledge_base_id=kb.kb_id,
                embedding_model=kb.manifest.embedding_model,
                documents=[
                    KnowledgeBaseDocumentRef(document_id=d.id, filename=d.filename, sha256=d.sha256, file_type=d.file_type.value)
                    for d in documents
                ],
                chunk_count=kb.manifest.chunk_count,
            ),
            chunking=kb.manifest.chunking,
            retrieval=RetrievalConfig(top_k=settings.default_top_k, min_score=settings.default_min_score),
            tool_audit=audit,
        )
    )

    # --- Persist: DB rows + artifacts (definition is immutable per version) ------
    agent = agents.add(Agent(id=agent_id, run_id=run_id, name=definition.name, current_version=1, status=AgentStatus.DRAFT))
    agent.versions.append(
        AgentVersion(version=1, definition=definition.model_dump(mode="json"), system_prompt=definition.system_prompt,
                     change_summary=definition.change_summary)
    )
    ctx.session.commit()
    ctx.artifacts.write_json(run_id, AGENT_DEFINITION, definition)
    ctx.artifacts.write_json(run_id, AGENT_VERSION_TEMPLATE.format(version=1), definition)
    ctx.artifacts.write_text(run_id, AGENT_SYSTEM_PROMPT, definition.system_prompt + "\n")

    selected = [t.tool_id for t in definition.tools]
    return StageResult(
        output_artifact=AGENT_DEFINITION,
        summary=f"{definition.name} v1 ({agent_id}): tools {', '.join(selected) or 'none'}; "
        f"{len(definition.answerable_topics)} answerable, {len(definition.refusal_policy.unsupported_topics)} not covered",
    )
