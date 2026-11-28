"""Integration tests against the REAL embedding model (all-MiniLM-L6-v2).

These verify *semantic* behaviour the hashing test double cannot: e.g. that
"vacation" retrieves a chunk that only says "annual leave". They run fully
offline once the model is cached (python -m app.scripts.download_models) and
are skipped, with that instruction, otherwise. They never download anything.
"""

import os

import numpy as np
import pytest

from app.core.config import get_settings
from app.schemas.ingestion import Chunk, ChunkingConfig, ExtractedDocument, Segment
from app.schemas.retrieval import RetrievalConfig
from app.services.ingestion.chunker import chunk_document
from app.services.retrieval.embeddings import SentenceTransformerEmbedder, embedding_text, is_model_cached
from app.services.retrieval.knowledge_base import KnowledgeBase
from app.services.retrieval.retriever import Retriever
from app.services.retrieval.vector_store import FaissVectorStore

MODEL = get_settings().embedding_model

pytestmark = pytest.mark.skipif(
    not is_model_cached(MODEL),
    reason=f"{MODEL} not cached; run `python -m app.scripts.download_models` to enable real-model tests",
)


@pytest.fixture(scope="module")
def embedder():
    os.environ["HF_HUB_OFFLINE"] = "1"  # guarantee no network access during tests
    return SentenceTransformerEmbedder(MODEL)


def test_vectors_have_expected_shape_and_unit_norm(embedder):
    vectors = embedder.embed(["annual leave", "fuel injector"])
    assert vectors.shape == (2, 384) and vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-4)


def test_embeddings_are_deterministic(embedder):
    assert np.allclose(embedder.embed(["leave policy"]), embedder.embed(["leave policy"]), atol=1e-6)


def _knowledge_base(embedder) -> KnowledgeBase:
    hr = ExtractedDocument(segments=[
        Segment(text="Shore staff accrue 24 days of annual leave each calendar year.", kind="section", section="Annual Leave"),
        Segment(text="Employees who are unwell must notify their line manager before 09:30.", kind="section", section="Sick Leave"),
        Segment(text="Unresolved grievances are escalated to the HR Business Partner.", kind="section", section="Escalation"),
    ])
    parts = ExtractedDocument(segments=[
        Segment(text="part_number: 00731; description: Fuel injector nozzle; supplier: Marinex", kind="row", row=1),
        Segment(text="part_number: PV-118; description: Purifier bowl seal; supplier: Marinex", kind="row", row=2),
    ])
    chunks: list[Chunk] = (
        chunk_document("doc_aaaaaaaaaaaa", "hr_policy.docx", hr, ChunkingConfig())
        + chunk_document("doc_bbbbbbbbbbbb", "catalogue.csv", parts, ChunkingConfig())
    )
    store = FaissVectorStore.build(chunks, embedder.embed([embedding_text(c) for c in chunks]))
    from app.models.base import utcnow
    from app.schemas.retrieval import KnowledgeBaseManifest

    manifest = KnowledgeBaseManifest(kb_id="kb_real", embedding_model=MODEL, dimension=384, chunking=ChunkingConfig(),
                                     documents=[], chunk_count=len(chunks), created_at=utcnow(), build_seconds=0)
    return KnowledgeBase(manifest, store)


@pytest.mark.parametrize("query,expected_location,expected_file", [
    ("How many vacation days do I get?", "§ Annual Leave", "hr_policy.docx"),        # synonym, no word overlap
    ("I'm feeling ill, who do I tell?", "§ Sick Leave", "hr_policy.docx"),
    ("Who handles complaints that aren't resolved?", "§ Escalation", "hr_policy.docx"),
    ("replacement nozzle for the engine fuel system", "row 1", "catalogue.csv"),     # paraphrase of "fuel injector nozzle"
])
# Known limitation (measured, not tested as a pass): MiniLM does not know marine
# jargon such as "oil separator" == "purifier" (0.30 vs 0.35 for the wrong row).
# The optimizer's query-reformulation repair targets exactly this kind of miss.
def test_semantic_queries_find_the_right_evidence(embedder, query, expected_location, expected_file):
    retriever = Retriever(_knowledge_base(embedder), embedder, RetrievalConfig(top_k=1, min_score=0.0))
    top = retriever.retrieve(query)[0]
    assert (top.filename, top.location) == (expected_file, expected_location)


def test_unrelated_queries_score_low(embedder):
    retriever = Retriever(_knowledge_base(embedder), embedder, RetrievalConfig(top_k=1, min_score=0.0))
    top = retriever.retrieve("What is the capital of Mongolia?")[0]
    assert top.score < 0.25  # below the default min_score: the agent would get no evidence
