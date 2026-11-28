from fastapi import APIRouter, File, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool

from app.api.dependencies import DocumentServiceDep
from app.schemas.document import ChunkRead, DocumentChunks, DocumentDetail, DocumentList, DocumentRead

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/upload", response_model=DocumentRead, status_code=status.HTTP_201_CREATED)
async def upload_document(service: DocumentServiceDep, file: UploadFile = File(...)) -> DocumentRead:
    # Read at most one byte past the limit: enough to detect "too large"
    # without loading an arbitrarily large body into memory.
    data = await file.read(service.max_upload_bytes + 1)
    # Parsing is CPU-bound; keep it off the event loop.
    document = await run_in_threadpool(service.upload, file.filename or "", file.content_type, data)
    return DocumentRead.model_validate(document)


@router.get("", response_model=DocumentList)
def list_documents(service: DocumentServiceDep, run_id: str | None = None) -> DocumentList:
    """Documents of a run, or (without run_id) uploads not yet attached to a run."""
    documents = service.list_for_run(run_id) if run_id else service.list_unattached()
    return DocumentList(items=[DocumentRead.model_validate(d) for d in documents])


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: str, service: DocumentServiceDep) -> DocumentDetail:
    document = service.get(document_id)
    preview, truncated = service.preview(document)
    return DocumentDetail(
        **DocumentRead.model_validate(document).model_dump(), preview=preview, preview_truncated=truncated
    )


@router.get("/{document_id}/chunks", response_model=DocumentChunks)
def get_document_chunks(document_id: str, service: DocumentServiceDep) -> DocumentChunks:
    document = service.get(document_id)
    return DocumentChunks(
        document_id=document.id,
        chunking=service.chunking,
        items=[ChunkRead.from_chunk(c) for c in service.chunks(document)],
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: str, service: DocumentServiceDep) -> Response:
    service.delete(document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
