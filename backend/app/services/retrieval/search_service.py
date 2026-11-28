"""Ad-hoc retrieval over uploaded documents (powers 'test retrieval' in intake).

The factory pipeline and the agent runtime use KnowledgeBaseService and
Retriever directly with the agent's own configuration. This service is the
same machinery, exposed so a user can check retrieval quality *before*
starting a factory run.
"""

import time

from sqlalchemy.orm import Session

from app.repositories.document_repository import DocumentRepository
from app.schemas.ingestion import ChunkingConfig
from app.schemas.retrieval import SearchRequest, SearchResponse
from app.services.retrieval.knowledge_base import KnowledgeBaseService
from app.services.retrieval.retriever import Retriever


class SearchService:
    def __init__(self, session: Session, knowledge_bases: KnowledgeBaseService, chunking: ChunkingConfig) -> None:
        self.documents = DocumentRepository(session)
        self.knowledge_bases = knowledge_bases
        self.chunking = chunking

    def search(self, request: SearchRequest) -> SearchResponse:
        started = time.perf_counter()
        documents = [self.documents.get_or_raise(doc_id) for doc_id in dict.fromkeys(request.document_ids)]
        knowledge_base, reused = self.knowledge_bases.get_or_build(documents, self.chunking)
        retriever = Retriever(knowledge_base, self.knowledge_bases.embedder, request.retrieval)
        results = retriever.retrieve(request.query)
        return SearchResponse(
            kb_id=knowledge_base.kb_id,
            query=request.query,
            retrieval=request.retrieval,
            index_reused=reused,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            results=results,
        )
