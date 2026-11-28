"""Shared pytest fixtures.

Tests are deterministic and never need a running LLM: the Ollama client is
replaced through FastAPI dependency overrides. Every test gets a freshly
created schema in an isolated temporary database, and a private artifacts
directory.
"""

import os
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

# Must run before `app` is imported: the engine and settings read these.
_TEST_DIR = Path(tempfile.mkdtemp(prefix="forgeai-test-"))
os.environ["FORGE_DATABASE_URL"] = f"sqlite:///{(_TEST_DIR / 'test.db').as_posix()}"
os.environ["FORGE_ARTIFACTS_DIR"] = str(_TEST_DIR / "artifacts")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app.models  # noqa: E402,F401  (register models)
from app.api.dependencies import get_embedder, get_embedding_probe, get_job_runner, get_ollama_client  # noqa: E402
from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.orchestration.jobs import InlineJobRunner  # noqa: E402
from app.orchestration.state_manager import RunStateManager  # noqa: E402
from app.services.llm.ollama_client import OllamaHealth  # noqa: E402
from app.services.reporting.artifact_manager import ArtifactManager  # noqa: E402
from app.tests.fakes import HashingEmbedder, ScriptedLLM  # noqa: E402


@pytest.fixture(autouse=True)
def reset_database() -> Iterator[None]:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def db_session() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def artifacts(tmp_path: Path) -> ArtifactManager:
    return ArtifactManager(tmp_path / "runs")


@pytest.fixture
def state_manager(db_session: Session, artifacts: ArtifactManager) -> RunStateManager:
    return RunStateManager(db_session, artifacts)


@pytest.fixture
def test_embedder() -> HashingEmbedder:
    return HashingEmbedder()


@pytest.fixture
def scripted_llm() -> ScriptedLLM:
    return ScriptedLLM()


@pytest.fixture
def make_client(test_embedder: HashingEmbedder, scripted_llm: ScriptedLLM) -> Iterator[Callable[..., TestClient]]:
    """Factory: TestClient with deterministic LLM/embedding doubles and inline jobs."""

    def _make(health: OllamaHealth | None = None, *, embedding_cached: bool = True) -> TestClient:
        if health is not None:
            scripted_llm._health = health
        app.dependency_overrides[get_ollama_client] = lambda: scripted_llm
        app.dependency_overrides[get_embedding_probe] = lambda: (lambda _model: embedding_cached)
        app.dependency_overrides[get_embedder] = lambda: test_embedder
        app.dependency_overrides[get_job_runner] = lambda: InlineJobRunner()
        return TestClient(app)

    yield _make
    app.dependency_overrides.clear()
