"""Vector store, knowledge bases and retriever (deterministic hashing embedder)."""

import numpy as np
import pytest

from app.core.exceptions import NotFoundError, ValidationFailedError
from app.models.enums import DocumentStatus
from app.schemas.ingestion import Chunk, ChunkingConfig
from app.models.base import utcnow
from app.schemas.retrieval import KnowledgeBaseManifest, RetrievalConfig
from app.services.ingestion.document_service import DocumentService
from app.services.ingestion.document_storage import DocumentStorage
from app.services.retrieval.embeddings import embedding_text
from app.services.retrieval.knowledge_base import KnowledgeBaseService, compute_kb_id
from app.services.retrieval.retriever import Retriever
from app.services.retrieval.vector_store import FaissVectorStore
from app.tests.fakes import HashingEmbedder
from app.tests.sample_files import CATALOGUE_CSV, make_docx, make_pdf


def _chunk(i: int, text: str, doc: str = "doc_aaaaaaaaaaaa") -> Chunk:
    return Chunk(chunk_id=f"{doc}:{i:04d}", document_id=doc, filename="f.txt", index=i, text=text, kind="text")


# --- vector store ------------------------------------------------------------


def test_store_returns_nearest_chunks_best_first():
    embedder = HashingEmbedder()
    chunks = [_chunk(0, "annual leave days"), _chunk(1, "fuel injector nozzle"), _chunk(2, "sick leave days")]
    store = FaissVectorStore.build(chunks, embedder.embed([c.text for c in chunks]))

    results = store.search(embedder.embed(["leave days"])[0], k=3)
    assert [c.index for c, _ in results][:2] in ([0, 2], [2, 0])
    assert results[-1][0].index == 1
    assert results[0][1] >= results[1][1] >= results[2][1]


def test_store_round_trips_through_disk(tmp_path):
    embedder = HashingEmbedder()
    chunks = [_chunk(i, f"text number {i}") for i in range(5)]
    store = FaissVectorStore.build(chunks, embedder.embed([c.text for c in chunks]))
    manifest = KnowledgeBaseManifest(kb_id="kb_test", embedding_model=embedder.model_name, dimension=256,
                                     chunking=ChunkingConfig(), documents=[], chunk_count=5,
                                     created_at=utcnow(), build_seconds=0.1)
    store.save(tmp_path / "kb", manifest)
    loaded, loaded_manifest = FaissVectorStore.load(tmp_path / "kb")

    query = embedder.embed(["text number 3"])[0]
    assert [c.chunk_id for c, _ in loaded.search(query, 2)] == [c.chunk_id for c, _ in store.search(query, 2)]
    assert loaded_manifest == manifest


def test_store_rejects_empty_or_mismatched_input():
    with pytest.raises(ValidationFailedError):
        FaissVectorStore.build([], np.zeros((0, 4), dtype=np.float32))
    with pytest.raises(ValidationFailedError):
        FaissVectorStore.build([_chunk(0, "a")], np.zeros((2, 4), dtype=np.float32))


def test_embedding_text_adds_context_header():
    chunk = Chunk(chunk_id="d:0000", document_id="d", filename="hr.docx", index=0, text="Ten days.",
                  kind="section", section="Sick Leave")
    assert embedding_text(chunk) == "hr.docx | Sick Leave\nTen days."


# --- knowledge bases ---------------------------------------------------------


@pytest.fixture
def ingested(db_session, tmp_path):
    """Real uploads processed through DocumentService into temp storage."""
    storage = DocumentStorage(tmp_path / "uploads")
    service = DocumentService(db_session, storage, max_upload_bytes=10_000_000)
    docs = [
        service.upload("leave.pdf", None, make_pdf(["Annual leave is 24 days per year.",
                                                    "Escalate disputes to the HR Business Partner."])),
        service.upload("handbook.docx", None, make_docx()),
        service.upload("catalogue.csv", None, CATALOGUE_CSV),
    ]
    assert all(d.status == DocumentStatus.PROCESSED for d in docs)
    return docs, storage


@pytest.fixture
def kb_service(ingested, tmp_path):
    _, storage = ingested
    return KnowledgeBaseService(storage, tmp_path / "indexes", HashingEmbedder())


def test_kb_id_is_deterministic_and_sensitive_to_inputs(ingested):
    docs, _ = ingested
    base = compute_kb_id(docs, ChunkingConfig(), "m")
    assert base == compute_kb_id(list(reversed(docs)), ChunkingConfig(), "m")  # order-independent
    assert base != compute_kb_id(docs, ChunkingConfig(chunk_size=400), "m")
    assert base != compute_kb_id(docs[:2], ChunkingConfig(), "m")
    assert base != compute_kb_id(docs, ChunkingConfig(), "other-model")


def test_knowledge_base_is_built_once_then_reused(kb_service, ingested):
    docs, _ = ingested
    first, reused_first = kb_service.get_or_build(docs, ChunkingConfig())
    calls_after_build = kb_service.embedder.calls
    second, reused_second = kb_service.get_or_build(docs, ChunkingConfig())

    assert (reused_first, reused_second) == (False, True)
    assert kb_service.embedder.calls == calls_after_build  # nothing re-embedded
    assert first.kb_id == second.kb_id
    assert first.manifest.chunk_count == sum(d.chunk_count for d in first.manifest.documents)
    assert {d.filename for d in first.manifest.documents} == {"leave.pdf", "handbook.docx", "catalogue.csv"}


