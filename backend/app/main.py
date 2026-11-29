"""ForgeAI FastAPI application entry point.

Run with:  uvicorn app.main:app --reload --port 8000   (from backend/)
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import agents, chat, documents, evaluations, factory, health, optimization, reports, retrieval
from app.core.config import get_settings
from app.core.database import init_database
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, get_logger

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.runs_dir.mkdir(parents=True, exist_ok=True)
    init_database()
    # Jobs run in this process; any run still marked busy was interrupted.
    from app.core.database import SessionLocal
    from app.orchestration.recovery import recover_interrupted_runs
    from app.services.reporting.artifact_manager import ArtifactManager

    recover_interrupted_runs(SessionLocal, ArtifactManager(settings.runs_dir))
    logger.info(
        "ForgeAI backend started",
        extra={"context": {"version": settings.app_version, "llm_model": settings.llm_model}},
    )
    yield
    # Stop accepting background jobs; queued (not yet started) jobs are cancelled.
    from app.api.dependencies import get_job_runner

    runner = get_job_runner()
    if hasattr(runner, "shutdown"):
        runner.shutdown()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="The Agent That Builds Agents — autonomous agent engineering & evaluation.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(factory.router)
    app.include_router(documents.router)
    app.include_router(retrieval.router)
    app.include_router(agents.router)
    app.include_router(evaluations.router)
    app.include_router(optimization.router)
    app.include_router(chat.router)
    app.include_router(reports.router)
    return app


app = create_app()
