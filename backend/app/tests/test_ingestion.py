"""Parsers, validation and chunking — exercised with real generated files."""

import pytest
from pydantic import ValidationError

from app.core.exceptions import DocumentProcessingError, UnsupportedFileTypeError
from app.models.enums import DocumentType
from app.schemas.ingestion import ChunkingConfig, ExtractedDocument, Segment
from app.services.ingestion.chunker import chunk_document, pack_units, split_units
from app.services.ingestion.document_loader import detect_type, extract, validate_signature
from app.tests.sample_files import CATALOGUE_CSV, make_docx, make_pdf

# --- type detection & signatures -------------------------------------------


@pytest.mark.parametrize("name,expected", [("a.PDF", DocumentType.PDF), ("x.docx", DocumentType.DOCX),
                                           ("notes.txt", DocumentType.TXT), ("c.csv", DocumentType.CSV)])
def test_detect_type_by_extension(name, expected):
    assert detect_type(name) == expected


@pytest.mark.parametrize("name", ["malware.exe", "sheet.xlsx", "noextension"])
def test_unsupported_extensions_are_rejected(name):
    with pytest.raises(UnsupportedFileTypeError):
        detect_type(name)


@pytest.mark.parametrize("file_type,data", [
    (DocumentType.PDF, b"just some text pretending"),
    (DocumentType.DOCX, b"%PDF-1.7 not a zip"),
    (DocumentType.TXT, b"binary\x00\x01\x02"),
])
def test_content_must_match_extension(file_type, data):
    with pytest.raises(UnsupportedFileTypeError):
        validate_signature(file_type, data)


# --- PDF -------------------------------------------------------------------


def test_pdf_pages_keep_page_numbers():
    extracted = extract(DocumentType.PDF, make_pdf(["Leave policy overview.", "", "Escalation goes to HR."]))
    assert [s.page for s in extracted.segments] == [1, 3]  # blank page 2 skipped
    assert "Escalation goes to HR." in extracted.segments[1].text
    assert extracted.metadata == {"page_count": 3, "pages_without_text": 1, "headings_detected": 0}
    assert all(s.section is None for s in extracted.segments)  # no headings: one segment per page, as before


def test_password_protected_pdf_fails_clearly():
    with pytest.raises(DocumentProcessingError, match="password"):
        extract(DocumentType.PDF, make_pdf(["secret"], password="pw"))


def test_pdf_without_text_reports_ocr_limitation():
    with pytest.raises(DocumentProcessingError, match="OCR"):
        extract(DocumentType.PDF, make_pdf(["", ""]))


def test_corrupt_pdf_fails_clearly():
    with pytest.raises(DocumentProcessingError):
        extract(DocumentType.PDF, b"%PDF-1.7\n garbage that is not a pdf")


# --- DOCX ------------------------------------------------------------------


def test_docx_groups_text_under_headings_and_reads_tables():
    extracted = extract(DocumentType.DOCX, make_docx())
    assert [s.section for s in extracted.segments] == ["Annual Leave", "Sick Leave"]
    assert "24 days" in extracted.segments[0].text
    assert "Compassionate | 5" in extracted.segments[1].text
    assert extracted.metadata["table_count"] == 1


def test_corrupt_docx_fails_clearly():
    with pytest.raises(DocumentProcessingError):
        extract(DocumentType.DOCX, b"PK\x03\x04 truncated zip")


# --- CSV -------------------------------------------------------------------


def test_csv_rows_become_self_describing_segments():
    extracted = extract(DocumentType.CSV, CATALOGUE_CSV)
    assert [s.row for s in extracted.segments] == [1, 2, 3]
    first = extracted.segments[0].text
    assert "part_number: 00731" in first  # leading zeros preserved (dtype=str)
    assert "supplier: Marinex" in first
    assert extracted.metadata["columns"][0] == "part_number"


@pytest.mark.parametrize("data,message", [(b"", "empty"), (b"a,b,c\n", "no data rows")])
def test_empty_csv_fails_clearly(data, message):
    with pytest.raises(DocumentProcessingError, match=message):
        extract(DocumentType.CSV, data)


# --- TXT -------------------------------------------------------------------


def test_txt_markdown_headings_create_sections():
    data = b"Intro line.\n\n# Attendance\nCore hours are 09:00-17:00.\n\n## Lateness\nNotify your manager."
    extracted = extract(DocumentType.TXT, data)
    assert [s.section for s in extracted.segments] == [None, "Attendance", "Lateness"]


