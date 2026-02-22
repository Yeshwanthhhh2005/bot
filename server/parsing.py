"""
Extract plain text from uploaded documents (Phase 2).
Supports PDF, DOCX, CSV, and TXT.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path


def parse_pdf(path: Path) -> str:
    """Extract text from a PDF file using PyMuPDF."""
    import fitz  # PyMuPDF

    doc = fitz.open(path)
    try:
        parts = [page.get_text() for page in doc]
        return "\n\n".join(parts).strip()
    finally:
        doc.close()


def parse_docx(path: Path) -> str:
    """Extract text from a DOCX file using python-docx."""
    from docx import Document

    doc = Document(path)
    parts = [p.text for p in doc.paragraphs]
    # Include table text
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n\n".join(parts).strip()


def parse_csv(path: Path) -> str:
    """Extract text from CSV: header row + rows as lines of text."""
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f)
        rows = list(reader)
    if not rows:
        return ""
    lines = [", ".join(cell.strip() for cell in row) for row in rows]
    return "\n".join(lines)


def parse_txt(path: Path) -> str:
    """Read plain text file."""
    return path.read_text(encoding="utf-8", errors="replace").strip()


def parse_document(path: Path, suffix: str) -> str:
    """
    Parse a document by extension. Returns plain text (may be empty).
    Raises ValueError for unsupported type or on parse error.
    """
    if not path.exists() or not path.is_file():
        raise ValueError("File not found or not a file")
    suffix = suffix.lower()
    if suffix == ".pdf":
        return parse_pdf(path)
    if suffix == ".docx":
        return parse_docx(path)
    if suffix == ".csv":
        return parse_csv(path)
    if suffix == ".txt":
        return parse_txt(path)
    raise ValueError(f"Unsupported file type: {suffix}")
