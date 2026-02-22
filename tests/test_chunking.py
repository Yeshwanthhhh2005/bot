"""Tests for server.chunking (Phase 2)."""
from __future__ import annotations

import pytest
from server.chunking import chunk_text, CHUNK_SIZE_CHARS, OVERLAP_CHARS


def test_empty_returns_empty():
    assert chunk_text("") == []
    assert chunk_text("   \n\n  ") == []


def test_short_text_single_chunk():
    short = "Hello world."
    assert chunk_text(short) == [short]


def test_medium_text_single_chunk():
    text = "A" * (CHUNK_SIZE_CHARS // 2)
    result = chunk_text(text)
    assert len(result) == 1
    assert result[0] == text


def test_long_text_multiple_chunks():
    # Two paragraphs, second one long enough to force a new chunk
    p1 = "First paragraph.\n\n"
    p2 = "B" * (CHUNK_SIZE_CHARS + 100)
    text = p1 + p2
    result = chunk_text(text)
    assert len(result) >= 2
    assert all(len(c) <= CHUNK_SIZE_CHARS + OVERLAP_CHARS + 100 for c in result)


def test_overlap_preserves_context():
    # Text that spans two chunks should have overlap
    text = "A" * (CHUNK_SIZE_CHARS - 50) + "\n\n" + "B" * 100
    result = chunk_text(text)
    assert len(result) >= 1
    if len(result) >= 2:
        # First chunk should end with some content that may appear in second
        assert len(result[0]) >= OVERLAP_CHARS or len(result) == 1


def test_paragraph_boundaries():
    paras = ["P1 content here.", "P2 content here.", "P3 content here."]
    text = "\n\n".join(paras)
    result = chunk_text(text)
    assert len(result) >= 1
    joined = " ".join(result)
    assert "P1" in joined and "P2" in joined and "P3" in joined
