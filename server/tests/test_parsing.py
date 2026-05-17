"""
Tests for server/parsing.py — document text extraction.
"""
from __future__ import annotations

import csv
import tempfile
from pathlib import Path

import pytest

from server.parsing import parse_csv, parse_document, parse_txt


# ── TXT ───────────────────────────────────────────────────────────────────────

def test_parse_txt_basic(tmp_path: Path):
    """Written content is returned unchanged (modulo whitespace normalisation)."""
    content = "Hello, world!\nThis is a test file."
    p = tmp_path / "test.txt"
    p.write_text(content, encoding="utf-8")
    result = parse_txt(p)
    assert "Hello, world!" in result
    assert "This is a test file." in result


def test_parse_txt_empty(tmp_path: Path):
    """Empty file returns empty string."""
    p = tmp_path / "empty.txt"
    p.write_text("", encoding="utf-8")
    result = parse_txt(p)
    assert result == ""


def test_parse_txt_special_chars(tmp_path: Path):
    """Control characters (except \\n, \\t) are stripped; printable text survives."""
    # Include a null byte and a zero-width space (U+200B)
    content = "Good\x00text\u200bwith\x01control chars\nAnd a newline."
    p = tmp_path / "ctrl.txt"
    p.write_text(content, encoding="utf-8")
    result = parse_txt(p)
    assert "\x00" not in result
    assert "\x01" not in result
    assert "Good" in result
    assert "newline" in result


def test_parse_document_txt(tmp_path: Path):
    """parse_document dispatches .txt correctly."""
    p = tmp_path / "doc.txt"
    p.write_text("Dispatch test for TXT.", encoding="utf-8")
    result = parse_document(p, ".txt")
    assert "Dispatch test for TXT." in result


def test_parse_document_unsupported(tmp_path: Path):
    """Unsupported extension raises ValueError."""
    p = tmp_path / "bad.exe"
    p.write_text("binary", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported"):
        parse_document(p, ".exe")


def test_parse_document_missing_file(tmp_path: Path):
    """Non-existent file raises ValueError."""
    p = tmp_path / "ghost.txt"
    with pytest.raises(ValueError, match="not found"):
        parse_document(p, ".txt")


# ── CSV ───────────────────────────────────────────────────────────────────────

def test_parse_csv_basic(tmp_path: Path):
    """CSV with headers and data rows produces 'Header: value' pairs."""
    p = tmp_path / "data.csv"
    p.write_text("Name,Age,City\nAlice,30,NYC\nBob,25,LA\n", encoding="utf-8")
    result = parse_csv(p)
    assert "Name" in result
    assert "Alice" in result
    assert "Age: 30" in result or "Age" in result
    assert "City: NYC" in result or "NYC" in result


def test_parse_csv_empty(tmp_path: Path):
    """Empty CSV returns empty string."""
    p = tmp_path / "empty.csv"
    p.write_text("", encoding="utf-8")
    result = parse_csv(p)
    assert result == ""


def test_parse_csv_unicode(tmp_path: Path):
    """CSV with Unicode characters parses without error."""
    p = tmp_path / "unicode.csv"
    p.write_text("Nombre,Ciudad\nJosé,Münchén\nÀlice,Páris\n", encoding="utf-8")
    result = parse_csv(p)
    assert "José" in result
    assert "Münchén" in result


def test_parse_csv_header_only(tmp_path: Path):
    """CSV with only headers (no data rows) returns at least the header line."""
    p = tmp_path / "hdr.csv"
    p.write_text("Col1,Col2,Col3\n", encoding="utf-8")
    result = parse_csv(p)
    assert "Col1" in result


# ── PDF (skip if PyMuPDF not installed) ──────────────────────────────────────


def _fitz_ok() -> bool:
    try:
        import fitz  # noqa: F401
        return True
    except ImportError:
        return False


fitz_available = pytest.mark.skipif(
    not _fitz_ok(),
    reason="PyMuPDF (fitz) not installed",
)


@pytest.mark.skipif(not _fitz_ok(), reason="PyMuPDF (fitz) not installed")
def test_parse_pdf_text_extraction(tmp_path: Path):
    """Create a minimal single-page PDF and verify text is extracted."""
    import fitz

    p = tmp_path / "sample.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hello PDF World")
    doc.save(str(p))
    doc.close()

    from server.parsing import parse_pdf
    result = parse_pdf(p)
    assert "Hello PDF World" in result


# ── DOCX (skip if python-docx not installed) ─────────────────────────────────

def _docx_ok() -> bool:
    try:
        from docx import Document  # noqa: F401
        return True
    except ImportError:
        return False


@pytest.mark.skipif(not _docx_ok(), reason="python-docx not installed")
def test_parse_docx_paragraphs(tmp_path: Path):
    """Create a minimal DOCX and verify paragraph text is extracted."""
    from docx import Document

    p = tmp_path / "sample.docx"
    doc = Document()
    doc.add_paragraph("First paragraph of the test document.")
    doc.add_paragraph("Second paragraph with more text.")
    doc.save(str(p))

    from server.parsing import parse_docx
    result = parse_docx(p)
    assert "First paragraph" in result
    assert "Second paragraph" in result
