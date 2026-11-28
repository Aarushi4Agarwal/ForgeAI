"""FastAPI dependency providers.

Routes ask for collaborators (settings, DB session, LLM client, managers)
through these functions, so tests can swap any of them with
``app.dependency_overrides``.
"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.orchestration.state_manager import RunStateManager
from app.repositories.run_repository import RunRepository
from app.schemas.ingestion import ChunkingConfig
from app.services.ingestion.document_service import DocumentService
from app.services.ingestion.document_storage import DocumentStorage
from app.services.llm.ollama_client import OllamaClient
from app.services.reporting.artifact_manager import ArtifactManager

SettingsDep = Annotated[Settings, Depends(get_settings)]
DbSession = Annotated[Session, Depends(get_db)]


def get_ollama_client(settings: SettingsDep) -> OllamaClient:
    return OllamaClient(
        settings.ollama_base_url,
        timeout_seconds=settings.llm_timeout_seconds,
        health_timeout_seconds=settings.llm_health_timeout_seconds,
    )


def get_artifact_manager(settings: SettingsDep) -> ArtifactManager:
    return ArtifactManager(settings.runs_dir)


def get_run_repository(session: DbSession) -> RunRepository:
    return RunRepository(session)


OllamaClientDep = Annotated[OllamaClient, Depends(get_ollama_client)]
ArtifactManagerDep = Annotated[ArtifactManager, Depends(get_artifact_manager)]
RunRepositoryDep = Annotated[RunRepository, Depends(get_run_repository)]


def get_document_service(session: DbSession, settings: SettingsDep) -> DocumentService:
    return DocumentService(
        session,
        DocumentStorage(settings.uploads_dir),
        max_upload_bytes=settings.max_upload_bytes,
        chunking=ChunkingConfig(
            chunk_size=settings.default_chunk_size,
            chunk_overlap=settings.default_chunk_overlap,
            csv_rows_per_chunk=settings.default_csv_rows_per_chunk,
        ),
    )


DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]


def get_state_manager(session: DbSession, artifacts: ArtifactManagerDep) -> RunStateManager:
    return RunStateManager(session, artifacts)


StateManagerDep = Annotated[RunStateManager, Depends(get_state_manager)]
