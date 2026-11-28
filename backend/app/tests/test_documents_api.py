"""Document upload/inspection endpoints, end to end through FastAPI."""

import pytest

from app.core.config import Settings, get_settings
from app.main import app
from app.models.factory_run import FactoryRun
from app.tests.sample_files import CATALOGUE_CSV, make_docx, make_pdf


@pytest.fixture
def client(make_client, tmp_path):
    # Isolated upload directory and a small (1 MB) limit for size tests.
    settings = Settings(artifacts_dir=tmp_path / "artifacts", max_upload_mb=1)
    app.dependency_overrides[get_settings] = lambda: settings
    with make_client() as test_client:
        test_client.settings = settings
        yield test_client


def _upload(client, name: str, data: bytes, content_type: str = "application/octet-stream"):
    return client.post("/api/documents/upload", files={"file": (name, data, content_type)})


@pytest.mark.parametrize("name,data", [
    ("policy.pdf", make_pdf(["Annual leave is 24 days.", "Escalate to the HR manager."])),
    ("handbook.docx", make_docx()),
    ("catalogue.csv", CATALOGUE_CSV),
    ("notes.txt", b"# Attendance\nCore hours are 09:00-17:00."),
], ids=["pdf", "docx", "csv", "txt"])  # short ids: raw bytes would overflow PYTEST_CURRENT_TEST
def test_each_supported_type_uploads_and_processes(client, name, data):
    response = _upload(client, name, data)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "processed"
    assert body["chunk_count"] >= 1 and body["char_count"] > 0
    assert len(body["sha256"]) == 64

    stored = client.settings.uploads_dir / body["id"]
    assert {p.name for p in stored.iterdir()} == {f"original.{body['file_type']}", "extracted.json", "chunks.json"}


def test_detail_includes_preview_and_chunks_endpoint_lists_chunks(client):
    doc = _upload(client, "catalogue.csv", CATALOGUE_CSV).json()

    detail = client.get(f"/api/documents/{doc['id']}").json()
    assert "Fuel injector nozzle" in detail["preview"]
    assert detail["preview_truncated"] is False
    assert detail["extraction_meta"]["row_count"] == 3

    chunks = client.get(f"/api/documents/{doc['id']}/chunks").json()
    assert [c["location"] for c in chunks["items"]] == ["row 1", "row 2", "row 3"]
    assert chunks["chunking"]["chunk_size"] == 800


def test_unparseable_file_is_stored_as_failed_with_reason(client):
    response = _upload(client, "scan.pdf", make_pdf(["", ""]))
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "failed"
    assert "OCR" in body["error_message"]
    assert client.get(f"/api/documents/{body['id']}/chunks").json()["items"] == []


@pytest.mark.parametrize("name,data,status,code", [
    ("tool.exe", b"MZ...", 415, "unsupported_file_type"),
    ("fake.pdf", b"plain text", 415, "unsupported_file_type"),
    ("empty.txt", b"", 422, "validation_failed"),
], ids=["exe", "renamed-text", "empty"])
def test_invalid_uploads_are_rejected_and_not_stored(client, name, data, status, code):
    response = _upload(client, name, data)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert client.get("/api/documents").json()["items"] == []


def test_oversized_upload_returns_413(client):
    response = _upload(client, "big.txt", b"a" * (1024 * 1024 + 1))
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_client_supplied_paths_are_reduced_to_a_base_name(client):
    body = _upload(client, "C:\\Users\\me\\..\\policy.txt", b"Leave is 24 days.").json()
    assert body["filename"] == "policy.txt"


def test_library_lists_uploads_and_delete_removes_them(client):
    doc = _upload(client, "notes.txt", b"Some policy text.").json()
    assert [d["id"] for d in client.get("/api/documents").json()["items"]] == [doc["id"]]

    assert client.delete(f"/api/documents/{doc['id']}").status_code == 204
    assert client.get(f"/api/documents/{doc['id']}").status_code == 404
    assert not (client.settings.uploads_dir / doc["id"]).exists()


def test_documents_used_by_a_run_cannot_be_deleted(client, db_session):
    from app.repositories.document_repository import DocumentRepository

    doc = _upload(client, "notes.txt", b"Some policy text.").json()
    run = FactoryRun(id="run_20260101_000000_aaaaaa", title="t", brief="b")
    db_session.add(run)
    DocumentRepository(db_session).attach_to_run([doc["id"]], run)
    db_session.commit()

    response = client.delete(f"/api/documents/{doc['id']}")
    assert response.status_code == 409
    assert response.json()["error"]["details"]["run_ids"] == [run.id]
    listed = client.get("/api/documents", params={"run_id": run.id}).json()["items"]
    assert listed[0]["id"] == doc["id"] and listed[0]["run_ids"] == [run.id]


def test_unknown_or_malformed_document_ids_return_404(client):
    assert client.get("/api/documents/../../etc").status_code in (404, 422)
    response = client.get("/api/documents/not-a-doc-id")
    assert response.status_code == 404
