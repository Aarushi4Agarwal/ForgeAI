"""System health report.

Overall status rules:
  * ``down``     – the database is unusable (nothing can be persisted).
  * ``degraded`` – the API works but the LLM runtime, an LLM model or the
                   embedding model is missing, so model-dependent factory
                   stages cannot start (or would first need a download).
  * ``ok``       – everything required for a factory run is available.
"""

from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.database import check_database
from app.schemas.health import ComponentStatus, HealthResponse, HealthState, RuntimeConfiguration
from app.services.llm.ollama_client import OllamaClient, OllamaHealth


def _database_status() -> ComponentStatus:
    try:
        check_database()
        return ComponentStatus(name="database", status="ok", detail="SQLite reachable.")
    except SQLAlchemyError as exc:
        return ComponentStatus(
            name="database",
            status="down",
            detail=f"Database query failed: {type(exc).__name__}",
            action="Check FORGE_DATABASE_URL and that the backend directory is writable.",
        )


def _runtime_status(settings: Settings, health: OllamaHealth) -> ComponentStatus:
    if health.reachable:
        return ComponentStatus(
            name="llm_runtime",
            status="ok",
            detail=f"Ollama reachable at {settings.ollama_base_url} "
            f"({len(health.available_models)} model(s) pulled).",
        )
    return ComponentStatus(
        name="llm_runtime",
        status="degraded",
        detail=f"Ollama is not reachable at {settings.ollama_base_url}. {health.error or ''}".strip(),
        action="Install Ollama from https://ollama.com/download, then run `ollama serve` "
        "(or start the Ollama desktop app).",
    )


def _model_status(component: str, model: str, health: OllamaHealth) -> ComponentStatus:
    if not health.reachable:
        return ComponentStatus(
            name=component,
            status="degraded",
            detail=f"Cannot verify model '{model}' while the runtime is unreachable.",
            action="Start Ollama first.",
        )
    if health.has_model(model):
        return ComponentStatus(name=component, status="ok", detail=f"Model '{model}' is available.")
    return ComponentStatus(
        name=component,
        status="degraded",
        detail=f"Model '{model}' has not been pulled.",
        action=f"Run `ollama pull {model}`.",
    )


def _embedding_status(settings: Settings, is_available: Callable[[str], bool]) -> ComponentStatus:
    model = settings.embedding_model
    if is_available(model):
        return ComponentStatus(
            name="embedding_model", status="ok", detail=f"'{model}' is cached locally; it loads on first use."
        )
    return ComponentStatus(
        name="embedding_model",
        status="degraded",
        detail=f"'{model}' is not in the local cache; the first index build would download it (~90 MB).",
        action="Run `python -m app.scripts.download_models` from backend/.",
    )


def _overall(components: list[ComponentStatus]) -> HealthState:
    states = {c.status for c in components}
    if "down" in states:
        return "down"
    if "degraded" in states:
        return "degraded"
    return "ok"


def build_health_report(
    settings: Settings, ollama: OllamaClient, embedding_available: Callable[[str], bool]
) -> HealthResponse:
    llm_health = ollama.health()
    components = [
        ComponentStatus(name="api", status="ok", detail="FastAPI is serving requests."),
        _database_status(),
        _runtime_status(settings, llm_health),
        _model_status("llm_model", settings.llm_model, llm_health),
    ]
    if settings.judge_model != settings.llm_model:
        components.append(_model_status("judge_model", settings.judge_model, llm_health))
    components.append(_embedding_status(settings, embedding_available))

    return HealthResponse(
        status=_overall(components),
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        checked_at=datetime.now(timezone.utc),
        components=components,
        configuration=RuntimeConfiguration(
            llm_provider=settings.llm_provider,
            ollama_base_url=settings.ollama_base_url,
            llm_model=settings.llm_model,
            judge_model=settings.judge_model,
            embedding_model=settings.embedding_model,
            max_upload_mb=settings.max_upload_mb,
        ),
    )
