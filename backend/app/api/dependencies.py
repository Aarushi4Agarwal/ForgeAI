"""FastAPI dependency providers.

Routes ask for collaborators (settings, LLM client, DB session) through these
functions, so tests can swap any of them with ``app.dependency_overrides``.
"""

from typing import Annotated

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.services.llm.ollama_client import OllamaClient

SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_ollama_client(settings: SettingsDep) -> OllamaClient:
    return OllamaClient(
        settings.ollama_base_url,
        timeout_seconds=settings.llm_timeout_seconds,
        health_timeout_seconds=settings.llm_health_timeout_seconds,
    )


OllamaClientDep = Annotated[OllamaClient, Depends(get_ollama_client)]