def test_changing_chunking_builds_a_new_knowledge_base(kb_service, ingested):
    docs, _ = ingested
    default_kb, _ = kb_service.get_or_build(docs, ChunkingConfig())
    grouped_kb, reused = kb_service.get_or_build(docs, ChunkingConfig(csv_rows_per_chunk=3))
    assert not reused and grouped_kb.kb_id != default_kb.kb_id
    assert grouped_kb.manifest.chunk_count == default_kb.manifest.chunk_count - 2  # 3 CSV rows -> 1 chunk


def test_failed_documents_cannot_be_indexed(kb_service, ingested, db_session):
    docs, _ = ingested
    docs[0].status = DocumentStatus.FAILED
    with pytest.raises(ValidationFailedError):
        kb_service.get_or_build(docs, ChunkingConfig())


def test_index_built_with_another_model_is_rejected(kb_service, ingested, tmp_path):
    docs, storage = ingested
    kb, _ = kb_service.get_or_build(docs, ChunkingConfig())

    class OtherModel(HashingEmbedder):
        model_name = "test/other"

    with pytest.raises(ValidationFailedError, match="Rebuild"):
        KnowledgeBaseService(storage, tmp_path / "indexes", OtherModel()).load(kb.kb_id)


def test_unknown_knowledge_base_raises_not_found(kb_service):
    with pytest.raises(NotFoundError):
        kb_service.load("kb_0000000000000000")


# --- retriever ---------------------------------------------------------------


def test_retriever_ranks_relevant_chunks_with_citations(kb_service, ingested):
    docs, _ = ingested
    kb, _ = kb_service.get_or_build(docs, ChunkingConfig())
    results = Retriever(kb, kb_service.embedder, RetrievalConfig(top_k=3, min_score=0.0)).retrieve(
        "Which supplier sells the purifier bowl seal?"
    )
    assert results[0].filename == "catalogue.csv"
    assert results[0].location == "row 3"
    assert [r.rank for r in results] == [1, 2, 3]


def test_min_score_filters_weak_evidence(kb_service, ingested):
    docs, _ = ingested
    kb, _ = kb_service.get_or_build(docs, ChunkingConfig())
    retriever = Retriever(kb, kb_service.embedder, RetrievalConfig(top_k=10, min_score=0.99))
    assert retriever.retrieve("completely unrelated astronomy question") == []


def test_max_per_document_enforces_diversity(kb_service, ingested):
    docs, _ = ingested
    kb, _ = kb_service.get_or_build(docs, ChunkingConfig())
    query = "supplier part number price lead time leave days"
    capped = Retriever(kb, kb_service.embedder, RetrievalConfig(top_k=5, min_score=0.0, max_per_document=1)).retrieve(query)
    assert len({r.document_id for r in capped}) == len(capped)  # one chunk per document


def test_empty_query_is_rejected(kb_service, ingested):
    docs, _ = ingested
    kb, _ = kb_service.get_or_build(docs, ChunkingConfig())
    with pytest.raises(ValidationFailedError):
        Retriever(kb, kb_service.embedder, RetrievalConfig()).retrieve("   ")


# --- API ---------------------------------------------------------------------


@pytest.fixture
def api_client(make_client, tmp_path):
    from app.core.config import Settings, get_settings
    from app.main import app

    settings = Settings(artifacts_dir=tmp_path / "artifacts")
    app.dependency_overrides[get_settings] = lambda: settings
    with make_client() as client:
        yield client


def _upload(client, name, data):
    return client.post("/api/documents/upload", files={"file": (name, data)}).json()["id"]


def test_search_endpoint_builds_then_reuses_index(api_client):
    ids = [_upload(api_client, "catalogue.csv", CATALOGUE_CSV), _upload(api_client, "handbook.docx", make_docx())]
    payload = {"document_ids": ids, "query": "Marinex fuel injector price", "retrieval": {"top_k": 2, "min_score": 0}}

    first = api_client.post("/api/retrieval/search", json=payload).json()
    second = api_client.post("/api/retrieval/search", json=payload).json()

    assert (first["index_reused"], second["index_reused"]) == (False, True)
    assert first["results"][0]["location"] == "row 1"
    assert "Fuel injector nozzle" in first["results"][0]["text"]
    manifest = api_client.get(f"/api/retrieval/knowledge-bases/{first['kb_id']}").json()
    assert manifest["chunk_count"] == 5 and manifest["embedding_model"] == "test/hashing-embedder"


@pytest.mark.parametrize("payload,status", [
    ({"document_ids": [], "query": "x"}, 422),
    ({"document_ids": ["doc_000000000000"], "query": "x"}, 404),
    ({"document_ids": ["doc_000000000000"], "query": "x", "retrieval": {"top_k": 99}}, 422),
], ids=["no-documents", "unknown-document", "top-k-too-large"])
def test_search_validates_requests(api_client, payload, status):
    assert api_client.post("/api/retrieval/search", json=payload).status_code == status


def test_health_reports_missing_embedding_model(make_client):
    with make_client(embedding_cached=False) as client:
        body = client.get("/api/health").json()
    component = next(c for c in body["components"] if c["name"] == "embedding_model")
    assert component["status"] == "degraded"
    assert "download_models" in component["action"]
