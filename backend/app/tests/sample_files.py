"""Builders for real test documents (generated in-memory, no binary fixtures)."""

import io

import pymupdf
from docx import Document


def make_pdf(pages: list[str], *, password: str | None = None) -> bytes:
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        if text:
            page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=11)
    options = {}
    if password:
        options = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password, "owner_pw": password + "-owner"}
    data = document.tobytes(**options)
    document.close()
    return data


def make_docx() -> bytes:
    document = Document()
    document.add_heading("Annual Leave", level=1)
    document.add_paragraph("Shore staff accrue 24 days of annual leave per calendar year.")
    document.add_paragraph("Leave requests must be submitted 14 days in advance.")
    document.add_heading("Sick Leave", level=1)
    document.add_paragraph("Up to 10 days of paid sick leave are available each year.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Leave type"
    table.cell(0, 1).text = "Days"
    table.cell(1, 0).text = "Compassionate"
    table.cell(1, 1).text = "5"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


CATALOGUE_CSV = (
    "part_number,description,supplier,unit_price_usd,lead_time_days\n"
    "00731,Fuel injector nozzle,Marinex,412.50,21\n"
    "MX-220,Cylinder liner gasket,Oceanic Parts,38.00,7\n"
    "PV-118,Purifier bowl seal,Marinex,96.75,14\n"
).encode()
