"""
Split extracted text into chunks for embedding (Phase 2).
Target: ~500 tokens per chunk, ~50 token overlap (using ~4 chars per token).
"""
from __future__ import annotations

import re

# Approximate: 1 token ~ 4 characters for English
CHARS_PER_TOKEN = 4
CHUNK_SIZE_TOKENS = 500
OVERLAP_TOKENS = 50

CHUNK_SIZE_CHARS = CHUNK_SIZE_TOKENS * CHARS_PER_TOKEN
OVERLAP_CHARS = OVERLAP_TOKENS * CHARS_PER_TOKEN


def chunk_text(text: str) -> list[str]:
    """
    Split text into overlapping chunks. Prefer splitting on paragraph then sentence boundaries.
    """
    if not (text or text.strip()):
        return []

    text = text.strip()
    if len(text) <= CHUNK_SIZE_CHARS:
        return [text] if text else []

    chunks: list[str] = []
    # First split by double newline (paragraphs)
    paragraphs = re.split(r"\n\s*\n", text)
    current: list[str] = []
    current_len = 0

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        if current_len + len(para) + 2 <= CHUNK_SIZE_CHARS:
            current.append(para)
            current_len += len(para) + 2
            continue
        # Flush current if we have content and adding this para would exceed
        if current:
            chunk = "\n\n".join(current)
            chunks.append(chunk)
            # Keep overlap: take last N chars from chunk for context
            overlap_text = chunk[-OVERLAP_CHARS:] if len(chunk) > OVERLAP_CHARS else chunk
            current = [overlap_text] if overlap_text.strip() else []
            current_len = len(overlap_text)
        # If single paragraph is longer than chunk size, split by sentences
        if len(para) > CHUNK_SIZE_CHARS:
            for part in _split_long_paragraph(para):
                if current_len + len(part) + 2 <= CHUNK_SIZE_CHARS:
                    current.append(part)
                    current_len += len(part) + 2
                else:
                    if current:
                        chunk = "\n\n".join(current)
                        chunks.append(chunk)
                        overlap_text = chunk[-OVERLAP_CHARS:] if len(chunk) > OVERLAP_CHARS else chunk
                        current = [overlap_text] if overlap_text.strip() else []
                        current_len = len(overlap_text)
                    current.append(part)
                    current_len = len(part) + 2
        else:
            current.append(para)
            current_len += len(para) + 2

    if current:
        chunk = "\n\n".join(current)
        if chunk.strip():
            chunks.append(chunk)

    return chunks


def _split_long_paragraph(para: str) -> list[str]:
    """Split a long paragraph by sentences."""
    # Simple sentence split: . ! ? followed by space or end
    sentences = re.split(r"(?<=[.!?])\s+", para)
    parts: list[str] = []
    buf: list[str] = []
    buf_len = 0

    for s in sentences:
        s = s.strip()
        if not s:
            continue
        if buf_len + len(s) + 1 <= CHUNK_SIZE_CHARS:
            buf.append(s)
            buf_len += len(s) + 1
            continue
        if buf:
            parts.append(" ".join(buf))
            overlap = buf[-1][-OVERLAP_CHARS:] if len(buf[-1]) > OVERLAP_CHARS else buf[-1]
            buf = [overlap] if overlap.strip() else []
            buf_len = len(overlap)
        if len(s) > CHUNK_SIZE_CHARS:
            # Very long sentence: hard split
            for i in range(0, len(s), CHUNK_SIZE_CHARS - OVERLAP_CHARS):
                parts.append(s[i : i + CHUNK_SIZE_CHARS])
            buf = []
            buf_len = 0
        else:
            buf.append(s)
            buf_len = len(s) + 1

    if buf:
        parts.append(" ".join(buf))
    return parts
