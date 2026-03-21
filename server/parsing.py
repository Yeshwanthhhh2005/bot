"""
Extract plain text from uploaded documents (Phase 2).
Supports PDF, DOCX, CSV, and TXT.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path


def _clean_text(text: str) -> str:
    """Normalize whitespace and strip zero-width / control characters."""
    import unicodedata
    # Remove zero-width and control chars (except newlines/tabs)
    text = "".join(
        ch for ch in text
        if unicodedata.category(ch) not in ("Cc", "Cf") or ch in "\n\t\r"
    )
    # Normalize line endings
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Collapse runs of blank lines to max 2
    import re
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Collapse excessive spaces/tabs on a single line
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def parse_pdf(path: Path) -> str:
    """Extract text from a PDF using PyMuPDF, sorted by reading order."""
    import fitz  # PyMuPDF
    import re

    doc = fitz.open(path)
    try:
        pages: list[str] = []
        for page in doc:
            # Sort blocks top-to-bottom, left-to-right for correct reading order
            blocks = page.get_text("blocks")
            blocks.sort(key=lambda b: (round(b[1] / 20), b[0]))  # (row-band, x)
            lines = []
            for b in blocks:
                line = b[4].strip()
                if not line:
                    continue
                # Skip very short lines likely to be page numbers or artefacts
                if len(line) <= 3 and re.fullmatch(r"[\d\W]+", line):
                    continue
                lines.append(line)
            if lines:
                pages.append("\n".join(lines))
        return _clean_text("\n\n".join(pages))
    finally:
        doc.close()


def parse_docx(path: Path) -> str:
    """Extract text from a DOCX including headings and tables."""
    from docx import Document

    doc = Document(path)
    parts: list[str] = []
    for p in doc.paragraphs:
        text = p.text.strip()
        if text:
            parts.append(text)
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return _clean_text("\n\n".join(parts))


def parse_csv(path: Path) -> str:
    """Extract CSV as natural-language rows: 'Header1: value, Header2: value'."""
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f)
        rows = list(reader)
    if not rows:
        return ""
    headers = [h.strip() for h in rows[0]]
    lines: list[str] = []
    # Include header row itself
    lines.append(", ".join(headers))
    for row in rows[1:]:
        # Format as "Key: value" pairs so the LLM understands the structure
        pairs = [f"{h}: {v.strip()}" for h, v in zip(headers, row) if v.strip()]
        if pairs:
            lines.append(", ".join(pairs))
    return _clean_text("\n".join(lines))


def parse_txt(path: Path) -> str:
    """Read and clean plain text file."""
    return _clean_text(path.read_text(encoding="utf-8", errors="replace"))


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
