"""Shared builders for evaluation tests: a two-document hashed KB and a real generated definition."""

from __future__ import annotations

from app.models.base import utcnow
from app.schemas.agent_definition import AgentDefinition, KnowledgeBaseConfig
from app.schemas.groundability import GroundedScope, PartialTopic
from app.schemas.ingestion import Chunk, ChunkingConfig, ExtractedDocument, Segment
from app.schemas.requirements import RequirementsDocument
from app.schemas.retrieval import KnowledgeBaseManifest, RetrievalConfig
from app.services.generation.agent_generator import AgentGenerator, GenerationInputs
from app.services.generation.tool_selector import SelectionInput, audit_tools
from app.services.ingestion.chunker import chunk_document
from app.services.llm.structured import StructuredGenerator
from app.services.retrieval.embeddings import embedding_text
from app.services.retrieval.knowledge_base import KnowledgeBase
from app.services.retrieval.vector_store import FaissVectorStore
from app.services.tools.registry import ToolRegistry
from app.tests.fakes import AGENT_GENERATION, PERSONA, REQUIREMENTS_DOC, HashingEmbedder, ScriptedLLM

KB_ID = "kb_evaltest"

HR_SECTIONS = [
    ("Annual Leave", "Annual leave entitlement is 24 days per calendar year for shore staff."),
    ("Carry Over", "Up to 5 unused leave days may be carried over, except for staff on probation."),
    ("Escalation", "Escalation procedure: unresolved disputes go to the HR Business Partner within 10 days."),
]
TRAVEL_SECTIONS = [
    ("Travel Leave", "Travel days for crew joining a vessel do not count against annual leave days."),
    ("Expenses", "Travel expenses above 500 USD need approval from the department head."),
]


def build_chunks() -> list[Chunk]:
    def doc(document_id: str, filename: str, sections: list[tuple[str, str]]) -> list[Chunk]:
        extracted = ExtractedDocument(segments=[Segment(text=t, kind="section", section=s) for s, t in sections])
        return chunk_document(document_id, filename, extracted, ChunkingConfig())

    return doc("doc_hr0000000001", "hr_policy.docx", HR_SECTIONS) + doc("doc_tr0000000001", "travel.docx", TRAVEL_SECTIONS)


def build_kb(chunks: list[Chunk] | None = None) -> tuple[KnowledgeBase, HashingEmbedder]:
    embedder = HashingEmbedder()
    chunks = chunks or build_chunks()
    store = FaissVectorStore.build(chunks, embedder.embed([embedding_text(c) for c in chunks]))
    manifest = KnowledgeBaseManifest(kb_id=KB_ID, embedding_model=embedder.model_name, dimension=256,
                                     chunking=ChunkingConfig(), documents=[], chunk_count=len(chunks),
                                     created_at=utcnow(), build_seconds=0)
    return KnowledgeBase(manifest, store), embedder


def build_definition(retrieval: RetrievalConfig | None = None) -> AgentDefinition:
    scope = GroundedScope(
        answerable_topics=["Annual leave entitlement"],
        partially_answerable=[PartialTopic(topic="Escalation procedure", caveat="Answer only what the documents state.")],
        unsupported_topics=["Sick leave"],
        restrictions=["Answer only from the provided documents"],
    )
    inputs = GenerationInputs(
        agent_id="agt_000000000001", run_id="run_20260101_000000_aaaaaa",
        requirements=RequirementsDocument(**REQUIREMENTS_DOC), scope=scope,
        knowledge_base=KnowledgeBaseConfig(knowledge_base_id=KB_ID, embedding_model=HashingEmbedder.model_name, documents=[], chunk_count=5),
        chunking=ChunkingConfig(), retrieval=retrieval or RetrievalConfig(top_k=3, min_score=0.0),
        tool_audit=audit_tools(SelectionInput("HR policy assistant", [], True), ToolRegistry()),
    )
    llm = ScriptedLLM({AGENT_GENERATION: [PERSONA]})
    return AgentGenerator(StructuredGenerator(llm, model="qwen2.5:3b"), ToolRegistry(), temperature=0.2, seed=42).generate(inputs)


def load_agent(definition: AgentDefinition, kb: KnowledgeBase, tool_context=None):
    """A LoadedAgent without disk access (the loader's disk checks are tested separately)."""
    from app.services.runtime.agent_loader import LoadedAgent
    from app.services.tools.base import ToolContext

    return LoadedAgent(definition, kb, tool_context or ToolContext())


def executor_for(definition: AgentDefinition, kb: KnowledgeBase, embedder, generator, **settings):
    from app.services.runtime.agent_executor import AgentExecutor
    from app.services.runtime.agent_loader import RuntimeSettings

    return AgentExecutor(load_agent(definition, kb), embedder, generator, ToolRegistry(), RuntimeSettings(**settings))
