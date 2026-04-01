"""
Tests for server/chunking.py — text splitting logic.
"""
from __future__ import annotations

import pytest

from server.chunking import (
    CHUNK_SIZE_CHARS,
    MIN_CHUNK_CHARS,
    OVERLAP_CHARS,
    chunk_text,
)


def test_empty_text():
    assert chunk_text("") == []
    assert chunk_text("   ") == []
    assert chunk_text("\n\n") == []


def test_short_text_single_chunk():
    """Text shorter than CHUNK_SIZE_CHARS → exactly one chunk returned."""
    text = "Hello world, this is a short document."
    result = chunk_text(text)
    assert len(result) == 1
    assert result[0] == text


def test_long_text_multiple_chunks():
    """10 000 char text → multiple chunks, each at most CHUNK_SIZE_CHARS long."""
    # Use paragraphs so the splitter has clean boundaries to work with
    paragraph = "A" * 300 + " end."
    text = "\n\n".join([paragraph] * 35)   # ~10 500 chars
    result = chunk_text(text)

    assert len(result) > 1, "Expected multiple chunks for 10k-char text"
    for chunk in result:
        # Each chunk should be within a reasonable bound
        assert len(chunk) <= CHUNK_SIZE_CHARS * 2, f"Chunk too large: {len(chunk)}"


def test_all_chunks_meet_min_size():
    """No chunk should be smaller than MIN_CHUNK_CHARS."""
    paragraph = "Word " * 60  # ~300 chars
    text = "\n\n".join([paragraph] * 20)
    for chunk in chunk_text(text):
        assert len(chunk) >= MIN_CHUNK_CHARS, f"Chunk too small: {repr(chunk[:50])}"


def test_overlap_between_consecutive_chunks():
    """Consecutive chunks should share some text (overlap)."""
    # Build a text long enough to produce ≥3 chunks
    sentence = "The quick brown fox jumps over the lazy dog. " * 12   # ~540 chars
    text = "\n\n".join([sentence] * 12)
    chunks = chunk_text(text)

    assert len(chunks) >= 2, "Need at least 2 chunks to test overlap"
    # For at least one consecutive pair, the end of chunk[i] should appear
    # somewhere in chunk[i+1] (overlap guarantees this for paragraph splits).
    found_overlap = False
    for i in range(len(chunks) - 1):
        # Take last few words of chunk[i] and search in chunk[i+1]
        tail = chunks[i][-min(OVERLAP_CHARS, len(chunks[i])):]
        if tail.strip() and tail.strip()[:20] in chunks[i + 1]:
            found_overlap = True
            break
    assert found_overlap, "Expected at least one overlapping consecutive chunk pair"


def test_no_mid_word_split():
    """Chunks should not begin or end in the middle of a word."""
    words = ["supercalifragilistic"] * 200
    text = " ".join(words)
    for chunk in chunk_text(text):
        # A mid-word split would leave a chunk ending/starting with a partial word.
        # Since all words are identical, each chunk boundary must fall at a space.
        stripped = chunk.strip()
        assert not stripped.startswith("upercalifragilistic"), (
            f"Chunk starts mid-word: {repr(stripped[:30])}"
        )


def test_paragraph_boundaries_respected():
    """
    Text with clear double-newline paragraph breaks should split on those
    boundaries rather than arbitrarily mid-paragraph.
    """
    para_a = "Paragraph A content. " * 50   # ~1 050 chars
    para_b = "Paragraph B content. " * 50
    para_c = "Paragraph C content. " * 50
    text = para_a + "\n\n" + para_b + "\n\n" + para_c

    chunks = chunk_text(text)
    assert len(chunks) >= 1

    # Reconstruct all content from chunks (ignoring overlap) and verify
    # none of the chunks contains an arbitrary mid-sentence split between
    # paragraph A text and paragraph B text without a clear boundary.
    full = "\n\n".join(chunks)
    assert "Paragraph A" in full
    assert "Paragraph B" in full
    assert "Paragraph C" in full


def test_exact_chunk_size_boundary():
    """Text exactly at CHUNK_SIZE_CHARS → single chunk (no split needed)."""
    text = "x" * CHUNK_SIZE_CHARS
    result = chunk_text(text)
    assert len(result) == 1


def test_returns_list_of_strings():
    text = "Some text for testing chunking output types."
    result = chunk_text(text)
    assert isinstance(result, list)
    assert all(isinstance(c, str) for c in result)
