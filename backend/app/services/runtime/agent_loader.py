"""Load an agent definition from JSON into something runnable.

The runtime needs only three things, all named inside the definition:

1. the definition itself (validated against the ``AgentDefinition`` schema),
2. its knowledge base index (``knowledge_base.knowledge_base_id``),
3. the original files of its CSV documents (for the ``csv_lookup`` tool).

Nothing from the factory pipeline (runs, stages, evaluation data) is read.
That is what makes the runtime generic: any valid definition file, for
example one downloaded from ``GET /api/agents/{id}/definition?download=true``,
can be executed (see ``app/scripts/run_agent.py``).

Loading also verifies the definition against what is on disk. The index must
contain exactly the documents the definition lists, with the same SHA-256
hashes, so an agent can never silently answer from different documents than
the ones it was generated and evaluated on.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import ValidationFailedError
from app.models.enums import DocumentType
from app.schemas.agent_definition import SCHEMA_VERSION, AgentDefinition
from app.services.ingestion.document_storage import DocumentStorage
from app.services.retrieval.embeddings import Embedder
from app.services.retrieval.knowledge_base import KnowledgeBase, KnowledgeBaseService
from app.services.tools.base import CsvSource, ToolContext


@dataclass(frozen=True)
class RuntimeSettings:
    """Everything configurable about the runtime, in one place."""

    max_answer_tokens: int = 400
    timezone: str = "UTC"
    http_timeout_seconds: float = 10.0
    refusal_similarity: float = 0.55  # question vs must-refuse topic (MiniLM cosine)
    refusal_margin: float = 0.05  # ...and higher than the best answerable topic by this much
    max_tool_calls: int = 3
    contract_retries: int = 1
    weather_geocoding_url: str = "https://geocoding-api.open-meteo.com/v1/search"
    weather_forecast_url: str = "https://api.open-meteo.com/v1/forecast"

    @classmethod
    def from_settings(cls, s: Settings) -> RuntimeSettings:
        return cls(
            max_answer_tokens=s.agent_max_answer_tokens, timezone=s.tool_timezone,
            http_timeout_seconds=s.tool_http_timeout_seconds, refusal_similarity=s.runtime_refusal_similarity,
            refusal_margin=s.runtime_refusal_margin, max_tool_calls=s.runtime_max_tool_calls,
            contract_retries=s.runtime_contract_retries, weather_geocoding_url=s.weather_geocoding_url,
            weather_forecast_url=s.weather_forecast_url,
        )


@dataclass(frozen=True)
class LoadedAgent:
    definition: AgentDefinition
    knowledge_base: KnowledgeBase
    tool_context: ToolContext

    @property
    def allowed_tools(self) -> list[str]:
        return [t.tool_id for t in self.definition.tools]


def parse_definition(data: dict[str, Any] | str | bytes) -> AgentDefinition:
    """Validate raw JSON (text or already-parsed) as an agent definition."""
    try:
        raw = json.loads(data) if isinstance(data, (str, bytes)) else data
        definition = AgentDefinition.model_validate(raw)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValidationFailedError("This is not a valid agent definition.", details={"error": str(exc)[:1000]}) from exc
    if definition.schema_version.split(".")[0] != SCHEMA_VERSION.split(".")[0]:
        raise ValidationFailedError(
            f"Definition schema {definition.schema_version} is not supported (runtime supports {SCHEMA_VERSION}).",
        )
    return definition


def load_definition_file(path: Path) -> AgentDefinition:
    return parse_definition(Path(path).read_bytes())


def verify_knowledge_base(definition: AgentDefinition, kb: KnowledgeBase) -> None:
    expected = {d.document_id: d.sha256 for d in definition.knowledge_base.documents}
    actual = {d.document_id: d.sha256 for d in kb.manifest.documents}
    if expected != actual:
        raise ValidationFailedError(
            f"Knowledge base {kb.kb_id} does not contain exactly the documents this definition lists.",
            details={"definition": sorted(expected), "index": sorted(actual)},
        )
    if kb.manifest.embedding_model != definition.knowledge_base.embedding_model:
        raise ValidationFailedError(
            f"The definition expects embeddings from '{definition.knowledge_base.embedding_model}', "
            f"but the index was built with '{kb.manifest.embedding_model}'.",
        )


class AgentLoader:
    def __init__(self, storage: DocumentStorage, indexes_dir: Path, embedder: Embedder, settings: RuntimeSettings) -> None:
        self.storage = storage
        self.knowledge_bases = KnowledgeBaseService(storage, indexes_dir, embedder)
        self.settings = settings

    def load(self, definition: AgentDefinition) -> LoadedAgent:
        kb = self.knowledge_bases.load(definition.knowledge_base.knowledge_base_id)
        verify_knowledge_base(definition, kb)
        return LoadedAgent(definition, kb, self.tool_context(definition))

    def tool_context(self, definition: AgentDefinition) -> ToolContext:
        csv_sources = []
        for doc in definition.knowledge_base.documents:
            if doc.file_type != DocumentType.CSV.value:
                continue
            path = self.storage.original_path(doc.document_id, DocumentType.CSV)
            if not path.is_file():
                raise ValidationFailedError(f"The CSV document {doc.filename} ({doc.document_id}) is missing on disk.")
            csv_sources.append(CsvSource(document_id=doc.document_id, filename=doc.filename, path=path))
        s = self.settings
        return ToolContext(
            csv_sources=csv_sources, timezone=s.timezone, http_timeout_seconds=s.http_timeout_seconds,
            weather_geocoding_url=s.weather_geocoding_url, weather_forecast_url=s.weather_forecast_url,
        )
