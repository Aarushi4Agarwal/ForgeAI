"""FastAPI dependency providers.

Routes ask for collaborators (settings, DB session, LLM client, embedder,
services) through these functions, so tests can swap any of them with
``app.dependency_overrides``.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import SessionLocal, get_db
from app.orchestration.context import FactoryDeps
from app.orchestration.factory import FactoryService
from app.orchestration.jobs import JobRunner, ThreadJobRunner
from app.orchestration.state_manager import RunStateManager
from app.repositories.agent_repository import AgentRepository
from app.repositories.run_repository import RunRepository
from app.schemas.ingestion import ChunkingConfig
from app.services.evaluation.queries import EvaluationQueries
from app.services.optimization.queries import OptimizationQueries
from app.services.ingestion.document_service import DocumentService
from app.services.ingestion.document_storage import DocumentStorage
from app.services.llm.ollama_client import OllamaClient
from app.services.reporting.artifact_manager import ArtifactManager
from app.services.retrieval.embeddings import Embedder, get_sentence_transformer, is_model_cached
from app.services.retrieval.knowledge_base import KnowledgeBaseService
from app.services.retrieval.search_service import SearchService
from app.services.tools.registry import ToolRegistry

SettingsDep = Annotated[Settings, Depends(get_settings)]
DbSession = Annotated[Session, Depends(get_db)]


# --- infrastructure -------------------------------------------------------


def get_ollama_client(settings: SettingsDep) -> OllamaClient:
    return OllamaClient(
        settings.ollama_base_url,
        timeout_seconds=settings.llm_timeout_seconds,
        health_timeout_seconds=settings.llm_health_timeout_seconds,
    )


def get_embedder(settings: SettingsDep) -> Embedder:
    return get_sentence_transformer(settings.embedding_model, settings.embedding_device, settings.embedding_batch_size)


def get_embedding_probe() -> Callable[[str], bool]:
    """Checks whether an embedding model is available locally (no download)."""
    return is_model_cached


def get_artifact_manager(settings: SettingsDep) -> ArtifactManager:
    return ArtifactManager(settings.runs_dir)


def get_document_storage(settings: SettingsDep) -> DocumentStorage:
    return DocumentStorage(settings.uploads_dir)


def default_chunking(settings: Settings) -> ChunkingConfig:
    return ChunkingConfig(
        chunk_size=settings.default_chunk_size,
        chunk_overlap=settings.default_chunk_overlap,
        csv_rows_per_chunk=settings.default_csv_rows_per_chunk,
    )


OllamaClientDep = Annotated[OllamaClient, Depends(get_ollama_client)]
EmbedderDep = Annotated[Embedder, Depends(get_embedder)]
EmbeddingProbeDep = Annotated[Callable[[str], bool], Depends(get_embedding_probe)]
ArtifactManagerDep = Annotated[ArtifactManager, Depends(get_artifact_manager)]
DocumentStorageDep = Annotated[DocumentStorage, Depends(get_document_storage)]


# --- repositories & services ----------------------------------------------


def get_run_repository(session: DbSession) -> RunRepository:
    return RunRepository(session)


def get_document_service(session: DbSession, settings: SettingsDep, storage: DocumentStorageDep) -> DocumentService:
    return DocumentService(
        session, storage, max_upload_bytes=settings.max_upload_bytes, chunking=default_chunking(settings)
    )


def get_knowledge_base_service(
    settings: SettingsDep, storage: DocumentStorageDep, embedder: EmbedderDep
) -> KnowledgeBaseService:
    return KnowledgeBaseService(storage, settings.indexes_dir, embedder)


RunRepositoryDep = Annotated[RunRepository, Depends(get_run_repository)]


def get_agent_repository(session: DbSession) -> AgentRepository:
    return AgentRepository(session)


def get_tool_registry() -> ToolRegistry:
    return ToolRegistry()


AgentRepositoryDep = Annotated[AgentRepository, Depends(get_agent_repository)]
ToolRegistryDep = Annotated[ToolRegistry, Depends(get_tool_registry)]
DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]
KnowledgeBaseServiceDep = Annotated[KnowledgeBaseService, Depends(get_knowledge_base_service)]


def get_search_service(
    session: DbSession, settings: SettingsDep, knowledge_bases: KnowledgeBaseServiceDep
) -> SearchService:
    return SearchService(session, knowledge_bases, default_chunking(settings))


def get_state_manager(session: DbSession, artifacts: ArtifactManagerDep) -> RunStateManager:
    return RunStateManager(session, artifacts)


def get_evaluation_queries(session: DbSession, artifacts: ArtifactManagerDep) -> EvaluationQueries:
    session.expire_all()  # results are committed by the background job's own session
    return EvaluationQueries(session, artifacts)


EvaluationQueriesDep = Annotated[EvaluationQueries, Depends(get_evaluation_queries)]


def get_optimization_queries(session: DbSession, artifacts: ArtifactManagerDep) -> OptimizationQueries:
    session.expire_all()
    return OptimizationQueries(session, artifacts)


OptimizationQueriesDep = Annotated[OptimizationQueries, Depends(get_optimization_queries)]
SearchServiceDep = Annotated[SearchService, Depends(get_search_service)]
StateManagerDep = Annotated[RunStateManager, Depends(get_state_manager)]


# --- factory orchestration --------------------------------------------------

_job_runner = ThreadJobRunner(max_workers=2)


def get_job_runner() -> JobRunner:
    """Process-wide background runner (overridden with InlineJobRunner in tests)."""
    return _job_runner


def get_factory_deps(settings: SettingsDep, llm: OllamaClientDep, embedder: EmbedderDep) -> FactoryDeps:
    return FactoryDeps(settings=settings, session_factory=SessionLocal, llm=llm, embedder=embedder)


def get_factory_service(
    session: DbSession,
    deps: Annotated[FactoryDeps, Depends(get_factory_deps)],
    runner: Annotated[JobRunner, Depends(get_job_runner)],
) -> FactoryService:
    return FactoryService(session, deps, runner)


FactoryServiceDep = Annotated[FactoryService, Depends(get_factory_service)]
