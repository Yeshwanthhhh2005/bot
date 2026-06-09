"""
Extract plain text from uploaded documents.
Supports PDF, DOCX, CSV, TXT, XLSX, Markdown, HTML, and JSON.
"""
from __future__ import annotations

import csv
import json as _json
import re
from pathlib import Path


def _clean_text(text: str) -> str:
    """Normalize whitespace and strip zero-width / control characters."""
    import unicodedata
    text = "".join(
        ch for ch in text
        if unicodedata.category(ch) not in ("Cc", "Cf") or ch in "\n\t\r"
    )
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def parse_pdf(path: Path) -> str:
    """Extract text from a PDF using PyMuPDF, sorted by reading order."""
    import fitz  # PyMuPDF

    doc = fitz.open(path)
    try:
        pages: list[str] = []
        for page in doc:
            blocks = page.get_text("blocks")
            blocks.sort(key=lambda b: (round(b[1] / 20), b[0]))
            lines = []
            for b in blocks:
                line = b[4].strip()
                if not line:
                    continue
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
    lines: list[str] = [", ".join(headers)]
    for row in rows[1:]:
        pairs = [f"{h}: {v.strip()}" for h, v in zip(headers, row) if v.strip()]
        if pairs:
            lines.append(", ".join(pairs))
    return _clean_text("\n".join(lines))


def parse_txt(path: Path) -> str:
    """Read and clean a plain-text file (also used for .log/.yaml/.yml)."""
    raw = path.read_bytes()
    # A NULL byte is a reliable "this is binary, not text" signal (ZIP/Office/
    # PDF/images all contain them; real text never does). Refuse it rather than
    # decoding megabytes of garbage with errors='replace'.
    if b"\x00" in raw[:131072]:
        raise ValueError(
            "This file is binary, not text. Upload a text document "
            "(TXT, CSV, MD, HTML, JSON) or a PDF/DOCX instead."
        )
    return _clean_text(raw.decode("utf-8", errors="replace"))


def _assert_text_quality(text: str) -> None:
    """Reject 'text' that is actually binary garbage decoded as UTF-8.

    Binary bytes decoded with errors='replace' become U+FFFD replacement
    characters; a high ratio means we extracted junk (binary/encrypted/scanned
    file). Refusing here means the document is marked errored with a clear
    message instead of embedding meaningless vectors.
    """
    sample = text[:5000]
    if not sample.strip():
        return  # empty handled separately ("No text could be extracted")
    if sample.count("�") / len(sample) > 0.05:
        raise ValueError(
            "This file does not contain readable text (it looks binary, "
            "scanned, or encrypted). Upload a document with selectable text — "
            "PDF, DOCX, TXT, CSV, MD, HTML, or JSON."
        )


def parse_tsv(path: Path) -> str:
    """Extract a tab-separated file like CSV: 'Header1: value, Header2: value'."""
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f, delimiter="\t")
        rows = list(reader)
    if not rows:
        return ""
    headers = [h.strip() for h in rows[0]]
    lines: list[str] = [", ".join(headers)]
    for row in rows[1:]:
        pairs = [f"{h}: {v.strip()}" for h, v in zip(headers, row) if v.strip()]
        if pairs:
            lines.append(", ".join(pairs))
    return _clean_text("\n".join(lines))


def parse_xlsx(path: Path) -> str:
    """
    Extract text from an Excel workbook.
    Each sheet is prefixed with its name; rows formatted as 'Header: value | ...'
    """
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    parts: list[str] = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        headers = [str(c).strip() if c is not None else "" for c in rows[0]]
        if not any(headers):
            continue
        parts.append(f"[Sheet: {sheet_name}]")
        parts.append(", ".join(h for h in headers if h))
        for row in rows[1:]:
            pairs = [
                f"{h}: {str(v).strip()}"
                for h, v in zip(headers, row)
                if h and v is not None and str(v).strip()
            ]
            if pairs:
                parts.append(" | ".join(pairs))
    wb.close()
    return _clean_text("\n".join(parts))


def parse_md(path: Path) -> str:
    """
    Read a Markdown file as plain text.
    Strips YAML/TOML frontmatter (--- or +++ delimited blocks at file start).
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    # Strip frontmatter: --- ... --- or +++ ... +++ at the very start
    text = re.sub(r"^(?:---|\+\+\+)\s*\n.*?\n(?:---|\+\+\+)\s*\n", "", text, flags=re.DOTALL)
    return _clean_text(text)


def parse_html(path: Path) -> str:
    """
    Extract readable text from an HTML file using BeautifulSoup.
    Strips nav, footer, header, aside, script, style, and noscript tags.
    """
    from bs4 import BeautifulSoup

    html = path.read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    return _clean_text(text)


def _flatten_json(obj, prefix: str = "") -> list[str]:
    """Recursively flatten a JSON object into 'key.sub: value' lines."""
    lines: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}.{k}" if prefix else k
            lines.extend(_flatten_json(v, key))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            lines.extend(_flatten_json(v, f"{prefix}[{i}]"))
    else:
        val = str(obj).strip()
        if val and val.lower() != "none" and val.lower() != "null":
            lines.append(f"{prefix}: {val}")
    return lines


def parse_json(path: Path) -> str:
    """Flatten a JSON file into readable key: value lines."""
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        data = _json.loads(text)
    except _json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON: {e}") from e
    lines = _flatten_json(data)
    return _clean_text("\n".join(lines))


def parse_document(path: Path, suffix: str) -> str:
    """
    Parse a document by extension. Returns plain text (may be empty).
    Raises ValueError for unsupported type or on parse error.
    """
    if not path.exists() or not path.is_file():
        raise ValueError("File not found or not a file")
    suffix = suffix.lower()
    parsers = {
        ".pdf":  parse_pdf,
        ".docx": parse_docx,
        ".csv":  parse_csv,
        ".tsv":  parse_tsv,
        ".txt":  parse_txt,
        ".log":  parse_txt,
        ".yaml": parse_txt,
        ".yml":  parse_txt,
        ".xlsx": parse_xlsx,
        ".md":   parse_md,
        ".markdown": parse_md,
        ".html": parse_html,
        ".htm":  parse_html,
        ".xml":  parse_html,
        ".json": parse_json,
    }
    parser = parsers.get(suffix)
    if parser is None:
        raise ValueError(f"Unsupported file type: {suffix}")
    text = parser(path)
    _assert_text_quality(text)
    return text
