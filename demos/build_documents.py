"""Build the demo documents from their committed source text.

Usage (from the repository root, with the backend's virtual environment):

    backend/.venv/Scripts/python demos/build_documents.py      # Windows
    backend/.venv/bin/python demos/build_documents.py          # macOS / Linux

For each demo, every entry in ``demo.json["documents"]`` is converted from
``source/`` into ``documents/``:

* ``.md`` -> ``.docx``: ``# Title`` becomes the document title, ``## Heading``
  a Heading 1 (the DOCX parser uses headings as section locations), other
  lines become paragraphs.
* ``.md`` -> ``.pdf``: the same structure rendered as HTML and flowed over A4
  pages with PyMuPDF, so the PDF has a real text layer and several pages.
* ``.txt`` and ``.csv`` are copied byte for byte.

The text content is identical on every run; DOCX/PDF files may differ in
embedded timestamps only.
"""

from __future__ import annotations

import html
import json
import shutil
import sys
from pathlib import Path

import pymupdf
from docx import Document

DEMOS = Path(__file__).resolve().parent


def parse_markdown(text: str) -> tuple[str, list[tuple[str, str]]]:
    """(title, [(kind, text)]) where kind is 'heading' or 'paragraph'."""
    title, blocks = "", []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("## "):
            blocks.append(("heading", line[3:].strip()))
        elif line.startswith("# "):
            title = line[2:].strip()
        else:
            blocks.append(("paragraph", line))
    return title, blocks


def to_docx(source: Path, target: Path) -> None:
    title, blocks = parse_markdown(source.read_text(encoding="utf-8"))
    document = Document()
    document.add_heading(title, level=0)
    for kind, text in blocks:
        if kind == "heading":
            document.add_heading(text, level=1)
        else:
            document.add_paragraph(text)
    document.core_properties.title = title
    document.core_properties.author = "ForgeAI demo (synthetic)"
    document.save(target)


def to_pdf(source: Path, target: Path) -> None:
    title, blocks = parse_markdown(source.read_text(encoding="utf-8"))
    body = "".join(f"<h2>{html.escape(t)}</h2>" if kind == "heading" else f"<p>{html.escape(t)}</p>" for kind, t in blocks)
    css = ("body { font-family: sans-serif; font-size: 10.5pt; line-height: 1.45; } "
           "h1 { font-size: 18pt; margin-bottom: 10pt; } h2 { font-size: 12.5pt; margin-top: 12pt; } p { margin: 4pt 0; }")
    story = pymupdf.Story(html=f"<h1>{html.escape(title)}</h1>{body}", user_css=css)
    page = pymupdf.paper_rect("a4")
    area = page + (60, 60, -60, -60)
    writer = pymupdf.DocumentWriter(str(target))
    more = 1
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(area)
        story.draw(device)
        writer.end_page()
    writer.close()


def build(demo_dir: Path) -> list[Path]:
    config = json.loads((demo_dir / "demo.json").read_text(encoding="utf-8"))
    out_dir = demo_dir / "documents"
    out_dir.mkdir(exist_ok=True)
    built = []
    for entry in config["documents"]:
        source, target = demo_dir / "source" / entry["source"], out_dir / entry["output"]
        fmt = entry["format"]
        if fmt == "docx":
            to_docx(source, target)
        elif fmt == "pdf":
            to_pdf(source, target)
        elif fmt in ("txt", "csv"):
            shutil.copyfile(source, target)
        else:
            raise SystemExit(f"Unknown format {fmt!r} in {demo_dir.name}/demo.json")
        built.append(target)
    return built


def main() -> None:
    demos = [d for d in sorted(DEMOS.iterdir()) if (d / "demo.json").is_file()]
    if len(sys.argv) > 1:
        demos = [d for d in demos if d.name in sys.argv[1:]]
    for demo_dir in demos:
        for path in build(demo_dir):
            print(f"{demo_dir.name}: {path.relative_to(DEMOS)} ({path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
