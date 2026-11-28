from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool

from app.api.dependencies import KnowledgeBaseServiceDep, SearchServiceDep
from app.schemas.retrieval import KnowledgeBaseManifest, SearchRequest, SearchResponse

router = APIRouter(prefix="/api/retrieval", tags=["retrieval"])


@router.post("/search", response_model=SearchResponse)
async def search(request: SearchRequest, service: SearchServiceDep) -> SearchResponse:
    # Embedding (and a first-time index build) is CPU-bound: off the event loop.
    return await run_in_threadpool(service.search, request)


@router.get("/knowledge-bases/{kb_id}", response_model=KnowledgeBaseManifest)
def get_knowledge_base(kb_id: str, knowledge_bases: KnowledgeBaseServiceDep) -> KnowledgeBaseManifest:
    return knowledge_bases.load(kb_id).manifest
