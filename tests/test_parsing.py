"""Tests for server.parsing (Phase 2)."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from server.parsing import parse_csv, parse_txt, parse_document, parse_pdf, parse_docx


def test_parse_txt():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write("Hello world.\n\nFAQ content.")
        path = Path(f.name)
    try:
        assert parse_txt(path) == "Hello world.\n\nFAQ content."
    finally:
        path.unlink(missing_ok=True)


def test_parse_txt_empty():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
        path = Path(f.name)
    try:
        assert parse_txt(path).strip() == ""
    finally:
        path.unlink(missing_ok=True)


def test_parse_csv():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8", newline="") as f:
        f.write("Q,A\nHow do I reset?,Go to Settings.\n")
        path = Path(f.name)
    try:
        out = parse_csv(path)
        assert "How do I reset" in out
        assert "Go to Settings" in out
    finally:
        path.unlink(missing_ok=True)


def test_parse_csv_empty():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8", newline="") as f:
        path = Path(f.name)
    try:
        assert parse_csv(path) == ""
    finally:
        path.unlink(missing_ok=True)


def test_parse_document_txt():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write("Test content")
        path = Path(f.name)
    try:
        assert parse_document(path, ".txt") == "Test content"
    finally:
        path.unlink(missing_ok=True)


def test_parse_document_unsupported():
    with tempfile.NamedTemporaryFile(suffix=".xyz", delete=False) as f:
        path = Path(f.name)
    try:
        with pytest.raises(ValueError, match="Unsupported"):
            parse_document(path, ".xyz")
    finally:
        path.unlink(missing_ok=True)


def test_parse_document_file_not_found():
    path = Path("/nonexistent/file.txt")
    with pytest.raises(ValueError, match="not found"):
        parse_document(path, ".txt")