def test_txt_falls_back_to_windows_1252():
    extracted = extract(DocumentType.TXT, "Café allowance – £5".encode("cp1252"))
    assert extracted.segments[0].text == "Café allowance – £5"
    assert extracted.metadata["encoding"] == "cp1252"


# --- chunking --------------------------------------------------------------


def _prose(paragraphs: int, sentence: str = "The policy sentence number {i} explains a rule.") -> str:
    return "\n\n".join(sentence.format(i=i) for i in range(paragraphs))


def test_chunks_respect_size_and_carry_overlap():
    config = ChunkingConfig(chunk_size=200, chunk_overlap=60)
    units = split_units(_prose(20), config.chunk_size)
    chunks = pack_units(units, config.chunk_size, config.chunk_overlap)

    assert len(chunks) > 1
    assert all(len(c) <= config.chunk_size for c in chunks)
    # The last unit of each chunk reappears at the start of the next one.
    for previous, current in zip(chunks, chunks[1:]):
        assert current.startswith(previous.split("\n")[-1])


def test_zero_overlap_produces_disjoint_chunks():
    units = split_units(_prose(20), 200)
    chunks = pack_units(units, 200, 0)
    assert sum(len(c.split("\n")) for c in chunks) == len(units)


def test_overlong_sentences_are_split_into_word_windows():
    units = split_units("word " * 400, 200)
    assert len(units) > 1 and all(len(u) <= 200 for u in units)


def test_chunks_never_cross_segments_and_keep_locations():
    extracted = ExtractedDocument(segments=[
        Segment(text=_prose(10), kind="page", page=1),
        Segment(text="Short page two.", kind="page", page=2),
    ])
    chunks = chunk_document("doc_aaaaaaaaaaaa", "hr.pdf", extracted, ChunkingConfig(chunk_size=200, chunk_overlap=0))
    assert chunks[-1].text == "Short page two." and chunks[-1].page == 2
    assert all(c.page == 1 for c in chunks[:-1])
    assert [c.index for c in chunks] == list(range(len(chunks)))
    assert chunks[0].chunk_id == "doc_aaaaaaaaaaaa:0000"
    assert chunks[-1].location == "p.2"


def test_csv_rows_are_grouped_per_config():
    extracted = extract(DocumentType.CSV, CATALOGUE_CSV)
    single = chunk_document("doc_aaaaaaaaaaaa", "c.csv", extracted, ChunkingConfig())
    grouped = chunk_document("doc_aaaaaaaaaaaa", "c.csv", extracted, ChunkingConfig(csv_rows_per_chunk=2))
    assert [c.location for c in single] == ["row 1", "row 2", "row 3"]
    assert [c.location for c in grouped] == ["rows 1–2", "row 3"]


def test_chunking_config_rejects_excessive_overlap():
    with pytest.raises(ValidationError):
        ChunkingConfig(chunk_size=400, chunk_overlap=300)


def test_pdf_ligatures_are_expanded_so_words_match():
    """PDF text layers keep typographic ligatures ("staﬀ"); they must read as plain letters."""
    from app.services.ingestion.text_utils import normalize_text

    assert normalize_text("staﬀ ﬁctional ﬂight oﬃce baﬄe") == "staff fictional flight office baffle"


def test_pdf_headings_split_pages_into_sections_that_span_page_breaks(tmp_path):
    """Typographic headings become sections; a heading alone at a page bottom moves to the next page."""
    import pymupdf

    path = tmp_path / "policy.pdf"
    story = pymupdf.Story(html="<h1>Procurement Policy</h1><h2>1. Scope</h2><p>Applies to spare parts.</p>"
                               "<h2>2. Payment Terms</h2><p>Standard payment terms are 30 days.</p>")
    writer = pymupdf.DocumentWriter(str(path))
    more = 1
    while more:
        device = writer.begin_page(pymupdf.paper_rect("a5"))
        more, _ = story.place(pymupdf.paper_rect("a5") + (40, 40, -40, -40))
        story.draw(device)
        writer.end_page()
    writer.close()
    extracted = extract(DocumentType.PDF, path.read_bytes())
    assert [s.section for s in extracted.segments] == ["Procurement Policy", "1. Scope", "2. Payment Terms"]
    assert extracted.segments[2].text.startswith("2. Payment Terms") and "30 days" in extracted.segments[2].text
    assert extracted.metadata["headings_detected"] == 3

    from app.schemas.ingestion import ChunkingConfig as Config
    chunk = chunk_document("doc_0123456789ab", "policy.pdf", extracted, Config())[-1]
    assert chunk.location == "p.1 · § 2. Payment Terms" and chunk.section == "2. Payment Terms"
