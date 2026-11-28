"""Shared pytest fixtures.

Tests are deterministic and never need a running LLM: the Ollama client is
replaced through FastAPI dependency overrides, and every test session uses an
isolated temporary database and artifacts directory.
"""

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

# Must run before `app` is imported: the engine and settings read these.
_TEST_DIR = Path(tempfile.mkdtemp(prefix="forgeai-test-"))
os.environ["FORGE_DATABASE_URL"] = f"sqlite:///{(_TEST_DIR / 'test.db').as_posix()}"
os.environ["FORGE_ARTIFACTS_DIR"] = str(_TEST_DIR / "artifacts")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api.dependencies import get_ollama_client  # noqa: E402
from app.main import app  # noqa: E402
from app.services.llm.ollama_client import OllamaHealth  # noqa: E402


class FakeOllamaClient:
    """Stands in for OllamaClient with a fixed health result."""

    def __init__(self, health: OllamaHealth) -> None:
        self._health = health

    def health(self) -> OllamaHealth:
        return self._health


@pytest.fixture
def make_client() -> Iterator:
    """Factory: build a TestClient whose Ollama probe returns `health`."""

    def _make(health: OllamaHealth) -> TestClient:
        app.dependency_overrides[get_ollama_client] = lambda: FakeOllamaClient(health)
        return TestClient(app)

    yield _make
    app.dependency_overrides.clear()
